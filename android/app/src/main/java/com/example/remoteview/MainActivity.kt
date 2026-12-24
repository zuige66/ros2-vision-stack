package com.example.remoteview

import android.annotation.SuppressLint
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
import android.widget.LinearLayout
import androidx.activity.ComponentActivity
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.ComposeView
import androidx.compose.ui.platform.ViewCompositionStrategy
import com.example.remoteview.ui.AboutScreen
import com.example.remoteview.ui.AppBottomNav
import com.example.remoteview.ui.AppTopBar
import com.example.remoteview.ui.InfoDialog
import com.example.remoteview.ui.LinkStatus
import com.example.remoteview.ui.PlayerOverlay
import com.example.remoteview.ui.PlayerUiState
import com.example.remoteview.ui.ProbeResult
import com.example.remoteview.ui.SetupScreen
import com.example.remoteview.ui.theme.RemoteViewTheme
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.net.ConnectException
import java.net.HttpURLConnection
import java.net.SocketTimeoutException
import java.net.URL
import java.net.UnknownHostException
import java.util.concurrent.atomic.AtomicReference

/**
 * 唯一的 Activity：三页（画面 / 连接 / 关于）用底部导航切换。
 *
 * 布局是原生 LinearLayout：顶栏 ComposeView → 内容区 FrameLayout（WebView + 浮层 ComposeView）
 * → 底栏 ComposeView。WebView 必须是原生 View（在 Compose AndroidView 里创建会得到
 * 0 高度的布局视口，页面被压成 1 像素，见计划文档第 10 节）。
 */
class MainActivity : ComponentActivity() {

    private var tab by mutableIntStateOf(0)
    private var uiState by mutableStateOf(PlayerUiState())
    private var showInfo by mutableStateOf(false)

    private var url = ""
    private var webView: WebView? = null
    private var content: FrameLayout? = null
    private var topBarView: View? = null
    private var paused = false
    private var wasPlayingBeforeTabSwitch = false
    private var retryCount = 0
    private var lastLoadFailed = false
    private var startedAt = 0L

    // 截图/录像桥接只在当前加载的是用户配置的服务地址时放行；
    // 由 load()/pauseStream() 更新，避免 JS 线程直接读 WebView.url。
    private val trustedOrigin = AtomicReference("")

    private val handler = Handler(Looper.getMainLooper())

    private val ticker = object : Runnable {
        override fun run() {
            if (!paused && uiState.status is LinkStatus.Playing) {
                uiState = uiState.copy(
                    seconds = ((System.currentTimeMillis() - startedAt) / 1000).toInt()
                )
                handler.postDelayed(this, 1000)
            }
        }
    }

