package com.example.remoteview

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaFormat
import android.media.MediaMuxer
import android.util.Log
import java.io.File
import java.nio.ByteBuffer

/**
 * 把网页送来的 JPEG 帧编成 H.264 MP4。
 *
 * 为什么不走 WebView 的 MediaRecorder：实测这台设备的 WebView 里
 * MediaRecorder.state 是 recording、canvas.captureStream 也有 track，
 * 但 ondataavailable 永远不触发，产不出任何分片。所以改成网页定时抓帧，
 * 这里用 MediaCodec 编码、MediaMuxer 封装。
 *
 * 所有方法都在 JS Bridge 的同一个线程里调用，不需要额外加锁。
 */
class VideoEncoder(
    private val outputFile: File,
    width: Int,
    height: Int,
    fps: Int = 15,
) {
    // MediaCodec 要求宽高为偶数
    private val width = width and 0xFFFFFE
    private val height = height and 0xFFFFFE
    private val fps = fps.coerceIn(1, 30)
    private val frameIntervalUs = 1_000_000L / this.fps

    private var codec: MediaCodec? = null
    private var muxer: MediaMuxer? = null
    private var trackIndex = -1
    private var muxerStarted = false
    private var ptsUs = 0L
    private var frameCount = 0
    private val bufferInfo = MediaCodec.BufferInfo()
    private var started = false

    fun start() {
        val format = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, width, height).apply {
            // 明确指定 NV12（U 在前）。用 Flexible 时编码器可能选 NV21，
            // 而我们按 NV12 送数据，UV 反序会直接导致紫绿色偏色。
            setInteger(
                MediaFormat.KEY_COLOR_FORMAT,
                MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420SemiPlanar,
            )
            setInteger(MediaFormat.KEY_BIT_RATE, width * height * 3)
            setInteger(MediaFormat.KEY_FRAME_RATE, fps)
            setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 2)
        }
        val c = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC)
        c.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
        val m = MediaMuxer(outputFile.path, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4)
        c.start()
        codec = c
        muxer = m
        started = true
        Log.i(TAG, "编码器启动：${width}x${height}@$fps → ${outputFile.name}")
    }

    /** 送一帧 JPEG。返回是否成功入队。 */
    fun encodeJpeg(jpeg: ByteArray): Boolean {
        val c = codec ?: return false
        if (!started) return false
        val bitmap = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size) ?: return false
        return try {
            val frame = rgbToNv12(bitmap, width, height)
            val index = c.dequeueInputBuffer(TIMEOUT_US)
            if (index < 0) return false
            val input = c.getInputBuffer(index) ?: return false
            input.clear()
            input.put(frame)
            c.queueInputBuffer(index, 0, frame.size, ptsUs, 0)
            ptsUs += frameIntervalUs
            frameCount++
            drain(c)
            true
        } catch (e: Exception) {
            Log.w(TAG, "编码帧失败：${e.message}")
            false
        } finally {
            bitmap.recycle()
        }
    }

    /** 收尾：冲刷编码器、停止并释放。 */
    fun stop() {
        val c = codec ?: return
        try {
            val index = c.dequeueInputBuffer(TIMEOUT_US)
            if (index >= 0) {
                c.queueInputBuffer(index, 0, 0, ptsUs, MediaCodec.BUFFER_FLAG_END_OF_STREAM)
            }
            drain(c)
        } catch (e: Exception) {
            Log.w(TAG, "编码器收尾失败：${e.message}")
        } finally {
            try {
                if (muxerStarted) muxer?.stop()
                muxer?.release()
                c.stop()
                c.release()
            } catch (e: Exception) {
                Log.w(TAG, "编码器释放失败：${e.message}")
            }
            started = false
            Log.i(TAG, "编码器结束：共 $frameCount 帧")
        }
    }

    private fun drain(codec: MediaCodec) {
        while (true) {
            val outIndex = codec.dequeueOutputBuffer(bufferInfo, 0)
            when {
                outIndex == MediaCodec.INFO_TRY_AGAIN_LATER -> return
                outIndex == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED -> {
                    if (!muxerStarted) {
                        trackIndex = muxer?.addTrack(codec.outputFormat) ?: -1
                        muxer?.start()
                        muxerStarted = trackIndex >= 0
                    }
                }
                outIndex == MediaCodec.INFO_OUTPUT_BUFFERS_CHANGED -> continue
                outIndex >= 0 -> {
                    if (muxerStarted && bufferInfo.size > 0 &&
                        bufferInfo.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG == 0
                    ) {
                        val buf = codec.getOutputBuffer(outIndex) ?: continue
                        buf.position(bufferInfo.offset)
                        buf.limit(bufferInfo.offset + bufferInfo.size)
                        muxer?.writeSampleData(trackIndex, buf, bufferInfo)
                    }
                    codec.releaseOutputBuffer(outIndex, false)
                }
            }
        }
    }

    /**
     * Bitmap → NV12（先 Y 平面，再交错的 UV 平面）。
     *
     * 两个曾经踩过的坑，别再改回去：
     * 1. Bitmap.getPixels() 返回 0xAARRGGBB，R 在 bit16、B 在 bit0，不是相反。
     * 2. Y 平面必须逐行连续写满 w*h，不能按 2x2 块交错写；UV 才是 2x2 共用一个颜色对。
     */
    private fun rgbToNv12(bitmap: Bitmap, w: Int, h: Int): ByteArray {
        val scaled = if (bitmap.width != w || bitmap.height != h) {
            Bitmap.createScaledBitmap(bitmap, w, h, true)
        } else {
            bitmap
        }
        val argb = IntArray(w * h)
        scaled.getPixels(argb, 0, w, 0, 0, w, h)
        if (scaled !== bitmap) scaled.recycle()

        val yuv = ByteArray(w * h * 3 / 2)
        val ySize = w * h

        // Y 平面：逐行连续
        var i = 0
        while (i < ySize) {
            yuv[i] = yOf(argb[i])
            i++
        }

        // UV 平面：每 2x2 块取平均得到一个 U/V，按 U、V 交错写（NV12）
        var uv = ySize
        for (row in 0 until h step 2) {
            for (col in 0 until w step 2) {
                val p0 = argb[row * w + col]
                val p1 = argb[row * w + col + 1]
                val p2 = argb[(row + 1) * w + col]
                val p3 = argb[(row + 1) * w + col + 1]

                // 0xAARRGGBB：R = bit16，G = bit8，B = bit0
                val r = (((p0 shr 16) and 0xFF) + ((p1 shr 16) and 0xFF) +
                    ((p2 shr 16) and 0xFF) + ((p3 shr 16) and 0xFF)) / 4
                val g = (((p0 shr 8) and 0xFF) + ((p1 shr 8) and 0xFF) +
                    ((p2 shr 8) and 0xFF) + ((p3 shr 8) and 0xFF)) / 4
                val b = ((p0 and 0xFF) + (p1 and 0xFF) + (p2 and 0xFF) + (p3 and 0xFF)) / 4

                // BT.601 full-range：纯红 U≈85 V≈255，纯蓝 U≈255 V≈107
                yuv[uv++] = clamp(128 + ((-43 * r - 85 * g + 128 * b) / 256))
                yuv[uv++] = clamp(128 + ((128 * r - 107 * g - 21 * b) / 256))
            }
        }
        return yuv
    }

    private fun yOf(argb: Int): Byte {
        val r = (argb shr 16) and 0xFF
        val g = (argb shr 8) and 0xFF
        val b = argb and 0xFF
        return clamp((77 * r + 150 * g + 29 * b) / 256)
    }

    private fun clamp(v: Int): Byte = v.coerceIn(0, 255).toByte()

    private companion object {
        const val TAG = "RemoteViewEncoder"
        const val TIMEOUT_US = 100_000L
    }
}
