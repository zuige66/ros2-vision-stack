package com.example.wheelcam

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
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
import android.widget.ProgressBar
import android.widget.TextView

/**
 * 全屏播放页：一个 WebView 套住 cam_viewer 的网页。
 *
 * 这一层只做三件事：
 * 1) 页面打不开时自动重连（断网、换基站、服务重启），家属不用手动刷新；
 * 2) 令牌/地址错时停止重试并指路，不做无意义的重试风暴；
 * 3) 常亮 + 全屏 + 前后台停续播。
 *
 * 画面解码、检测框、HUD 都是网页自己的逻辑，这里不碰；也不要再叠一层 JS 重连，
 * 会和 onReceivedError 打架（`实时视频_安卓方案.md` 第 7 节已记录）。
 */
class PlayerActivity : Activity() {

    private lateinit var webHost: FrameLayout
    private lateinit var overlay: View
    private lateinit var progress: ProgressBar
    private lateinit var overlayTitle: TextView
    private lateinit var overlayDetail: TextView
    private lateinit var overlayAction: TextView

    private var webView: WebView? = null
    private var loadedUrl: String = ""
    private var retryCount = 0

    /** 本次加载已经失败过：避免错误页触发 onPageFinished 后把遮罩误收起、把重试清掉。 */
    private var lastLoadFailed = false

    /** 令牌/地址类错误：重试没有意义，必须用户改配置。 */
    private var authFailed = false
    private var configError = false

    /** onCreate 里已经加载过一次，onResume 首次回调不要重复加载。 */
    private var firstResume = true

    private val handler = Handler(Looper.getMainLooper())
    private val autoRetry = Runnable {
        if (!authFailed && !configError) load()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        // 看护场景：一直看就一直亮，退到后台由系统自动释放
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setContentView(R.layout.activity_player)

        webHost = findViewById(R.id.web_host)
        overlay = findViewById(R.id.overlay)
        progress = findViewById(R.id.progress)
        overlayTitle = findViewById(R.id.overlay_title)
        overlayDetail = findViewById(R.id.overlay_detail)
        overlayAction = findViewById(R.id.overlay_action)

        webView = createWebView()

        findViewById<TextView>(R.id.btn_settings).setOnClickListener { openSetup() }
        overlayAction.setOnClickListener {
            if (authFailed || configError) {
                openSetup()
            } else {
                // 手动重试：清掉退避计数，立刻来一次
                retryCount = 0
                load()
            }
        }

        load()
    }

    // ---------------------------------------------------------------- 加载

    private fun load() {
        handler.removeCallbacks(autoRetry)
        authFailed = false
        configError = false
        lastLoadFailed = false

        val url = Prefs.buildUrl(this)
        if (url.isEmpty()) {
            // 配置被清空（或被卸载重装），退回设置页
            openSetup()
            return
        }

        loadedUrl = url
        showConnecting()
        webView?.loadUrl(url)
    }

    private fun openSetup() {
        startActivity(
            Intent(this, SetupActivity::class.java).putExtra(SetupActivity.EXTRA_EDIT, true)
        )
        if (!Prefs.hasConfig(this)) finish()
    }

    // ---------------------------------------------------------------- WebView

