package com.example.remoteview.ui

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** 顶栏的状态文案，只留一句，不再堆指标。 */
@Composable
fun statusText(state: PlayerUiState): String = when {
    state.paused -> "已暂停"
    state.status is LinkStatus.Playing -> "已连接 %02d:%02d".format(
        state.seconds / 60, state.seconds % 60
    )
    state.status is LinkStatus.Blocked -> "需要设置"
    state.status is LinkStatus.Retrying -> "连接中断"
    else -> "连接中"
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AppTopBar(
    title: String,
    state: PlayerUiState,
    onInfo: () -> Unit,
) {
    val cs = MaterialTheme.colorScheme
    val statusColor = when {
        state.paused -> cs.onSurfaceVariant
        state.status is LinkStatus.Playing -> cs.primary
        state.status is LinkStatus.Retrying || state.status is LinkStatus.Blocked -> cs.error
        else -> cs.onSurfaceVariant
    }
    TopAppBar(
        title = {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    title,
                    style = MaterialTheme.typography.titleLarge,
                    color = cs.onSurface,
                )
                Spacer(Modifier.width(10.dp))
                Text(
                    statusText(state),
                    style = MaterialTheme.typography.labelMedium,
                    color = statusColor,
                    fontWeight = FontWeight.Medium,
                )
            }
        },
        actions = {
            // 所有说明都收在这里：点开才展开，页面上不再铺小字
            IconButton(onClick = onInfo) {
                Icon(
                    Icons.Filled.Info,
                    contentDescription = "使用提示",
                    tint = cs.onSurfaceVariant,
                )
            }
        },
        windowInsets = TopAppBarDefaults.windowInsets,
        colors = TopAppBarDefaults.topAppBarColors(containerColor = cs.surface),
    )
}

@Composable
fun AppBottomNav(selected: Int, onSelect: (Int) -> Unit) {
    NavigationBar(
        containerColor = MaterialTheme.colorScheme.surfaceContainer,
    ) {
        NavigationBarItem(
            selected = selected == 0,
            onClick = { onSelect(0) },
            icon = { Icon(Icons.Filled.PlayArrow, contentDescription = null) },
            label = { Text("画面") },
        )
        NavigationBarItem(
            selected = selected == 1,
            onClick = { onSelect(1) },
            icon = { Icon(Icons.Filled.Settings, contentDescription = null) },
            label = { Text("设置") },
        )
        NavigationBarItem(
            selected = selected == 2,
            onClick = { onSelect(2) },
            icon = { Icon(Icons.Filled.Info, contentDescription = null) },
            label = { Text("关于") },
        )
    }
}

/**
 * 使用提示。之前这些字铺在页面上，把「连接」页挤得很满；
 * 现在只在用户点右上角感叹号时出现。
 */
@Composable
fun InfoDialog(onDismiss: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        confirmButton = {
            TextButton(onClick = onDismiss) { Text("知道了") }
        },
        title = { Text("使用提示") },
        text = {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(430.dp)
                    .verticalScroll(rememberScrollState()),
            ) {
                Tip(
                    "地址",
                    "公网用 frp 映射后的地址（如 http://8.219.255.21:18000）；\n" +
                        "家里局域网用设备地址（如 http://192.168.1.104:8000）。",
                )
                Tip(
                    "令牌",
                    "与设备上 viewer.yaml 的 token 一致；留空表示服务端没开鉴权。\n" +
                        "浏览器访问要带 ?token=…，App 会自动拼。",
                )
                Tip(
                    "带宽",
                    "服务器出网建议 ≥ 2 Mbps；码率 5~6 Mbps 时 4G 约 2.3 GB/小时，\n" +
                        "可把采集降到 640×480@15（约 1.7 Mbps）。",
                )
                Tip(
                    "暂停",
                    "暂停会断开视频流，服务器侧连接归零、不耗流量；\n" +
                        "「继续观看」重新加载约 1 秒。切到其他页也会自动断开。",
                )
                Tip(
                    "中继",
                    "云端只做转发，不转码、不存储；画面不落盘。",
                )
            }
        },
    )
}

@Composable
private fun Tip(title: String, body: String) {
    Column(modifier = Modifier.padding(bottom = 16.dp)) {
        Text(
            title,
            style = MaterialTheme.typography.titleSmall,
            color = MaterialTheme.colorScheme.primary,
            fontWeight = FontWeight.SemiBold,
        )
        Spacer(Modifier.height(4.dp))
        Text(
            body,
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            lineHeight = 19.sp,
        )
    }
}
