package com.example.remoteview

import android.content.Context
import android.net.Uri

/**
 * 地址与令牌的持久化 + 规范化。
 *
 * 只落 SharedPreferences：壳应用没有账号体系，也不做任何上报。
 */
object Prefs {

    private const val NAME = "remoteview"
    private const val KEY_BASE_URL = "base_url"
    private const val KEY_TOKEN = "token"
    private const val KEY_KEEP_ON = "keep_screen_on"
    private const val KEY_PAUSE_ON_LEAVE = "pause_on_leave"
    private const val KEY_AUTO_RESUME = "auto_resume"

    fun keepScreenOn(context: Context): Boolean =
        prefs(context).getBoolean(KEY_KEEP_ON, true)

    fun setKeepScreenOn(context: Context, value: Boolean) {
        prefs(context).edit().putBoolean(KEY_KEEP_ON, value).apply()
    }

    fun pauseOnLeave(context: Context): Boolean =
        prefs(context).getBoolean(KEY_PAUSE_ON_LEAVE, true)

    fun setPauseOnLeave(context: Context, value: Boolean) {
        prefs(context).edit().putBoolean(KEY_PAUSE_ON_LEAVE, value).apply()
    }

    fun autoResume(context: Context): Boolean =
        prefs(context).getBoolean(KEY_AUTO_RESUME, true)

    fun setAutoResume(context: Context, value: Boolean) {
        prefs(context).edit().putBoolean(KEY_AUTO_RESUME, value).apply()
    }

    fun hasConfig(context: Context): Boolean = baseUrl(context).isNotEmpty()

    fun baseUrl(context: Context): String = prefs(context).getString(KEY_BASE_URL, "").orEmpty()

    fun token(context: Context): String = prefs(context).getString(KEY_TOKEN, "").orEmpty()

    fun save(context: Context, baseUrl: String, token: String) {
        prefs(context).edit()
            .putString(KEY_BASE_URL, baseUrl)
            .putString(KEY_TOKEN, token)
            .apply()
    }

    private fun prefs(context: Context) =
        context.getSharedPreferences(NAME, Context.MODE_PRIVATE)

    fun buildUrl(context: Context): String = buildUrl(baseUrl(context), token(context))

    fun buildUrl(baseUrl: String, token: String): String {
        if (baseUrl.isEmpty()) return ""
        // embed=1：App 自带顶栏/底栏，网页自己的标题和状态条就重复了；页面据此隐藏 header/footer
        val suffix = "embed=1"
        return if (token.isEmpty()) {
            "$baseUrl/?$suffix"
        } else {
            "$baseUrl/?token=${Uri.encode(token)}&$suffix"
        }
    }

    /**
     * 把用户输入揉成 (baseUrl, token)。
     *
     * - 裸地址（1.2.3.4:18000）自动补 http://
     * - 允许整条带 ?token= 的链接，token 自动拆出来，不用填两遍
     * - 去掉尾部 / 与 #片段，路径保留（将来可能挂在反代子路径下）
     */
    fun normalize(rawUrl: String, rawToken: String): Pair<String, String> {
        var url = rawUrl.trim()
        var token = rawToken.trim()

        if (url.isEmpty()) return "" to token

        if (!url.startsWith("http://", ignoreCase = true) &&
            !url.startsWith("https://", ignoreCase = true)
        ) {
            url = "http://$url"
        }

        val fragment = url.indexOf('#')
        if (fragment >= 0) url = url.substring(0, fragment)

        val queryStart = url.indexOf('?')
        if (queryStart >= 0) {
            val query = url.substring(queryStart + 1)
            url = url.substring(0, queryStart)
            if (token.isEmpty()) {
                query.split('&').forEach { pair ->
                    val eq = pair.indexOf('=')
                    if (eq > 0 && pair.substring(0, eq) == "token") {
                        token = Uri.decode(pair.substring(eq + 1)).orEmpty()
                    }
                }
            }
        }

        while (url.endsWith("/")) url = url.dropLast(1)
        return url to token
    }

    /** 最低限度校验：有 host、协议是 http(s) 才算能用。 */
    fun isValidBaseUrl(baseUrl: String): Boolean {
        if (baseUrl.isEmpty()) return false
        return try {
            val uri = Uri.parse(baseUrl)
            !uri.host.isNullOrEmpty() &&
                (uri.scheme == "http" || uri.scheme == "https")
        } catch (e: Exception) {
            false
        }
    }
}
