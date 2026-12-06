package com.example.wheelcam.ui

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

private const val REPO_URL = "https://github.com/zuige66/ros2-vision-stack"
private const val BLOG_URL = "https://blog.zuiges.com"
private const val AUTHOR_URL = "https://github.com/zuige66"

/**
 * 关于页。
 *
 * 结构照搬 d/workplace/todo 的 AboutScreen：大标题 hero → 分组卡片 → 页脚。
 * 内容是看护端的实际情况：没有上架、没有应用内更新、没有备案号，
 * 因此那些行（检查更新 / 下载安装 / ICP）整体去掉，不做假 UI。
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AboutScreen(onBack: () -> Unit) {
    val context = LocalContext.current
    val packageInfo = rememberPackageInfo()

    Scaffold(
        containerColor = MaterialTheme.colorScheme.background,
        topBar = {
            TopAppBar(
                title = { Text("关于") },
                navigationIcon = {
                    IconButton(onClick = onBack) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "返回")
                    }
                },
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = Color.Transparent,
                ),
            )
        },
    ) { padding ->
        LazyColumn(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding),
            contentPadding = androidx.compose.foundation.layout.PaddingValues(
                start = 20.dp, end = 20.dp, bottom = 32.dp,
            ),
        ) {
            item { Hero(packageInfo.versionName, packageInfo.versionCode) }

            item { SectionTitle("应用") }
            item {
                AboutCard {
                    InfoRow("版本", "v${packageInfo.versionName} (${packageInfo.versionCode})")
                    AboutDivider()
                    InfoRow("包名", packageInfo.packageName)
                    AboutDivider()
                    InfoRow("分发方式", "本地侧载（未上架应用商店）")
                }
            }

            item { SectionTitle("项目") }
            item {
                AboutCard {
                    LinkRow("GitHub 仓库", "zuige66/ros2-vision-stack", REPO_URL)
                    AboutDivider()
                    LinkRow("问题反馈", "GitHub Issues", "$REPO_URL/issues")
                    AboutDivider()
                    LinkRow("技术方案", "实时视频 + 安卓落地", "$REPO_URL/blob/main/usb-cam-link/docs/%E5%AE%9E%E6%97%B6%E8%A7%86%E9%A2%91_%E5%AE%89%E5%8D%93%E6%96%B9%E6%A1%88.md")
                }
            }

            item { SectionTitle("开发者") }
            item {
                AboutCard {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Box(
                            modifier = Modifier
                                .size(48.dp)
                                .clip(CircleShape)
                                .background(MaterialTheme.colorScheme.primaryContainer),
                            contentAlignment = Alignment.Center,
                        ) {
                            Text(
                                "z",
                                style = MaterialTheme.typography.titleLarge,
                                color = MaterialTheme.colorScheme.onPrimaryContainer,
                            )
                        }
                        Spacer(Modifier.width(14.dp))
                        Column(Modifier.weight(1f)) {
                            Text("zuige", style = MaterialTheme.typography.titleMedium)
                            Text(
                                "GitHub @zuige66",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                    }
                    AboutDivider()
                    LinkRow("GitHub", "@zuige66", AUTHOR_URL)
                    AboutDivider()
                    LinkRow("博客", "blog.zuiges.com", BLOG_URL)
                }
            }

            item { SectionTitle("隐私与数据") }
            item {
                AboutCard {
                    PrivacyLine("画面只在设备与这台手机之间传输，App 不落盘、不上传。")
                    PrivacyLine("公网访问必须带访问令牌；中继服务器只转发，不转码、不存储。")
                    PrivacyLine("暂停或退到后台会主动断开视频流，不产生流量。")
                }
            }

            item {
                Text(
                    "画面不落盘 · 中继只转发不转码",
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(top = 24.dp),
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    textAlign = androidx.compose.ui.text.style.TextAlign.Center,
                )
            }
        }
    }
}

private data class PackageInfoLite(
    val versionName: String,
    val versionCode: Long,
    val packageName: String,
)

@Composable
private fun rememberPackageInfo(): PackageInfoLite {
    val context = LocalContext.current
    return androidx.compose.runtime.remember {
        runCatching {
            val info = context.packageManager.getPackageInfo(context.packageName, 0)
            PackageInfoLite(
                versionName = info.versionName ?: "-",
                versionCode = if (android.os.Build.VERSION.SDK_INT >= 28) {
                    info.longVersionCode
                } else {
                    @Suppress("DEPRECATION") info.versionCode.toLong()
                },
                packageName = context.packageName,
            )
        }.getOrDefault(PackageInfoLite("-", 0, context.packageName))
    }
}

@Composable
private fun Hero(versionName: String, versionCode: Long) {
    val cs = MaterialTheme.colorScheme
    Box(
        modifier = Modifier
            .fillMaxWidth()
            .height(240.dp)
            .clip(MaterialTheme.shapes.extraLarge)
            .background(
                Brush.linearGradient(
                    listOf(
                        cs.primaryContainer.copy(alpha = 0.75f),
                        cs.surface.copy(alpha = 0f),
                    )
                )
            ),
        contentAlignment = Alignment.Center,
    ) {
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            LensMark(
                ring = cs.primary,
                core = cs.onPrimaryContainer,
                modifier = Modifier.size(84.dp),
            )
            Spacer(Modifier.height(16.dp))
            Text(
                "看护摄像头",
                style = MaterialTheme.typography.headlineMedium.copy(
                    fontSize = 30.sp,
                    fontWeight = FontWeight.Bold,
                ),
                color = cs.onBackground,
            )
            Spacer(Modifier.height(4.dp))
            Text(
                "v$versionName ($versionCode) · ROS 2 · WebView",
                style = MaterialTheme.typography.labelMedium,
                color = cs.onSurfaceVariant,
            )
        }
    }
}

/** 镜头图形：和 App 图标同一个意象（圆环 + 中心点），不额外引入图片资源。 */
@Composable
private fun LensMark(ring: Color, core: Color, modifier: Modifier = Modifier) {
    Canvas(modifier = modifier) {
        val r = size.minDimension / 2f
        drawCircle(color = ring.copy(alpha = 0.18f), radius = r)
        drawCircle(color = ring, radius = r * 0.78f, style = Stroke(width = r * 0.16f))
        drawCircle(color = core, radius = r * 0.26f)
    }
}

