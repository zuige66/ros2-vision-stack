package com.example.remoteview.ui

import android.content.Context
import android.content.Intent
import android.net.Uri
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

data class UpdateInfo(
    val versionName: String,
    val apkUrl: String,
    val releaseUrl: String,
    val notes: String,
)

/**
 * 检查 GitHub 最新 Release。
 *
 * 只读 tags/assets，不做下载；下载交给系统浏览器（用户点通知就能装）。
 * 用调试签名发布，所以浏览器装 APK 时不需要走应用商店。
 */
object UpdateChecker {

    private const val API =
        "https://api.github.com/repos/zuige66/ros2-vision-stack/releases/latest"

    suspend fun latest(): Result<UpdateInfo?> = withContext(Dispatchers.IO) {
        runCatching {
            val conn = (URL(API).openConnection() as HttpURLConnection).apply {
                connectTimeout = 6000
                readTimeout = 6000
                setRequestProperty("Accept", "application/vnd.github+json")
                setRequestProperty("User-Agent", "RemoteView")
            }
            try {
                if (conn.responseCode != 200) error("HTTP ${conn.responseCode}")
                val body = conn.inputStream.bufferedReader().use { it.readText() }
                val json = JSONObject(body)
                val tag = json.optString("tag_name").removePrefix("v")
                val assets = json.optJSONArray("assets") ?: return@runCatching null
                // 优先匹配英文资产名 remote-view-*.apk（当前分发命名）；
                // 兼容旧的「远程画面-」资产，最后才退回任意 apk，
                // 避免改了命名却让检查更新失效。
                var apkUrl = ""
                var legacyUrl = ""
                var fallbackUrl = ""
                for (i in 0 until assets.length()) {
                    val asset = assets.getJSONObject(i)
                    val name = asset.optString("name")
                    if (!name.endsWith(".apk", ignoreCase = true)) continue
                    val url = asset.optString("browser_download_url")
                    if (name.startsWith("remote-view-", ignoreCase = true)) {
                        apkUrl = url
                        break
                    }
                    if (legacyUrl.isEmpty() && name.startsWith("远程画面-")) legacyUrl = url
                    if (fallbackUrl.isEmpty()) fallbackUrl = url
                }
                if (apkUrl.isEmpty()) apkUrl = legacyUrl
                if (apkUrl.isEmpty()) apkUrl = fallbackUrl
                if (apkUrl.isEmpty()) return@runCatching null
                UpdateInfo(
                    versionName = tag,
                    apkUrl = apkUrl,
                    releaseUrl = json.optString("html_url"),
                    notes = json.optString("body"),
                )
            } finally {
                conn.disconnect()
            }
        }
    }

    /** 语义化比较：v0.4.0 > v0.3.10 是错的，按数字段比较才对。 */
    fun isNewer(latest: String, current: String): Boolean {
        fun parts(v: String) = v.trim().removePrefix("v").split('.').map { it.toIntOrNull() ?: 0 }
        val a = parts(latest)
        val b = parts(current)
        for (i in 0 until maxOf(a.size, b.size)) {
            val x = a.getOrElse(i) { 0 }
            val y = b.getOrElse(i) { 0 }
            if (x != y) return x > y
        }
        return false
    }

    fun open(context: Context, url: String) {
        runCatching {
            context.startActivity(
                Intent(Intent.ACTION_VIEW, Uri.parse(url))
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            )
        }
    }
}
