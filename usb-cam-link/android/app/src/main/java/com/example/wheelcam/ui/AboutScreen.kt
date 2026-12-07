package com.example.wheelcam.ui

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.ListItem
import androidx.compose.material3.ListItemDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.State
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.BlendMode
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.runtime.withFrameNanos
import com.example.wheelcam.R
import kotlinx.coroutines.launch
import kotlin.math.cos
import kotlin.math.floor
import kotlin.math.sin

private const val REPO_URL = "https://github.com/zuige66/ros2-vision-stack"
private const val DEVELOPER_NAME = "zuige"
private const val DEVELOPER_HANDLE = "zuige66"
private const val DEVELOPER_GITHUB_URL = "https://github.com/zuige66"
private const val DEVELOPER_BLOG_URL = "https://blog.zuiges.com"
private const val HERO_HEIGHT_FRACTION = 0.46f
private const val BACKGROUND_SPEED = 0.12f
private const val COLOR_INTERPOLATION_SECONDS = 18f

/**
 * 「关于」页：结构与 d/workplace/todo 的 AboutScreen 逐项对齐，只把文案换成看护端的事实。
 *
 * 关键视觉是「下拉下沉覆盖」：hero 固定在顶部，列表内容从下面滚上来把它盖住；
 * 同时 hero 的 logo/标题按滚动距离淡出并轻微缩小，背景渐变也跟着淡化。
 */
