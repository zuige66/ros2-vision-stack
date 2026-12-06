package com.example.wheelcam

import android.annotation.SuppressLint
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.graphics.Color
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.View
import android.view.WindowManager
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import androidx.activity.ComponentActivity
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.ComposeView
import androidx.compose.ui.platform.ViewCompositionStrategy
import com.example.wheelcam.ui.LinkStatus
import com.example.wheelcam.ui.PlayerOverlay
import com.example.wheelcam.ui.PlayerUiState
import com.example.wheelcam.ui.theme.WheelCamTheme

/**
 * 全屏播放页：原生 FrameLayout 装 WebView，上面盖一层透明 ComposeView 画浮层。
 *
 * 为什么不用 Compose 的 AndroidView 直接装 WebView：在这台设备上（Android 16 / WebView 155），
 * 那样创建出来的 WebView 布局视口高度恒为 0，页面 CSS 的 height:100% / 100vh 都算成 0，
 * canvas 被压成 1×1 像素，整屏看着是黑的（devtools 实测）。原生 View 挂载没有这个问题。
 */
class PlayerActivity : ComponentActivity() {

    companion object {
        /** QA 钩子：debug 包可用它直接以「暂停」态启动，便于验证零流量。 */
        const val EXTRA_START_PAUSED = "start_paused"
    }

    private var url = ""
    private var webView: WebView? = null
    private var root: FrameLayout? = null
    private var paused = false
    private var retryCount = 0
    private var lastLoadFailed = false
    private var startedAt = 0L
    private var uiState by mutableStateOf(PlayerUiState())

    private val handler = Handler(Looper.getMainLooper())

    private val ticker = object : Runnable {
        override fun run() {
            if (!paused && uiState.status is LinkStatus.Playing) {
                val seconds = ((System.currentTimeMillis() - startedAt) / 1000).toInt()
                uiState = uiState.copy(seconds = seconds)
                handler.postDelayed(this, 1000)
            }
        }
    }

    private val autoRetry = Runnable {
        if (!paused) load()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        url = Prefs.buildUrl(this)
        if (url.isEmpty()) {
            startActivity(
                Intent(this, SetupActivity::class.java).putExtra(SetupActivity.EXTRA_EDIT, true)
            )
            finish()
            return
        }

        paused = isDebuggable() && intent.getBooleanExtra(EXTRA_START_PAUSED, false)

        val container = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        root = container

        val wv = createWebView()
        webView = wv
        container.addView(
            wv,
            FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT,
            ),
        )

