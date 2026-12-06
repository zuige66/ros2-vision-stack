package com.example.wheelcam

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.text.InputType
import android.widget.EditText
import android.widget.TextView
import java.net.ConnectException
import java.net.HttpURLConnection
import java.net.SocketTimeoutException
import java.net.URL
import java.net.UnknownHostException

/**
 * 连接设置页。
 *
 * 两个入口共用这一个页面：
 * - 首次启动（没有配置）：填完保存后进播放页；
 * - 播放页右上角「设置」（带 EXTRA_EDIT）：改完返回，播放页在 onResume 里发现地址变了会重载。
 */
class SetupActivity : Activity() {

    companion object {
        const val EXTRA_EDIT = "edit"
    }

    private lateinit var urlInput: EditText
    private lateinit var tokenInput: EditText
    private lateinit var statusView: TextView
    private lateinit var testButton: TextView
    private lateinit var saveButton: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val editing = intent.getBooleanExtra(EXTRA_EDIT, false)
        if (!editing && Prefs.hasConfig(this)) {
            // 已经配好就不再打扰，直接进画面
            openPlayer()
            return
        }

        setContentView(R.layout.activity_setup)

        urlInput = findViewById(R.id.input_url)
        tokenInput = findViewById(R.id.input_token)
        statusView = findViewById(R.id.status)
        testButton = findViewById(R.id.btn_test)
        saveButton = findViewById(R.id.btn_save)

        // 令牌用可见密码类型：家属需要核对自己抄的串，隐藏了反而难用；
        // 同时关掉输入法的联想/纠错，避免把 token 改掉。
        tokenInput.inputType =
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD

        urlInput.setText(Prefs.baseUrl(this))
        tokenInput.setText(Prefs.token(this))

        if (editing) {
            findViewById<TextView>(R.id.title).setText(R.string.setup_title_edit)
        }

        testButton.setOnClickListener { testConnection() }
        saveButton.setOnClickListener { saveAndOpen() }
    }

    private fun openPlayer() {
        startActivity(Intent(this, PlayerActivity::class.java))
        finish()
    }

    private fun saveAndOpen() {
        val (baseUrl, token) = Prefs.normalize(
            urlInput.text.toString(), tokenInput.text.toString()
        )
        if (!Prefs.isValidBaseUrl(baseUrl)) {
            showStatus(getString(R.string.error_bad_url), isError = true)
            urlInput.requestFocus()
            return
        }
        Prefs.save(this, baseUrl, token)
        openPlayer()
    }

    private fun testConnection() {
        val (baseUrl, token) = Prefs.normalize(
            urlInput.text.toString(), tokenInput.text.toString()
        )
        if (!Prefs.isValidBaseUrl(baseUrl)) {
            showStatus(getString(R.string.error_bad_url), isError = true)
            return
        }

        // 只是探活，不落盘：测试失败不应该动已经保存的配置
        setBusy(true)
        showStatus(getString(R.string.testing), isError = false)

        Thread {
            val result = probe(baseUrl, token)
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                setBusy(false)
                showStatus(result.first, isError = !result.second)
            }
        }.start()
    }

    /**
     * 两步探活：
     * 1) GET /health —— 服务活着吗（该接口在服务端放行，不需要令牌）；
     * 2) 有令牌时 GET /?token=xxx —— 令牌对不对（401 就是令牌错）。
     */
    private fun probe(baseUrl: String, token: String): Pair<String, Boolean> {
        return try {
            val health = request("$baseUrl/health")
            if (health.first != 200) {
                return "HTTP ${health.first}\n${health.second.take(120)}" to false
            }

            if (token.isEmpty()) {
                return getString(R.string.test_ok_no_token) + "\n" + health.second.take(120) to true
            }

            val page = request(Prefs.buildUrl(baseUrl, token))
            when (page.first) {
                200 -> getString(R.string.test_ok) to true
                401, 403 -> getString(R.string.test_denied) to false
                else -> "HTTP ${page.first}\n${page.second.take(120)}" to false
            }
        } catch (e: UnknownHostException) {
            getString(R.string.test_dns) to false
        } catch (e: SocketTimeoutException) {
            getString(R.string.test_timeout) to false
        } catch (e: ConnectException) {
            getString(R.string.test_refused) to false
        } catch (e: Exception) {
            (e.message ?: e.javaClass.simpleName) to false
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

    private fun setBusy(busy: Boolean) {
        testButton.isEnabled = !busy
        saveButton.isEnabled = !busy
        testButton.setText(if (busy) R.string.action_testing else R.string.action_test)
    }

    private fun showStatus(text: String, isError: Boolean) {
        statusView.visibility = android.view.View.VISIBLE
        statusView.setText(text)
        statusView.setTextColor(
            getColor(if (isError) R.color.danger else R.color.text_dim)
        )
    }
}
