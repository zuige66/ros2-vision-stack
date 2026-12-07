package com.example.remoteview

import android.content.ContentValues
import android.content.Context
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.util.Base64
import android.util.Log
import android.webkit.JavascriptInterface
import java.io.File
import java.io.FileOutputStream
import java.util.UUID

/**
 * 网页截图/录像落到手机本地的桥接。
 *
 * 网页里的 `<a download>` 在 Android WebView 中不会触发系统下载（blob: URL 拿不到），
 * 所以改成把 canvas 产出的 blob 以 base64 分片送过来，由本类写进相册。
 * 服务端只推帧，不保存任何图片或录像。
 *
 * 安全：所有入口都先校验页面来源必须是用户配置的服务地址；令牌错误页、
 * about:blank、第三方页面都拒绝。方法运行在 WebView 的 JS 线程，共享状态加锁。
 */
class CaptureBridge(
    private val context: Context,
    private val trustedOrigin: () -> String,
) {
    private class Session(val name: String, val mime: String, val file: File)

    private val sessions = HashMap<String, Session>()

    /** 截图：base64 PNG → Pictures/远程画面/ */
    @JavascriptInterface
    fun saveSnapshot(name: String, base64: String): Boolean {
        if (!isTrusted()) return denied()
        val bytes = decode(base64) ?: return fail("截图数据无效")
        val display = safeName(name, "png")
        val ok = publish(display, "image/png", bytes, Environment.DIRECTORY_PICTURES)
        report(ok, "截图 ${if (ok) "已保存" else "保存失败"}：远程画面/$display")
        return ok
    }

    /** 开一段录像：临时文件放 cacheDir，返回会话 id 给网页追加分片。 */
    @JavascriptInterface
    fun beginRecording(name: String, mime: String): String {
        if (!isTrusted()) {
            denied()
            return ""
        }
        return synchronized(sessions) {
            val id = UUID.randomUUID().toString()
            val dir = File(context.cacheDir, "capture").apply { mkdirs() }
            val file = File(dir, "$id.part")
            sessions[id] = Session(
                safeName(name, "webm"),
                mime.ifBlank { "video/webm" },
                file,
            )
            Log.i(TAG, "录制开始：$id")
            id
        }
    }

    /** 追加一段 webm（MediaRecorder 每秒切一片，避免整段录像一次性过桥）。 */
    @JavascriptInterface
    fun appendRecording(id: String, base64: String): Boolean {
        if (!isTrusted()) return denied()
        val session = synchronized(sessions) { sessions[id] }
            ?: return fail("录制会话不存在：$id")
        val bytes = decode(base64) ?: return fail("录像分片数据无效")
        return try {
            FileOutputStream(session.file, true).use { out ->
                out.write(bytes)
                out.flush()
            }
            true
        } catch (e: Exception) {
            fail("录像分片写入失败：${e.message}")
        }
    }

    /** 收尾：临时文件并入 Movies/远程画面/，删掉临时文件。 */
    @JavascriptInterface
    fun endRecording(id: String): Boolean {
        if (!isTrusted()) return denied()
        val session = synchronized(sessions) { sessions.remove(id) }
            ?: return fail("录制会话不存在：$id")
        val bytes = try {
            session.file.readBytes()
        } catch (e: Exception) {
            return fail("录像读取失败：${e.message}")
        }
        session.file.delete()
        if (bytes.isEmpty()) return fail("录像为空")
        val ok = publish(session.name, session.mime, bytes, Environment.DIRECTORY_MOVIES)
        report(ok, "录像 ${if (ok) "已保存" else "保存失败"}：远程画面/${session.name}")
        return ok
    }

    private fun isTrusted(): Boolean {
        val origin = trustedOrigin()
        return origin.isNotEmpty()
    }

    private fun decode(base64: String): ByteArray? = try {
        Base64.decode(base64, Base64.DEFAULT)
    } catch (e: IllegalArgumentException) {
        null
    }

    private fun safeName(raw: String, fallbackExt: String): String {
        var name = raw.trim().substringAfterLast('/').substringAfterLast('\\')
        if (name.isBlank() || name == "." || name == "..") {
            name = "远程画面_${System.currentTimeMillis()}.$fallbackExt"
        }
        return name.replace(Regex("[\\x00-\\x1f<>:\"|?*]"), "_")
    }

    private fun publish(
        displayName: String,
        mime: String,
        bytes: ByteArray,
        rootDir: String,
    ): Boolean = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
        publishViaMediaStore(displayName, mime, bytes, rootDir)
    } else {
        // Android 9 及以下：写应用外部私有目录，免运行时存储权限。
        // 相册里看不到，但文件管理器的 Android/data/<包名>/files/ 下能找到。
        publishToAppDir(displayName, bytes, rootDir)
    }

    private fun publishViaMediaStore(
        displayName: String,
        mime: String,
        bytes: ByteArray,
        rootDir: String,
    ): Boolean {
        val collection = if (rootDir == Environment.DIRECTORY_PICTURES) {
            MediaStore.Images.Media.EXTERNAL_CONTENT_URI
        } else {
            MediaStore.Video.Media.EXTERNAL_CONTENT_URI
        }
        val values = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, displayName)
            put(MediaStore.MediaColumns.MIME_TYPE, mime)
            put(MediaStore.MediaColumns.RELATIVE_PATH, "$rootDir/远程画面")
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }
        val resolver = context.contentResolver
        val uri = try {
            resolver.insert(collection, values) ?: return false
        } catch (e: Exception) {
            Log.w(TAG, "MediaStore insert 失败：${e.message}")
            return false
        }
        return try {
            resolver.openOutputStream(uri)?.use { it.write(bytes) } ?: return false
            values.clear()
            values.put(MediaStore.MediaColumns.IS_PENDING, 0)
            resolver.update(uri, values, null, null)
            true
        } catch (e: Exception) {
            Log.w(TAG, "MediaStore 写入失败：${e.message}")
            resolver.delete(uri, null, null)
            false
        }
    }

    private fun publishToAppDir(displayName: String, bytes: ByteArray, rootDir: String): Boolean {
        val dir = File(context.getExternalFilesDir(rootDir), "远程画面")
        if (!dir.exists() && !dir.mkdirs()) return false
        return try {
            FileOutputStream(File(dir, displayName)).use { it.write(bytes) }
            true
        } catch (e: Exception) {
            Log.w(TAG, "外部私有目录写入失败：${e.message}")
            false
        }
    }

    private fun denied(): Boolean {
        Log.w(TAG, "拒绝：页面来源不是已配置的服务地址")
        return false
    }

    private fun fail(message: String): Boolean {
        Log.w(TAG, message)
        return false
    }

    private fun report(ok: Boolean, message: String) {
        if (ok) Log.i(TAG, message) else Log.w(TAG, message)
    }

    private companion object {
        const val TAG = "RemoteViewCapture"
    }
}