@Composable
fun AboutScreen() {
    val context = LocalContext.current
    val cs = MaterialTheme.colorScheme
    val density = LocalDensity.current
    val screenHeight = LocalConfiguration.current.screenHeightDp.dp
    val heroHeight = screenHeight * HERO_HEIGHT_FRACTION
    val heroHeightPx = with(density) { heroHeight.toPx() }
    val backgroundFadeDistance = with(density) { 360.dp.toPx() }
    val logoFadeStart = heroHeightPx * 0.25f
    val logoFadeDistance = heroHeightPx * 0.35f

    val state = rememberLazyListState()
    val packageInfo = rememberPackageInfo()

    var checking by remember { mutableStateOf(false) }
    var latestVersion by remember { mutableStateOf<UpdateInfo?>(null) }
    var checkFailed by remember { mutableStateOf(false) }
    var checkedOnce by remember { mutableStateOf(false) }
    var showUpdateDialog by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()

    fun runCheck(manual: Boolean) {
        if (checking) return
        checking = true
        checkFailed = false
        scope.launch {
            val result = UpdateChecker.latest()
            checking = false
            checkedOnce = true
            result.onSuccess { info ->
                latestVersion = if (info != null &&
                    UpdateChecker.isNewer(info.versionName, packageInfo.versionName)
                ) info else null
            }.onFailure {
                checkFailed = manual
            }
        }
    }

    androidx.compose.runtime.LaunchedEffect(Unit) {
        if (!checkedOnce) runCheck(false)
    }

    // 只读 State、不在组合阶段解包：每滚一像素只重画，不重组整页
    val scrollOffset = remember(state, heroHeightPx) {
        derivedStateOf {
            if (state.firstVisibleItemIndex > 0) heroHeightPx
            else state.firstVisibleItemScrollOffset.toFloat()
        }
    }
    val animationTime = rememberAboutAnimationTime()

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(cs.surface),
    ) {
        AnimatedAboutBackground(
            animationTime = animationTime,
            colorScheme = cs,
            modifier = Modifier
                .fillMaxWidth()
                .height(heroHeight + 180.dp)
                .graphicsLayer {
                    alpha = (1f - scrollOffset.value / backgroundFadeDistance).coerceIn(0f, 1f)
                    translationY = -state.firstVisibleItemScrollOffset * 0.12f
                    compositingStrategy =
                        androidx.compose.ui.graphics.CompositingStrategy.Offscreen
                },
        )

        LazyColumn(
            state = state,
            modifier = Modifier.fillMaxSize(),
            contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 32.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            item { Spacer(Modifier.height(heroHeight)) }

            latestVersion?.let { info ->
                item {
                    Surface(
                        shape = MaterialTheme.shapes.large,
                        color = MaterialTheme.colorScheme.primaryContainer,
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(top = 4.dp, bottom = 8.dp)
                            .clickable { showUpdateDialog = true },
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 16.dp, vertical = 12.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(Modifier.weight(1f)) {
                                Text(
                                    "发现新版本 v${info.versionName}",
                                    style = MaterialTheme.typography.titleSmall,
                                    color = MaterialTheme.colorScheme.onPrimaryContainer,
                                )
                                Text(
                                    "点此查看更新内容",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onPrimaryContainer.copy(alpha = 0.75f),
                                )
                            }
                            Text(
                                "查看",
                                style = MaterialTheme.typography.labelLarge,
                                color = MaterialTheme.colorScheme.primary,
                            )
                        }
                    }
                }
            }

            item { SectionTitle("开发者") }
            item { DeveloperCard() }

            item { SectionTitle("应用") }
            item {
                AboutCard {
                    InfoRow("版本", "v${packageInfo.versionName} (${packageInfo.versionCode})")
                    AboutDivider()
                    InfoRow("包名", packageInfo.packageName)
                    AboutDivider()
                    InfoRow("分发方式", "本地侧载（未上架）")
                    AboutDivider()
                    UpdateRow(
                        checking = checking,
                        checked = checkedOnce,
                        failed = checkFailed,
                        latest = latestVersion,
                        currentVersion = packageInfo.versionName,
                        onCheck = { runCheck(true) },
                    )
                }
            }

            item { SectionTitle("项目") }
            item {
                AboutCard {
                    LinkRow("GitHub 仓库", "zuige66/ros2-vision-stack") { openUrl(context, REPO_URL) }
                    AboutDivider()
                    LinkRow("问题反馈", "GitHub Issues") { openUrl(context, "$REPO_URL/issues") }
                }
            }

            item {
                Text(
                    "画面不落盘 · 中继只转发不转码",
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(top = 24.dp),
                    fontSize = 12.sp,
                    color = cs.onSurfaceVariant,
                    textAlign = TextAlign.Center,
                )
            }
        }

        if (showUpdateDialog) {
            latestVersion?.let { info ->
                AlertDialog(
                    onDismissRequest = { showUpdateDialog = false },
                    title = { Text("可更新到 v${info.versionName}") },
                    text = {
                        Column(
                            modifier = Modifier
                                .fillMaxWidth()
                                .heightIn(max = 320.dp)
                                .verticalScroll(rememberScrollState()),
                        ) {
                            Text(
                                info.notes.ifBlank { "本次更新请见 Release 页面。" },
                                style = MaterialTheme.typography.bodySmall,
                            )
                        }
                    },
                    confirmButton = {
                        TextButton(onClick = {
                            showUpdateDialog = false
                            UpdateChecker.open(context, info.apkUrl)
                        }) { Text("下载") }
                    },
                    dismissButton = {
                        TextButton(onClick = {
                            showUpdateDialog = false
                            UpdateChecker.open(context, info.releaseUrl)
                        }) { Text("打开发布页") }
                    },
                )
            }
        }

        // hero 画在列表之后（更上层）：淡出过程中，列表内容是「从下面盖上来」的观感
        Column(
            modifier = Modifier
                .align(Alignment.TopCenter)
                .height(heroHeight)
                .fillMaxWidth()
                .padding(horizontal = 16.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center,
        ) {
            Column(
                modifier = Modifier.graphicsLayer {
                    val progress =
                        ((scrollOffset.value - logoFadeStart) / logoFadeDistance).coerceIn(0f, 1f)
                    alpha = 1f - progress
                    scaleX = 1f - progress * 0.1f
                    scaleY = 1f - progress * 0.1f
                },
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                LensMark(
                    ring = cs.primary,
                    core = cs.onPrimaryContainer,
                    modifier = Modifier.size(96.dp),
                )
                Text(
                    "看护摄像头",
                    modifier = Modifier.padding(top = 18.dp),
                    fontSize = 30.sp,
                    fontWeight = FontWeight.Bold,
                    color = cs.onSurface,
                )
                Text(
                    "v${packageInfo.versionName} (${packageInfo.versionCode})",
                    modifier = Modifier.padding(top = 6.dp),
                    fontSize = 15.sp,
                    color = cs.onSurfaceVariant,
                )
            }
        }
    }
}

// ── 内容块（与 todo 同一套：MaterialTheme 卡片 + ListItem 行） ────────────────

private data class PackageInfoLite(
    val versionName: String,
    val versionCode: Long,
    val packageName: String,
)