    private val autoRetry = Runnable { if (!paused && tab == 0) load() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        applyKeepScreenOn()

        url = Prefs.buildUrl(this)
        // QA 钩子（仅 debug）：-e screen about 直达关于；--ez paused true 以暂停态起
        if (isDebuggable()) {
            when (intent.getStringExtra("screen")) {
                "about" -> tab = 2
                "setup" -> tab = 1
                "info" -> showInfo = true
            }
            if (intent.getBooleanExtra("paused", false)) paused = true
        }
        // 不在画面页就等于没在看：状态显示为「已暂停」，也不会去建连
        if (tab != 0) {
            paused = true
            uiState = PlayerUiState(LinkStatus.Connecting, paused = true)
        }

        val rootView = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.BLACK)
        }

        val topBar = ComposeView(this).apply {
            setViewCompositionStrategy(ViewCompositionStrategy.DisposeOnViewTreeLifecycleDestroyed)
            setContent {
                RemoteViewTheme(darkTheme = true) {
                    AppTopBar(
                        title = if (tab == 1) "设置" else "画面",
                        state = uiState,
                        onInfo = { showInfo = true },
                    )
                }
            }
        }
        rootView.addView(topBar, LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
        topBarView = topBar
        // 关于页与 todo 一致：无上导航栏（hero 直接顶到状态栏）
        topBar.visibility = if (tab == 2) View.GONE else View.VISIBLE

        val contentFrame = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        content = contentFrame

        val wv = createWebView()
        webView = wv
        wv.visibility = if (tab == 0) View.VISIBLE else View.GONE
        contentFrame.addView(wv, FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT)

        val pageLayer = ComposeView(this).apply {
            setViewCompositionStrategy(ViewCompositionStrategy.DisposeOnViewTreeLifecycleDestroyed)
            setContent {
                RemoteViewTheme(darkTheme = true) {
                    when (tab) {
                        0 -> PlayerOverlay(
                            state = uiState,
                            onTogglePause = { togglePause() },
                            onRetry = {
                                retryCount = 0
                                load()
                            },
                            onOpenSettings = { selectTab(1) },
                        )
                        1 -> SetupScreen(
                            initialUrl = Prefs.baseUrl(this@MainActivity),
                            initialToken = Prefs.token(this@MainActivity),
                            keepScreenOn = Prefs.keepScreenOn(this@MainActivity),
                            pauseOnLeave = Prefs.pauseOnLeave(this@MainActivity),
                            autoResume = Prefs.autoResume(this@MainActivity),
                            onKeepScreenOn = {
                                Prefs.setKeepScreenOn(this@MainActivity, it)
                                applyKeepScreenOn()
                            },
                            onPauseOnLeave = { Prefs.setPauseOnLeave(this@MainActivity, it) },
                            onAutoResume = { Prefs.setAutoResume(this@MainActivity, it) },
                            validateUrl = { raw -> Prefs.isValidBaseUrl(Prefs.normalize(raw, "").first) },
                            probe = { rawUrl, rawToken -> probeConnection(rawUrl, rawToken) },
                            onSave = { rawUrl, rawToken ->
                                val (base, token) = Prefs.normalize(rawUrl, rawToken)
                                Prefs.save(this@MainActivity, base, token)
                                url = Prefs.buildUrl(this@MainActivity)
                                retryCount = 0
                                paused = false
                                wasPlayingBeforeTabSwitch = true
                                selectTab(0)
                            },
                        )
                        else -> AboutScreen()
                    }
                    if (showInfo) InfoDialog(onDismiss = { showInfo = false })
                }
            }
        }
        contentFrame.addView(pageLayer, FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT)

        rootView.addView(
            contentFrame,
            LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f),
        )

        val bottomBar = ComposeView(this).apply {
            setViewCompositionStrategy(ViewCompositionStrategy.DisposeOnViewTreeLifecycleDestroyed)
            setContent {
                RemoteViewTheme(darkTheme = true) {
                    AppBottomNav(selected = tab, onSelect = { selectTab(it) })
                }
            }
        }
        rootView.addView(bottomBar, LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)

        setContentView(rootView)

        contentFrame.post {
            when {
                tab != 0 -> Unit
                url.isEmpty() -> selectTab(1)
                paused -> {
                    uiState = PlayerUiState(LinkStatus.Connecting, paused = true)
                    wv.loadUrl("about:blank")
                }
                else -> loadWhenReady()
            }
        }
    }

    // ---------------------------------------------------------------- 导航

    private fun selectTab(next: Int) {
        if (next == tab) return
        if (tab == 0) {
            wasPlayingBeforeTabSwitch = !paused && uiState.status is LinkStatus.Playing
            if (Prefs.pauseOnLeave(this)) {
                // 离开画面：断流省流量（只隐藏不停连接的话，公网仍在传）
                pauseStream()
            }
        }
        tab = next
        topBarView?.visibility = if (next == 2) View.GONE else View.VISIBLE
        webView?.visibility = if (next == 0) View.VISIBLE else View.GONE
        if (next == 0 && wasPlayingBeforeTabSwitch && url.isNotEmpty() && Prefs.autoResume(this)) {
            // 回到画面：自动续播，避免家属再点一次
            wasPlayingBeforeTabSwitch = false
            paused = false
            loadWhenReady()
        }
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
            userAgentString = "$userAgentString RemoteView/0.3.2"
        }

        // blob: 下载在 WebView 里不触发系统下载，截图/录像要靠这个桥接落盘。
        // 桌面浏览器没有该对象，网页会继续走原来的 <a download>。
        view.addJavascriptInterface(
            CaptureBridge(this) { trustedOrigin.get() },
            "RemoteViewCapture",
        )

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
                if (uiState.status is LinkStatus.Blocked) return
                lastLoadFailed = true
                trustedOrigin.set("")
                view.loadUrl("about:blank") // 顶掉 Chromium 错误页（左上角小安卓图标）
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
                trustedOrigin.set("")
                view.loadUrl("about:blank")
            }

            override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                val container = content ?: return true
                container.removeView(view)
                view.destroy()
                val fresh = createWebView()
                webView = fresh
                fresh.visibility = if (tab == 0) View.VISIBLE else View.GONE
                container.addView(
                    fresh,
                    0,
                    FrameLayout.LayoutParams(
                        FrameLayout.LayoutParams.MATCH_PARENT,
                        FrameLayout.LayoutParams.MATCH_PARENT,
                    ),
                )
                if (tab == 0) loadWhenReady()
                return true
            }
        }
        return view
    }

    private fun loadWhenReady() {
        val wv = webView ?: return
        if (url.isEmpty()) {
            selectTab(1)
            return
        }
        if (wv.isAttachedToWindow && wv.width > 0 && wv.height > 0) {
            load()
        } else {
            wv.postDelayed({ loadWhenReady() }, 50)
        }
    }

    private fun load() {
        if (tab != 0 || url.isEmpty()) return
        handler.removeCallbacks(autoRetry)
        lastLoadFailed = false
        paused = false
        handler.removeCallbacks(ticker)
        uiState = PlayerUiState(LinkStatus.Connecting)
        trustedOrigin.set(Prefs.baseUrl(this))
        webView?.loadUrl(url)
    }

    private fun pauseStream() {
        paused = true
        trustedOrigin.set("")   // 离开服务地址，桥接立刻失效
        retryCount = 0
        handler.removeCallbacks(autoRetry)
        handler.removeCallbacks(ticker)
        webView?.stopLoading()
        // 必须离开页面：只停渲染不关 WS 的话，公网连接还在、流量照走
        webView?.loadUrl("about:blank")
        uiState = PlayerUiState(LinkStatus.Connecting, paused = true)
    }

    private fun togglePause() {
        if (paused) {
            retryCount = 0
            load()
        } else {
            pauseStream()
        }
    }

    private fun showRetrying(title: String, detail: String, delayMs: Long) {
        handler.removeCallbacks(autoRetry)
        uiState = PlayerUiState(LinkStatus.Retrying(title, detail))
        handler.postDelayed(autoRetry, delayMs)
    }

    // ---------------------------------------------------------------- 探活

    private suspend fun probeConnection(rawUrl: String, rawToken: String): ProbeResult =
        withContext(Dispatchers.IO) {
            val (baseUrl, token) = Prefs.normalize(rawUrl, rawToken)
            if (!Prefs.isValidBaseUrl(baseUrl)) {
                return@withContext ProbeResult("地址格式不对，示例：1.2.3.4:18000", false)
            }
            try {
                val health = request("$baseUrl/health")
                if (health.first != 200) {
                    return@withContext ProbeResult(
                        "HTTP ${health.first}\n${health.second.take(120)}", false
                    )
                }
                if (token.isEmpty()) {
                    return@withContext ProbeResult(
                        "连接正常（服务端未启用令牌）\n${health.second.take(120)}", true
                    )
                }
                val page = request(Prefs.buildUrl(baseUrl, token))
                when (page.first) {
                    200 -> ProbeResult("连接正常，令牌有效", true)
                    401, 403 -> ProbeResult("能连上，但令牌不对（HTTP ${page.first}）", false)
                    else -> ProbeResult("HTTP ${page.first}\n${page.second.take(120)}", false)
                }
            } catch (e: UnknownHostException) {
                ProbeResult("域名解析失败，检查地址是否写错", false)
            } catch (e: SocketTimeoutException) {
                ProbeResult("连接超时，检查端口、防火墙、服务器是否在线", false)
            } catch (e: ConnectException) {
                ProbeResult("连接被拒绝，端口可能没开", false)
            } catch (e: Exception) {
                ProbeResult(e.message ?: e.javaClass.simpleName, false)
            }
        }

    private fun request(url: String): Pair<Int, String> {
        var conn: HttpURLConnection? = null
        return try {
            conn = (URL(url).openConnection() as HttpURLConnection).apply {
                connectTimeout = 4000
                readTimeout = 4000
                instanceFollowRedirects = true
                requestMethod = "GET"
            }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val body = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
            code to body.trim()
        } finally {
            conn?.disconnect()
        }
    }

    // ---------------------------------------------------------------- 生命周期

    override fun onResume() {
        super.onResume()
        webView?.onResume()
        val latest = Prefs.buildUrl(this)
        if (latest.isNotEmpty() && latest != url) {
            url = latest
            retryCount = 0
            if (tab == 0) load()
        }
    }

    override fun onPause() {
        super.onPause()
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

    private fun applyKeepScreenOn() {
        if (Prefs.keepScreenOn(this)) {
            window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        } else {
            window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
    }

    private fun isDebuggable(): Boolean =
        (applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE) != 0
}
