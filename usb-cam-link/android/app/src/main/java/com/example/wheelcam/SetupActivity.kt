package com.example.wheelcam

import android.content.Intent
import android.content.pm.ApplicationInfo
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import com.example.wheelcam.ui.ProbeResult
import com.example.wheelcam.ui.SetupScreen
import com.example.wheelcam.ui.theme.WheelCamTheme
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.net.ConnectException
import java.net.HttpURLConnection
import java.net.SocketTimeoutException
import java.net.URL
import java.net.UnknownHostException

/**
 * 配置页（Compose / M3E）。
 *
 * 两个入口共用：首次启动（无配置）与播放页右上角「设置」（带 EXTRA_EDIT）。
 * 网络探测放在 IO 线程，UI 只负责显示结果。
 */
class SetupActivity : ComponentActivity() {

    companion object {
        const val EXTRA_EDIT = "edit"
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        // QA 钩子：仅 debug 包生效，用于在无法注入触摸的设备上直达某页
        //   adb shell am start -n com.example.wheelcam/.SetupActivity -e screen about
        //   adb shell am start -n com.example.wheelcam/.SetupActivity --ez paused true
        if (isDebuggable()) {
            if (intent.getStringExtra("screen") == "about") {
                startActivity(Intent(this, AboutActivity::class.java))
                finish()
                return
            }
        }

        val editing = intent.getBooleanExtra(EXTRA_EDIT, false)
        if (!editing && Prefs.hasConfig(this)) {
            openPlayer(paused = isDebuggable() && intent.getBooleanExtra("paused", false))
            return
        }

        val initialUrl = Prefs.baseUrl(this)
        val initialToken = Prefs.token(this)

        setContent {
            WheelCamTheme {
                SetupScreen(
                    initialUrl = initialUrl,
                    initialToken = initialToken,
                    editing = editing,
                    validateUrl = { raw ->
                        Prefs.isValidBaseUrl(Prefs.normalize(raw, "").first)
                    },
                    probe = { rawUrl, rawToken -> probeConnection(rawUrl, rawToken) },
                    onSave = { rawUrl, rawToken ->
                        val (baseUrl, token) = Prefs.normalize(rawUrl, rawToken)
                        Prefs.save(this, baseUrl, token)
                        openPlayer()
                    },
                    onAbout = {
                        startActivity(Intent(this, AboutActivity::class.java))
                    },
                )
            }
        }
    }

    private fun isDebuggable(): Boolean =
        (applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE) != 0

    private fun openPlayer(paused: Boolean = false) {
        startActivity(
            Intent(this, PlayerActivity::class.java).putExtra(PlayerActivity.EXTRA_START_PAUSED, paused)
        )
        finish()
    }

    /**
     * 两步探活：`/health` 验服务活着（该接口在服务端放行），
     * 有令牌时再请求一次首页验令牌对不对（401 就是令牌错）。
     */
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
}