        val overlay = ComposeView(this).apply {
            setViewCompositionStrategy(ViewCompositionStrategy.DisposeOnViewTreeLifecycleDestroyed)
            setContent {
                WheelCamTheme(darkTheme = true) {
                    PlayerOverlay(
                        state = uiState,
                        onTogglePause = { togglePause() },
                        onRetry = {
                            retryCount = 0
                            load()
                        },
                        onOpenSettings = { openSetup() },
                    )
                }
            }
        }
        container.addView(
            overlay,
            FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT,
            ),
        )

        setContentView(container)
        applyImmersive()

        // 等 WebView 真正拿到尺寸后再加载；暂停态直接离开页面（不建立任何连接）
        container.post {
            if (paused) {
                uiState = PlayerUiState(LinkStatus.Connecting, paused = true)
                wv.loadUrl("about:blank")
            } else {
                loadWhenReady()
            }
        }
    }

    private fun loadWhenReady() {
        val wv = webView ?: return
        if (wv.isAttachedToWindow && wv.width > 0 && wv.height > 0) {
            load()
        } else {
            wv.postDelayed({ loadWhenReady() }, 50)
        }
    }

    private fun load() {
        handler.removeCallbacks(autoRetry)
        lastLoadFailed = false
        paused = false
        handler.removeCallbacks(ticker)
        uiState = PlayerUiState(LinkStatus.Connecting)
        webView?.let {
            it.loadUrl(url)
        }
    }

    private fun togglePause() {
        if (paused) {
            retryCount = 0
            load()
        } else {
            paused = true
            retryCount = 0
            handler.removeCallbacks(autoRetry)
            handler.removeCallbacks(ticker)
            webView?.stopLoading()
            // 必须离开页面：只停渲染不关 WS 的话，公网连接还在、流量照走
            webView?.loadUrl("about:blank")
            uiState = PlayerUiState(LinkStatus.Connecting, paused = true)
        }
    }

    private fun openSetup() {
        startActivity(
            Intent(this, SetupActivity::class.java).putExtra(SetupActivity.EXTRA_EDIT, true)
        )
    }

    // ---------------------------------------------------------------- WebView

    @SuppressLint("SetJavaScriptEnabled")
    private fun createWebView(): WebView {
        val view = WebView(this)
        view.setBackgroundColor(Color.BLACK)
        view.isVerticalScrollBarEnabled = false
        view.isHorizontalScrollBarEnabled = false
        view.overScrollMode = View.OVER_SCROLL_NEVER

        view.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            mediaPlaybackRequiresUserGesture = false
            allowFileAccess = false
            allowContentAccess = false
            mixedContentMode = WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
            cacheMode = WebSettings.LOAD_DEFAULT
            setSupportZoom(false)
            builtInZoomControls = false
            displayZoomControls = false
            userAgentString = "$userAgentString WheelCam/0.2"
        }

        view.webChromeClient = WebChromeClient()
        view.webViewClient = object : WebViewClient() {

            override fun onPageStarted(view: WebView, u: String, favicon: android.graphics.Bitmap?) {
                super.onPageStarted(view, u, favicon)
                if (u != "about:blank") lastLoadFailed = false
            }

            override fun onPageFinished(view: WebView, u: String) {
                super.onPageFinished(view, u)
                if (u == "about:blank") return
                if (lastLoadFailed || paused) return
                retryCount = 0
                startedAt = System.currentTimeMillis()
                uiState = PlayerUiState(LinkStatus.Playing)
                handler.removeCallbacks(ticker)
                handler.post(ticker)
            }

            override fun onReceivedError(
                view: WebView,
                request: WebResourceRequest,
                error: WebResourceError,
            ) {
                super.onReceivedError(view, request, error)
                if (!request.isForMainFrame) return
                if (paused) return
                // 已经判定为「令牌/地址错」就不再降级成可重试错误
                if (uiState.status is LinkStatus.Blocked) return
                lastLoadFailed = true
                // 用 about:blank 顶掉 Chromium 自带的错误页（左上角那个安卓小图标很难看），
                // 反正上面盖着我们自己的错误卡。
                view.loadUrl("about:blank")
                retryCount += 1
                val delayMs = when (retryCount) {
                    1 -> 3_000L
                    2 -> 5_000L
                    3 -> 8_000L
                    else -> 10_000L
                }
                showRetrying(
                    "连接中断",
                    "${error.description}\n${delayMs / 1000} 秒后自动重试",
                    delayMs,
                )
            }

            override fun onReceivedHttpError(
                view: WebView,
                request: WebResourceRequest,
                response: WebResourceResponse,
            ) {
                super.onReceivedHttpError(view, request, response)
                if (!request.isForMainFrame) return
                lastLoadFailed = true
                when (response.statusCode) {
                    401, 403 -> uiState = PlayerUiState(
                        LinkStatus.Blocked(
                            "令牌错误",
                            "服务端拒绝了访问，请检查令牌是否与 viewer.yaml 一致",
                        )
                    )
                    400, 404 -> uiState = PlayerUiState(
                        LinkStatus.Blocked(
                            "地址不对",
                            "服务器返回 ${response.statusCode}，检查地址是否写错或是否要带路径",
                        )
                    )
                    else -> {
                        retryCount += 1
                        val delayMs = if (retryCount <= 3) 5_000L else 10_000L
                        showRetrying(
                            "服务器出错",
                            "HTTP ${response.statusCode}\n${delayMs / 1000} 秒后自动重试",
                            delayMs,
                        )
                    }
                }
                // 同样顶掉错误页内容，避免服务端的 401 纯文本从卡片边缘露出来
                view.loadUrl("about:blank")
            }

            override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                // 低内存机型会回收渲染进程：换一个新的，原位放回去再加载
                val container = root ?: return true
                container.removeView(view)
                view.destroy()
                val fresh = createWebView()
                webView = fresh
                container.addView(
                    fresh,
                    0,
                    FrameLayout.LayoutParams(
                        FrameLayout.LayoutParams.MATCH_PARENT,
                        FrameLayout.LayoutParams.MATCH_PARENT,
                    ),
                )
                loadWhenReady()
                return true
            }
        }
        return view
    }

    private fun showRetrying(title: String, detail: String, delayMs: Long) {
        handler.removeCallbacks(autoRetry)
        uiState = PlayerUiState(LinkStatus.Retrying(title, detail))
        handler.postDelayed(autoRetry, delayMs)
    }

    // ---------------------------------------------------------------- 生命周期

    override fun onResume() {
        super.onResume()
        webView?.onResume()
        applyImmersive()

        val latest = Prefs.buildUrl(this)
        if (latest.isNotEmpty() && latest != url) {
            url = latest
            retryCount = 0
            load()
        } else if (paused) {
            uiState = uiState.copy(paused = true)
        }
    }

    override fun onPause() {
        super.onPause()
        // 停解码；实测同时释放公网连接，后台不再有流量
        webView?.onPause()
        handler.removeCallbacks(ticker)
        handler.removeCallbacks(autoRetry)
    }

    override fun onDestroy() {
        handler.removeCallbacksAndMessages(null)
        webView?.destroy()
        webView = null
        super.onDestroy()
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) applyImmersive()
    }

    private fun isDebuggable(): Boolean =
        (applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE) != 0

    @Suppress("DEPRECATION")
    private fun applyImmersive() {
        window.decorView.systemUiVisibility = (
            View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                or View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                or View.SYSTEM_UI_FLAG_FULLSCREEN
                or View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
            )
    }
}