@Composable
private fun rememberPackageInfo(): PackageInfoLite {
    val context = LocalContext.current
    return remember {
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
private fun UpdateRow(
    checking: Boolean,
    checked: Boolean,
    failed: Boolean,
    latest: UpdateInfo?,
    currentVersion: String,
    onCheck: () -> Unit,
) {
    val status = when {
        checking -> "检查中…"
        failed -> "检查失败"
        latest != null -> "可更新到 v${latest.versionName}"
        checked -> "已是最新"
        else -> "点此检查"
    }
    ListItem(
        headlineContent = { Text("检查更新", style = MaterialTheme.typography.bodyLarge) },
        supportingContent = {
            Text(
                if (latest != null) "当前 v$currentVersion" else "从 GitHub Release 获取最新版本",
                style = MaterialTheme.typography.bodySmall,
            )
        },
        trailingContent = {
            Text(
                status,
                style = MaterialTheme.typography.bodySmall,
                color = if (latest != null) {
                    MaterialTheme.colorScheme.primary
                } else {
                    MaterialTheme.colorScheme.onSurfaceVariant
                },
            )
        },
        colors = ListItemDefaults.colors(containerColor = Color.Transparent),
        modifier = Modifier.clickable(enabled = !checking, onClick = onCheck),
    )
}

@Composable
private fun SectionTitle(text: String) {
    Text(
        text,
        style = MaterialTheme.typography.titleSmall,
        color = MaterialTheme.colorScheme.primary,
        fontWeight = FontWeight.Bold,
        modifier = Modifier.padding(start = 8.dp, top = 20.dp, bottom = 6.dp),
    )
}

@Composable
private fun AboutCard(content: @Composable androidx.compose.foundation.layout.ColumnScope.() -> Unit) {
    Surface(
        shape = MaterialTheme.shapes.extraLarge,
        color = MaterialTheme.colorScheme.primaryContainer,
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(content = content)
    }
}

@Composable
private fun AboutDivider() {
    HorizontalDivider(
        modifier = Modifier.padding(start = 16.dp, end = 16.dp),
        color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f),
    )
}

@Composable
private fun InfoRow(title: String, value: String) {
    ListItem(
        headlineContent = { Text(title, style = MaterialTheme.typography.bodyLarge) },
        trailingContent = {
            Text(
                value,
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        },
        colors = ListItemDefaults.colors(containerColor = Color.Transparent),
    )
}

@Composable
private fun LinkRow(title: String, summary: String, onClick: () -> Unit) {
    ListItem(
        headlineContent = { Text(title, style = MaterialTheme.typography.bodyLarge) },
        supportingContent = { Text(summary, style = MaterialTheme.typography.bodySmall) },
        trailingContent = {
            Icon(
                Icons.AutoMirrored.Filled.KeyboardArrowRight,
                contentDescription = null,
                tint = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        },
        colors = ListItemDefaults.colors(containerColor = Color.Transparent),
        modifier = Modifier.clickable(onClick = onClick),
    )
}

/** 开发者卡片：真头像 + 名称 + 账号 + 箭头，整卡可点、就地弹性展开两个外链。 */
@Composable
private fun DeveloperCard() {
    val context = LocalContext.current
    val cs = MaterialTheme.colorScheme
    var expanded by remember { mutableStateOf(false) }
    val arrowRotation by animateFloatAsState(
        targetValue = if (expanded) 90f else 0f,
        animationSpec = spring(
            dampingRatio = Spring.DampingRatioMediumBouncy,
            stiffness = Spring.StiffnessMediumLow,
        ),
        label = "personArrow",
    )

    Surface(
        shape = MaterialTheme.shapes.extraLarge,
        color = cs.primaryContainer,
        modifier = Modifier.fillMaxWidth(),
    ) {
        // Surface 的 content 没有作用域，子节点会叠在一起；这里必须自己套 Column
        Column {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable { expanded = !expanded }
                    .padding(horizontal = 18.dp, vertical = 14.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Image(
                    painter = painterResource(R.drawable.dev_avatar),
                    contentDescription = "开发者头像",
                    contentScale = ContentScale.Crop,
                    modifier = Modifier
                        .size(56.dp)
                        .clip(CircleShape),
                )
                Column(modifier = Modifier.padding(start = 14.dp)) {
                    Text(
                        DEVELOPER_NAME,
                        fontSize = 19.sp,
                        fontWeight = FontWeight.SemiBold,
                        color = cs.onSurface,
                    )
                    Text(
                        "@$DEVELOPER_HANDLE",
                        fontSize = 14.sp,
                        color = cs.onSurfaceVariant,
                    )
                }
                Spacer(Modifier.weight(1f))
                Icon(
                    Icons.AutoMirrored.Filled.KeyboardArrowRight,
                    contentDescription = null,
                    modifier = Modifier
                        .padding(start = 12.dp)
                        .graphicsLayer { rotationZ = arrowRotation },
                    tint = cs.onSurfaceVariant,
                )
            }
            AnimatedVisibility(
                visible = expanded,
                enter = expandVertically(
                    animationSpec = spring(
                        dampingRatio = Spring.DampingRatioLowBouncy,
                        stiffness = Spring.StiffnessMediumLow,
                    )
                ) + fadeIn(),
                exit = shrinkVertically(
                    animationSpec = spring(
                        dampingRatio = Spring.DampingRatioNoBouncy,
                        stiffness = Spring.StiffnessMediumLow,
                    )
                ) + fadeOut(),
            ) {
                Column(modifier = Modifier.padding(bottom = 8.dp)) {
                    LinkRow("GitHub", DEVELOPER_HANDLE) {
                        openUrl(context, DEVELOPER_GITHUB_URL)
                    }
                    LinkRow("博客", "blog.zuiges.com") {
                        openUrl(context, DEVELOPER_BLOG_URL)
                    }
                }
            }
        }
    }
}

private fun openUrl(context: Context, url: String) {
    val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url))
        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    runCatching { context.startActivity(intent) }
        .onFailure { Toast.makeText(context, "无法打开链接", Toast.LENGTH_SHORT).show() }
}

// ── hero 背景动效（照搬 todo 的 mesh gradient） ──────────────────────────────

@Composable
private fun AnimatedAboutBackground(
    animationTime: State<Float>,
    colorScheme: androidx.compose.material3.ColorScheme,
    modifier: Modifier = Modifier,
) {
    Canvas(modifier = modifier) {
        val colors = animatedGradientColors(animationTime.value, colorScheme)
        drawRect(
            brush = Brush.linearGradient(
                colors = colors.map { it.copy(alpha = 0.58f) },
                start = Offset.Zero,
                end = Offset(size.width, size.height),
            )
        )
        // 四个缓慢游走的径向光斑，叠出 mesh gradient 的层次
        val radius = size.maxDimension * 0.62f
        val t = animationTime.value * BACKGROUND_SPEED
        val centers = listOf(
            Offset(
                size.width * (0.18f + 0.10f * sin(t)),
                size.height * (0.20f + 0.08f * cos(t * 0.8f)),
            ),
            Offset(
                size.width * (0.82f + 0.10f * cos(t * 0.9f)),
                size.height * (0.78f + 0.10f * sin(t * 0.7f)),
            ),
            Offset(
                size.width * (0.22f + 0.12f * cos(t * 0.65f)),
                size.height * (0.80f + 0.08f * sin(t * 0.85f)),
            ),
            Offset(
                size.width * (0.80f + 0.12f * sin(t * 0.72f)),
                size.height * (0.20f + 0.08f * cos(t * 0.62f)),
            ),
        )
        centers.forEachIndexed { index, center ->
            val color = colors[index]
            drawCircle(
                brush = Brush.radialGradient(
                    colors = listOf(color.copy(alpha = 0.84f), color.copy(alpha = 0f)),
                    center = center,
                    radius = radius,
                ),
                center = center,
                radius = radius,
            )
        }
        // 竖直淡出，底边融进 surface，不留硬边
        drawRect(
            brush = Brush.verticalGradient(
                colorStops = arrayOf(
                    0f to Color.White,
                    0.68f to Color.White,
                    1f to Color.Transparent,
                )
            ),
            blendMode = BlendMode.DstIn,
        )
    }
}

/** 帧驱动累计时间；返回 State，调用方只在 draw 阶段读。 */
@Composable
private fun rememberAboutAnimationTime(): State<Float> {
    val animationTime = remember { mutableFloatStateOf(0f) }
    LaunchedEffect(Unit) {
        var previousFrame = 0L
        while (true) {
            withFrameNanos { frameTime ->
                if (previousFrame != 0L) {
                    animationTime.floatValue += (frameTime - previousFrame) / 1_000_000_000f
                }
                previousFrame = frameTime
            }
        }
    }
    return animationTime
}

private fun animatedGradientColors(
    animationTime: Float,
    cs: androidx.compose.material3.ColorScheme,
): List<Color> {
    val p0 = listOf(cs.primaryContainer, cs.secondaryContainer, cs.tertiaryContainer, cs.primary)
    val p1 = listOf(cs.secondaryContainer, cs.tertiaryContainer, cs.primaryContainer, cs.secondary)
    val p2 = listOf(cs.tertiaryContainer, cs.primaryContainer, cs.secondaryContainer, cs.tertiary)
    val palettes = listOf(p0, p1, p2)

    val segmentValue = animationTime / COLOR_INTERPOLATION_SECONDS
    val segment = floor(segmentValue).toInt()
    val rawProgress = segmentValue - floor(segmentValue)
    val progress = rawProgress * rawProgress * (3f - 2f * rawProgress)
    val start = palettes[segment % 3]
    val end = palettes[(segment + 1) % 3]
    return start.indices.map { index -> lerp(start[index], end[index], progress) }
}

@Composable
private fun LensMark(ring: Color, core: Color, modifier: Modifier = Modifier) {
    Canvas(modifier = modifier) {
        val r = size.minDimension / 2f
        drawCircle(color = ring.copy(alpha = 0.18f), radius = r)
        drawCircle(color = ring, radius = r * 0.78f, style = androidx.compose.ui.graphics.drawscope.Stroke(width = r * 0.16f))
        drawCircle(color = core, radius = r * 0.26f)
    }
}