@Composable
private fun SectionTitle(text: String) {
    Text(
        text,
        modifier = Modifier.padding(start = 6.dp, top = 24.dp, bottom = 8.dp),
        style = MaterialTheme.typography.titleSmall,
        color = MaterialTheme.colorScheme.onSurfaceVariant,
    )
}

@Composable
private fun AboutCard(content: @Composable androidx.compose.foundation.layout.ColumnScope.() -> Unit) {
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = MaterialTheme.shapes.large,
        color = MaterialTheme.colorScheme.surfaceContainerLow,
    ) {
        Column(
            modifier = Modifier.padding(horizontal = 18.dp, vertical = 6.dp),
            content = content,
        )
    }
}

@Composable
private fun AboutDivider() {
    HorizontalDivider(
        modifier = Modifier.padding(vertical = 2.dp),
        color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f),
    )
}

@Composable
private fun InfoRow(title: String, value: String) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(title, style = MaterialTheme.typography.bodyMedium)
        Spacer(Modifier.weight(1f))
        Text(
            value,
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

@Composable
private fun LinkRow(title: String, subtitle: String, url: String) {
    val context = LocalContext.current
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable {
                runCatching {
                    context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                }
            }
            .padding(vertical = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.bodyMedium)
            Text(
                subtitle,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        Text(
            "打开",
            style = MaterialTheme.typography.labelMedium,
            color = MaterialTheme.colorScheme.primary,
        )
    }
}

@Composable
private fun PrivacyLine(text: String) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 10.dp),
        horizontalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Box(
            modifier = Modifier
                .padding(top = 7.dp)
                .size(5.dp)
                .clip(CircleShape)
                .background(MaterialTheme.colorScheme.primary),
        )
        Text(
            text,
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            lineHeight = 20.sp,
        )
    }
}