    @SuppressLint("SetJavaScriptEnabled")
    private fun createWebView(): WebView {
        val view = WebView(this)
        view.layoutParams = FrameLayout.LayoutParams(
            FrameLayout.LayoutParams.MATCH_PARENT,
            FrameLayout.LayoutParams.MATCH_PARENT
        )
        view.setBackgroundColor(Color.BLACK)
        view.isVerticalScrollBarEnabled = false
        view.isHorizontalScrollBarEnabled = false
        view.overScrollMode = View.OVER_SCROLL_NEVER

        view.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            // 不设这条，WebRTC / 媒体自动播放会被系统拦掉
            mediaPlaybackRequiresUserGesture = false
            allowFileAccess = false
            allowContentAccess = false
            mixedContentMode = WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
            cacheMode = WebSettings.LOAD_DEFAULT
            setSupportZoom(false)
            builtInZoomControls = false
            displayZoomControls = false
            // 服务端日志里能区分"网页在看"还是"App 在看"
            userAgentString = "$userAgentString WheelCam/0.1"
        }
        view.webChromeClient = WebChromeClient()
        view.webViewClient = client
        webHost.addView(view, 0) // 放在遮罩下面
        return view
    }

    private val client = object : WebViewClient() {

        override fun onPageFinished(view: WebView, url: String) {
            super.onPageFinished(view, url)
            // 错误页也会走到这里，靠 lastLoadFailed 区分
            if (lastLoadFailed) return
            retryCount = 0
            overlay.visibility = View.GONE
        }

        override fun onReceivedError(
            view: WebView,
            request: WebResourceRequest,
            error: WebResourceError
        ) {
            super.onReceivedError(view, request, error)
            if (!request.isForMainFrame) return // 子资源失败不影响画面
            lastLoadFailed = true
            showRetrying(getString(R.string.overlay_disconnected), error.description.toString())
        }

        override fun onReceivedHttpError(
            view: WebView,
            request: WebResourceRequest,
            response: WebResourceResponse
        ) {
            super.onReceivedHttpError(view, request, response)
            if (!request.isForMainFrame) return
            lastLoadFailed = true

            when (response.statusCode) {
                401, 403 -> showBlocked(
                    getString(R.string.overlay_auth),
                    getString(R.string.overlay_auth_detail),
                    auth = true
                )
                400, 404 -> showBlocked(
                    getString(R.string.overlay_notfound),
                    getString(R.string.overlay_notfound_detail),
                    config = true
                )
                else -> showRetrying(
                    getString(R.string.overlay_server_error),
                    "HTTP ${response.statusCode}"
                )
            }
        }

        /**
         * 低内存机型上渲染进程会被系统回收（表现为整块画面变白/黑）。
         * 重建一个 WebView 继续，而不是让用户看到空白。
         */
        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
            webHost.removeView(view)
            view.destroy()
            webView = createWebView()
            load()
            return true
        }
    }

    // ---------------------------------------------------------------- 遮罩状态

    private fun showConnecting() {
        overlay.visibility = View.VISIBLE
        progress.visibility = View.VISIBLE
        overlayTitle.setText(R.string.overlay_connecting)
        overlayDetail.setText(R.string.overlay_connecting_detail)
        overlayAction.visibility = View.GONE
    }

    /** 可恢复错误：显示原因，按退避排下一次重试。 */
    private fun showRetrying(title: String, detail: String) {
        if (authFailed || configError) return

        val delayMs = when (retryCount) {
            0 -> 3000L
            1 -> 5000L
            2 -> 8000L
            else -> 10000L
        }
        retryCount++

        overlay.visibility = View.VISIBLE
        progress.visibility = View.GONE
        overlayTitle.text = title
        overlayDetail.text = detail + "\n" +
            getString(R.string.overlay_retry_in, (delayMs / 1000).toInt())
        overlayAction.visibility = View.VISIBLE
        overlayAction.setText(R.string.action_retry_now)

        handler.removeCallbacks(autoRetry)
        handler.postDelayed(autoRetry, delayMs)
    }

    /** 不可恢复错误：停止重试，只给「去设置」。 */
    private fun showBlocked(title: String, detail: String, auth: Boolean = false, config: Boolean = false) {
        authFailed = auth
        configError = config
        handler.removeCallbacks(autoRetry)

        overlay.visibility = View.VISIBLE
        progress.visibility = View.GONE
        overlayTitle.text = title
        overlayDetail.text = detail
        overlayAction.visibility = View.VISIBLE
        overlayAction.setText(R.string.action_open_settings)
    }

    // ---------------------------------------------------------------- 生命周期

    override fun onResume() {
        super.onResume()
        webView?.onResume()
        applyImmersive()

        val url = Prefs.buildUrl(this)

        // 从设置页回来：地址/令牌变了就按新配置重载
        if (url.isNotEmpty() && url != loadedUrl) {
            retryCount = 0
            load()
            return
        }

        if (firstResume) {
            firstResume = false
            return
        }

        // 去设置页时 onPause 清掉了重试定时器：回来若还停在错误遮罩上，立刻续上，
        // 否则家属会对着"3 秒后自动重试"一动不动。
        if (!authFailed && !configError && overlay.visibility == View.VISIBLE) {
            retryCount = 0
            load()
        }
    }

    override fun onPause() {
        super.onPause()
        // 停解码：后台不该继续吃流量和电
        webView?.onPause()
        handler.removeCallbacks(autoRetry)
    }

    override fun onDestroy() {
        handler.removeCallbacks(autoRetry)
        webView?.let {
            webHost.removeView(it)
            it.destroy()
        }
        webView = null
        super.onDestroy()
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        // 下拉通知栏后系统会把导航栏还回来，重新聚焦时再藏一次
        if (hasFocus) applyImmersive()
    }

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
