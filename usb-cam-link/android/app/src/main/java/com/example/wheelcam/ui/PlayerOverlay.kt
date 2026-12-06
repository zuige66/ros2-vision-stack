package com.example.wheelcam.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Button
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** 播放页 UI 状态。由 Activity 侧维护，Compose 只负责画。 */
data class PlayerUiState(
    val status: LinkStatus = LinkStatus.Connecting,
    val paused: Boolean = false,
    val seconds: Int = 0,
)

sealed interface LinkStatus {
    data object Connecting : LinkStatus
    data object Playing : LinkStatus
    data class Retrying(val title: String, val detail: String) : LinkStatus
    data class Blocked(val title: String, val detail: String) : LinkStatus
}

/**
 * 播放页浮层（纯 Compose，不含 WebView）。
 *
 * 结构上 WebView 是 Activity 的原生子 View，这一层只是透明的 ComposeView 盖在上面：
 * 在 Compose 的 AndroidView 里创建 WebView，这台设备上会出现
 * 「布局视口高度恒为 0、页面被压成 1 像素」的问题（devtools 实测 html 高度 0，100vh 也为 0），
 * 用原生 View 挂载则正常。
 */
@Composable
fun PlayerOverlay(
    state: PlayerUiState,
    onTogglePause: () -> Unit,
    onRetry: () -> Unit,
    onOpenSettings: () -> Unit,
) {
    Box(modifier = Modifier.fillMaxSize()) {
        // 控件贴着右侧黑边竖排：不压页面顶部的统计条，也不压底部工具栏与状态栏。
        // 只在正常播放时出现；暂停/出错时整屏交给遮罩和错误卡，避免压在它们上面。
        if (!state.paused && state.status is LinkStatus.Playing) {
            Column(
                modifier = Modifier
                    .align(Alignment.CenterEnd)
                    .windowInsetsPadding(WindowInsets.safeDrawing)
                    .padding(end = 12.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Surface(
                    shape = CircleShape,
                    color = MaterialTheme.colorScheme.surfaceContainerHigh.copy(alpha = 0.78f),
                    modifier = Modifier.clickable(onClick = onOpenSettings),
                ) {
                    Text(
                        "设置",
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 7.dp),
                        style = MaterialTheme.typography.labelMedium,
                        color = MaterialTheme.colorScheme.onSurface,
                    )
                }

                ExtendedFloatingActionButton(
                    onClick = onTogglePause,
                    icon = { PauseGlyph() },
                    text = { Text("暂停") },
                )
            }
        }

        if (state.status is LinkStatus.Connecting && !state.paused) {
            androidx.compose.material3.CircularProgressIndicator(
                modifier = Modifier.align(Alignment.Center).size(26.dp),
                color = MaterialTheme.colorScheme.primary,
                strokeWidth = 2.dp,
            )
        }

        when (val s = state.status) {
            is LinkStatus.Retrying -> ErrorCard(
                title = s.title,
                detail = s.detail,
                primaryLabel = "立即重试",
                onPrimary = onRetry,
                onSettings = onOpenSettings,
            )
            is LinkStatus.Blocked -> ErrorCard(
                title = s.title,
                detail = s.detail,
                primaryLabel = "去设置",
                onPrimary = onOpenSettings,
                onSettings = null,
            )
            else -> Unit
        }

        if (state.paused) {
            PausedOverlay(onResume = onTogglePause)
        }
    }
}

@Composable
private fun ErrorCard(
    title: String,
    detail: String,
    primaryLabel: String,
    onPrimary: () -> Unit,
    onSettings: (() -> Unit)?,
) {
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Surface(
            shape = MaterialTheme.shapes.large,
            color = MaterialTheme.colorScheme.surfaceContainerHigh.copy(alpha = 0.94f),
            modifier = Modifier.padding(32.dp),
        ) {
            Column(
                modifier = Modifier.padding(horizontal = 24.dp, vertical = 22.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Text(
                    title,
                    style = MaterialTheme.typography.titleLarge,
                    color = MaterialTheme.colorScheme.onSurface,
                )
                Spacer(Modifier.height(8.dp))
                Text(
                    detail,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    textAlign = TextAlign.Center,
                )
                Spacer(Modifier.height(18.dp))
                Button(onClick = onPrimary) { Text(primaryLabel) }
                if (onSettings != null) {
                    TextButton(onClick = onSettings) { Text("打开设置") }
                }
            }
        }
    }
}

@Composable
private fun PausedOverlay(onResume: () -> Unit) {
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Color.Black.copy(alpha = 0.82f)),
        contentAlignment = Alignment.Center,
    ) {
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            PauseGlyph(size = 44, color = Color.White)
            Spacer(Modifier.height(14.dp))
            Text("已暂停", style = MaterialTheme.typography.headlineSmall, color = Color.White)
            Spacer(Modifier.height(6.dp))
            Text(
                "视频连接已断开，不消耗流量",
                style = MaterialTheme.typography.bodySmall,
                color = Color.White.copy(alpha = 0.7f),
            )
            Spacer(Modifier.height(20.dp))
            Button(onClick = onResume) { Text("继续观看") }
            Spacer(Modifier.height(8.dp))
            Text(
                "采集端仍在工作，恢复约需 1 秒",
                style = MaterialTheme.typography.labelSmall,
                color = Color.White.copy(alpha = 0.5f),
            )
        }
    }
}

@Composable
private fun PauseGlyph(size: Int = 18, color: Color = LocalContentColor.current) {
    Canvas(Modifier.size(size.dp)) {
        val barWidth = this.size.width * 0.26f
        val gap = this.size.width * 0.2f
        val radius = CornerRadius(barWidth / 2f)
        val top = this.size.height * 0.12f
        val height = this.size.height * 0.76f
        drawRoundRect(
            color = color,
            topLeft = Offset(0f, top),
            size = Size(barWidth, height),
            cornerRadius = radius,
        )
        drawRoundRect(
            color = color,
            topLeft = Offset(barWidth + gap, top),
            size = Size(barWidth, height),
            cornerRadius = radius,
        )
    }
}
