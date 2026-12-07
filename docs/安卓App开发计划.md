# 安卓 App 开发计划（家属端 v0.1）

> 上游方案：`实时视频_安卓方案.md`（传输与播放方式选型）、`远程画面技术路线.md`（产品路线）。
> 本文只回答一件事：**这个 App 怎么落地、分几步做、做到什么程度算完成**。

---

## 1. 现状

| 已有 | 状态 |
|---|---|
| 设备端采集 + 网页预览（`cam_viewer`，8000 端口，canvas 画 MJPEG 帧） | 可用，局域网已验证 |
| token 鉴权（`?token=xxx`，首次通过种 7 天 Cookie，`/health` 放行） | 已实现 |
| 安卓传输/播放方案（frp 反代 → MediaMTX/WebRTC 两阶段） | 只到文档，**无代码** |
| 安卓工程、APK、安装包 | **不存在** |

结论：缺的是**可安装的壳 + 配置界面 + 断线自愈**，不是播放器本身。
网页已经把画面渲染好了，App 阶段 1 的价值在"家属点开就能看、断了会自己回来"。

---

## 2. 目标与非目标

### v0.1 目标（本计划交付）

1. 一个可安装的 APK，Android 7.0（API 24）及以上可装。
2. 首次启动引导填 **服务器地址 + 令牌**，配置持久化，之后启动直接进画面。
3. 全屏、常亮、无标题栏，画面铺满，家属不需要任何操作。
4. 网络中断/换基站后**自动重连**，界面明确显示"连接中/已断开"，支持手动立即重试。
5. 令牌错误（HTTP 401）时**停止无意义重试**，提示去改令牌。
6. 退到后台停解码，回到前台自动续播（省电省流量）。

### 非目标（本阶段明确不做）

- 原生 WebRTC / ExoPlayer 播放器（阶段 2 换 MediaMTX 后再评估）
- 推送、告警、双向对讲、多设备管理、录像回看
- 应用商店上架、正式签名、混淆加固
- iOS 端

---

## 3. 技术选型

| 项 | 选择 | 理由 |
|---|---|---|
| 形态 | 原生 Kotlin + WebView 壳 | 方案文档已定：一天能出可安装的 APK；页面逻辑（重连、HUD）已在前端 |
| UI 框架 | **Jetpack Compose + Material 3 Expressive**（v0.2.0 起） | 与 `d/workplace/todo` 同一套组件与主题入口；早期零依赖 XML 版已退役，原因见第 10 节 |
| 最低版本 | minSdk 24 / targetSdk 36 | 覆盖老机型；`usesCleartextTraffic` 阶段 1 需要 |
| 构建 | Gradle 9.5 + AGP 9.3.1 + JDK 17 | 本机缓存已有，可离线构建；**必须显式设 `JAVA_HOME`**，否则会被 VS Code 的残缺 JRE 劫持（见踩坑记录） |
| 依赖 | 零第三方依赖 | 壳应用没有引入必要 |

**没有选 Flutter / 小程序的原因**：现阶段唯一要验证的是"4G 下家属能看到"，跨端收益为零，
而 Flutter 会引入一套新的构建链和 30 MB 包体。

---

## 4. 工程结构

```
android/
├── settings.gradle              # 单模块 app
├── build.gradle                 # AGP / Kotlin 插件版本
├── gradle.properties            # JVM 参数、AndroidX 开关
├── gradlew / gradlew.bat / gradle/wrapper/
└── app/
    ├── build.gradle
    └── src/main/
        ├── AndroidManifest.xml  # INTERNET + usesCleartextTraffic + configChanges
        ├── java/com/example/remoteview/
        │   ├── Prefs.kt         # 地址/令牌的读写与规范化
        │   ├── SetupActivity.kt # 首次配置 / 修改配置 / 测试连接
        │   └── PlayerActivity.kt# WebView、重连、错误分层、常亮全屏
        └── res/
            ├── layout/          # activity_setup.xml, activity_player.xml
            ├── values/          # strings / colors / themes
            ├── drawable/        # 背景、图标、按钮样式
            └── mipmap-anydpi-v26/ # 自适应图标
```

---

## 5. 关键实现点（容易踩的地方）

### 5.1 WebView 配置

```kotlin
javaScriptEnabled = true
domStorageEnabled = true
mediaPlaybackRequiresUserGesture = false   // 不设，自动播放会被拦
allowFileAccess = false
mixedContentMode = MIXED_CONTENT_COMPATIBILITY_MODE
```

### 5.2 重连分层（核心逻辑）

| 事件 | 处理 |
|---|---|
| 主框架 `onReceivedError`（断网、DNS、连接拒绝） | 显示遮罩"连接中断，N 秒后重试"，退避 3→5→8→10 秒，**不设上限**（家属可能放置很久） |
| 主框架 `onReceivedHttpError` 401 | **停止自动重试**，提示"令牌错误"，给"去设置"按钮 |
| 其他 HTTP 错误（500 等） | 按断网处理，自动重试 |
| 手动"立即重试" | 重置退避计数并马上加载 |
| `onPageFinished` | 判定为连接成功，隐藏遮罩，清零退避 |

> 网页自己也有 WS 重连，App 的页面级重试只处理"整个页面打不开"的情况，两者不冲突。
> **不要**在 WebView 里再叠一层 JS 重连（方案文档已记录，会和 `onReceivedError` 打架）。

### 5.3 地址与令牌

- 输入 `1.2.3.4:18000` 自动补 `http://`，去尾部 `/`。
- 允许直接粘贴 `http://1.2.3.4:18000/?token=xxx`，自动拆出 token，避免用户重复填。
- 拼 URL 时对 token 做 `URLEncoder`。
- 存储用 `SharedPreferences`，不写日志、不上传。

### 5.4 全屏与常亮

- `FLAG_KEEP_SCREEN_ON`（仅前台生效，退后台自动释放）。
- 隐藏状态栏/导航栏，`SYSTEM_UI_FLAG_IMMERSIVE_STICKY`；`onWindowFocusChanged` 重新贴上，
  否则下拉通知栏后导航栏不再消失。
- `configChanges="orientation|screenSize|smallestScreenSize|keyboardHidden"`，转屏不重载页面。

### 5.5 生命周期

`onPause` → `webView.onPause()`（停解码）；`onResume` → `onResume()`；`onDestroy` → `destroy()`。
后台被系统杀掉是正常的，重进由 `onCreate` 重新加载。

### 5.6 阶段 1 的硬约束（写进 App 提示）

- 服务器出网 < 2 Mbps 会持续卡顿并累积延迟，重连救不了 —— 必须先在设备端把码率压到 1.7 Mbps 以内。
- 明文 HTTP 只为打通验证，阶段 2 换 https 后要删掉 `usesCleartextTraffic`。

---

## 6. 任务分解

| 编号 | 任务 | 交付 | 状态 |
|---|---|---|---|
| M0 | 工程脚手架 + 构建链跑通 | `./gradlew assembleDebug` 出 APK | ✅ |
| M1 | 设置页（地址/令牌/测试连接/持久化） | 首次启动能保存配置 | ✅ |
| M2 | 播放页（WebView、全屏常亮、生命周期） | 能打开画面 | ✅ |
| M3 | 重连与错误分层（401 单独处理） | 拔网/关 Wi-Fi 自动恢复 | ✅ |
| M4 | 构建发布件 + 安装说明 | `app-debug.apk` 与安装命令 | ✅ |
| M5 | 文档（本文 + README 入口 + 验收清单） | 文档齐 | ✅ |
| M6 | 真机验收（需用户在 4G 环境执行） | 验收记录 | ⏳ 局域网与公网中转已过（15 fps / 5.7 Mbps，断网自愈），4G 与流量待验 |

---

## 7. 验收标准

对照 `实时视频_安卓方案.md` 第 6 节，并补充 App 自身：

- [ ] APK 能装到 Android 7+ 手机，首次启动出配置页
- [ ] 填错令牌 → 明确提示"令牌错误"，不再无限重试
- [ ] 填对后启动直接进画面，无任何多余点击
- [ ] 关 Wi-Fi 再开，60 秒内自动恢复画面（无需手动刷新）
- [ ] 锁屏再唤醒，画面自动续播
- [ ] 连续看 10 分钟，延迟不累积
- [ ] 页面退出/后台 1 分钟后回到前台，能自动续播
- [ ] 屏幕常亮，不自动熄灭

---

## 8. 风险与对策

| 风险 | 影响 | 对策 |
|---|---|---|
| 老旧国产 ROM 的 WebView 不支持某些特性 | 画面不出来 | 先在目标机确认 WebView 版本；兜底走 HLS + ExoPlayer（阶段 2） |
| 服务器带宽不足 | 卡顿、延迟累积 | 设备端降码率；App 侧只做提示，不掩盖问题 |
| 明文 HTTP + token 出现在 URL | 令牌泄露 | 阶段 1 仅临时；阶段 2 上 https/wss，token 走 Header 或短期票据 |
| 家属误改配置后看不了 | 支持成本 | 设置页保留"恢复默认/清空"，播放页右上角设置入口不显眼但可达 |
| 构建环境被 VS Code JRE 劫持 | 构建失败 | 构建脚本固定 `JAVA_HOME`（JDK 17），先 `--stop` 杀旧守护进程 |

---

## 9. 落地记录（2026-12-06）

| 项 | 实际 |
|---|---|
| 构建 | Gradle 9.5 + AGP 9.3.1 + JDK 17，`./gradlew assembleDebug` **成功** |
| 产物 | `android/app/build/outputs/apk/debug/app-debug.apk`，约 **899 KB**，debug 签名 |
| 校验 | `aapt2 dump badging`：包名 `com.example.remoteview`、minSdk 24、targetSdk 36、仅 INTERNET 权限、图标与入口正常 |
| 真机验证 | gauguinpro（Android 16 / WebView 155）+ 本机模拟服务：加载、断线遮罩、自动重连、401、404 全部通过，无崩溃。详见 `验收记录.md` 第七节 |
| 未验证 | **真实视频帧**、锁屏续播、4G 流量与延迟累积（需树莓派 + 公网地址） |
| 自动化限制 | 该机拒绝 `adb shell input`（INJECT_EVENTS），设置页的点按/输入只能手测；测试用 `run-as` 直写 prefs 注入配置 |

### 踩过的坑（写进构建配置，别再踩）

1. **AGP 9 内置 Kotlin**：不能再 `apply plugin: 'org.jetbrains.kotlin.android'`，否则直接报
   "no longer required"，而且这个异常会让 `android {}` 块根本没执行，连带报出
   "does not specify `compileSdk`" 的**假错误**。先解决插件冲突，compileSdk 的报错自然消失。
2. **新 DSL 只认赋值**：`compileSdk = 36`、`minSdk = 24`，旧写法 `compileSdk 36`（方法调用）不再生效。
3. **wrapper 生成**：本机访问 `services.gradle.org` 会失败，用
   `gradle wrapper --gradle-version 9.5.0 --no-validate-url` 生成；生成的
   `gradle-wrapper.properties` 里会留 `validateDistributionUrl=false`，不影响使用。
4. **JAVA_HOME 必须显式指定 JDK 17**：否则 Gradle 可能用 VS Code 扩展附带的残缺 JRE，
   `jlink` 缺失导致构建失败（与仓库里记录的旧问题同源）。

### 代码层面已修的问题

- `onPause` 会清掉重试定时器。原实现从设置页返回后，若画面还停在错误遮罩上，
  倒计时不会继续 —— 现在 `onResume` 检测到"遮罩可见且不是配置类错误"就立即重连。
- 错误页也会触发 `onPageFinished`。若不区分，遮罩会被误收起、重试计数被清零，
  表现为"断了但一直显示已连接"。用 `lastLoadFailed` 标记隔离。

### M6 真机验收步骤（待执行）

1. 手机上装 APK，首次启动填地址与令牌，点「测试连接」应显示"连接正常，令牌有效"。
2. 故意把令牌改错 → 应显示"令牌错误"且**不再自动重试**。
3. 改回正确令牌 → 画面出现；关 Wi-Fi 再开，60 秒内自动恢复。
4. 锁屏 1 分钟再唤醒 → 画面续播；连续看 10 分钟确认延迟不累积。
5. 结果补进 `docs/验收记录.md`。

---

## 10. UI 改版 v0.2.0（2026-12-07）

### 做了什么

| 页面 | 实现 |
|---|---|
| 设置页 | Compose M3 表单：地址/令牌 OutlinedTextField、测试连接（FilledTonalButton）、保存（Button）、结果卡片 |
| 播放页 | 原生 FrameLayout 装 WebView，上面盖透明 ComposeView：右侧竖排「设置 / 暂停」，暂停态整屏遮罩，错误态 M3 卡片 |
| 关于页 | 结构照搬 `d/workplace/todo` 的 AboutScreen：hero（镜头图形 + 版本）、应用/项目/开发者/隐私四组卡片、页脚 |

技术栈与 todo 对齐：Compose BOM `2026.06.01`、material3 `1.5.0-alpha17`、
`MaterialExpressiveTheme` + `MotionScheme.expressive()`、AGP 9.3.1 + compose 插件 2.4.10。

### 暂停 = 断流（用户问的"暂停还耗不耗带宽"）

实测（服务器侧 `ss -tin` 采样）：

| 状态 | 18000 上的连接 | 10 秒下行字节 |
|---|---|---|
| 前台播放 | 1 条 ESTAB | **6,425,916 B（约 5.1 Mbps）** |
| 按 HOME 退后台 | **0** | **0** |
| 点「暂停」（跳 about:blank） | **0** | **0** |

结论：只停渲染不关连接的话流量照走；现在暂停会销毁页面上下文与 WebSocket，
frps 上连接消失，公网下行归零。代价是恢复要重新加载页面（约 1 秒）。
注意设备端采集/编码仍在跑（本地 CPU 与相机不动），省的是公网与 4G 流量。

### 踩坑（都写进代码注释了）

1. **Compose 的 `AndroidView` 里创建 WebView，在这台设备上布局视口高度恒为 0**：
   devtools 实测 `document.documentElement` 计算高度 0，连 `height:100vh` 都是 0，
   页面 canvas 被压成 **1.45×1.45 像素**，整屏全黑。
   换回原生 `FrameLayout` 装 WebView + `ComposeView` 只画浮层，立刻正常。
2. **WebView 未完成布局就 load**：同样会把 canvas 算成 1 像素。现在 `loadWhenReady()`
   轮询 `isAttachedToWindow && width>0 && height>0` 后再加载。
3. **错误页会覆盖状态**：HTTP 401 之后 WebView 还会回调 `onReceivedError`，
   不设 `Blocked` 守卫就会从"令牌错误"降级成"连接中断"并开始重试。
4. **Chromium 默认错误页左上角有个安卓小图标**，很难看；主框架出错后跳 `about:blank` 顶掉它。
5. APK 从 899 KB 涨到 **13 MB**（debug 含 Compose 调试工具），release 会小很多。

### QA 钩子（仅 debug 包）

```bash
adb shell am start -n com.example.remoteview/.MainActivity -e screen about   # 关于页
adb shell am start -n com.example.remoteview/.MainActivity --ez paused true  # 暂停态
```

这台 MIUI 拒绝 `adb shell input`（INJECT_EVENTS），点按无法自动化；按钮的**点击回调**
因此只做了代码核对，状态与流量用上述钩子验证。

## 11. v0.3.0：单 Activity + 上下导航（2026-12-07）

用户反馈「页面拥挤、什么都往第一页放」，把原来的三个独立 Activity 合成一个：

| 结构 | 实现 |
|---|---|
| 顶栏 | `TopAppBar`：标题 + 一行状态（已连接 03:12 / 已暂停 / 连接中断）+ 右上角 **感叹号** |
| 底栏 | `NavigationBar`：画面 / 连接 / 关于 |
| 提示 | 所有说明收进感叹号弹窗（地址 / 令牌 / 带宽 / 暂停 / 中继），页面上不留小字 |
| 离开画面 | 自动 `pauseStream()`（断流），回来若之前在播放则自动续播 |

实现要点：

1. **窗口是 edge-to-edge**（targetSdk 36 强制），顶栏/底栏必须用 M3 默认 `windowInsets`
   自己吃系统栏，否则标题会压在状态栏上。
2. 布局仍是原生 `LinearLayout`：顶栏 ComposeView（wrap）→ 内容 FrameLayout（weight 1，
   内装 WebView + 浮层 ComposeView）→ 底栏 ComposeView（wrap）。WebView 保持原生 View，
   原因见上一节。
3. 主题统一 `darkTheme = true`：窗口底色是深色，之前「浅色卡片 + 黑底」会得到黑底上的深字。
4. 状态栏文字用 `PlayerUiState.paused` 驱动；切到非画面页时同时把状态置为「已暂停」，
   避免顶栏还显示"连接中"。
5. 调试钩子扩展：`-e screen setup|about|info`、`--ez paused true`（仅 debug 包）。

### 关于页与网页 HUD（2026-12-07 续）

**关于页**按 `d/workplace/todo` 的 AboutScreen 逐项照搬，只换文案：

- 固定 hero（logo 96dp + 应用名 30sp + 版本 15sp）+ mesh 渐变背景（四个游走光斑，18s 换色）；
- 列表顶部留 hero 高度的空位，内容滚动时从下面把 hero「盖住」，hero 同时淡出并缩到 90%；
- 卡片用 `primaryContainer` + `extraLarge` 圆角，行用 `ListItem`（分隔线左右缩进 16dp），
  分区标题 `titleSmall` + `primary` + Bold；
- 开发者卡片用真头像 `dev_avatar.jpg`（56dp 圆裁），点整卡弹性展开 GitHub / 博客两个外链。

**网页 HUD** 在 `≤640px` 下新增一套紧凑规则（桌面不变）：

| 区域 | 改法 |
|---|---|
| 指标 | 从 3 行 8 个块压成 **1 行 4 个胶囊**（渲染 / 端到端 / 码率 / 清晰度），其余交给「详情」 |
| 工具条 | 3×2 网格 → **单行图标**（长按有 title），不再撑出屏幕 |
| 页脚 | 隐藏长提示句与「服务端丢弃」，只留 收/发 与 连接 |

踩坑：给 `.stats` 加 `nowrap` 后整页横向溢出（flex 子项默认 `min-width:auto`），
必须同时 `min-width: 0`；`#tb-rec span` 有 `min-width: 3.4em`，只写 `.toolbar button span{display:none}`
压不住它（ID 选择器优先级更高），要显式覆盖。

## 12. 网页 UI 重构（Material Web，2026-12-07）

用户反馈「页面还是很丑、左上角绿点难看、要 Google 开源组件、不要之前样式」，于是把
`index.html` 的样式与结构推倒重写，JS 逻辑保留。

### 组件与产物

- 用 `@material/web@2.5.0`：`md-icon-button`、`md-dialog`、`md-text-button`、`md-circular-progress`
- 用 esbuild 打成单文件 `web/vendor/material-web.js`（**76 KB**），页面用 `<script type="module">` 本地加载，不走 CDN
- 主题通过 `--md-sys-color-*` 变量接管，深色底 `#0f1113`、主色 `#9ad4d2`

### 新结构

| 区域 | 内容 |
|---|---|
| 顶栏 | 标题 + `渲染 fps / 码率 Mbps / 端到端 ms` 三个数字，**无绿点、无边框、无卡片** |
| 视频 | 纯黑 `main`，canvas 等比适配 |
| 工具条 | 单行圆形 `md-icon-button` ×5（全屏/检测框/详情/截图/录制），去掉文字标签 |
| 详情 | `md-dialog`：当前帧 header + `/health` |
| 页脚 | 只留 收发 与 连接 |

### 为了少改 JS 做的三处适配

1. `dot.classList.toggle('on', on)` → `document.body.classList.toggle('live', on)`（绿点元素删除）
2. `details.classList.toggle('show')` → `md-dialog` 的 `show()/close()`、`details.open`
3. 录制计时原来写进按钮里的 `<span>`，改成写 `title` / `aria-label`

### 踩坑

- **全局 `* { margin: 0; padding: 0 }` 会把 `md-dialog` 顶到左上角**：Material 的 dialog 内部用
  `margin: inherit` 做居中，宿主的 margin 被重置成 0 后，fixed + inset:0 就贴在左上。
  改成只重置 `h1/h3/p/pre`。
- `md-icon-button` 的图标槽是**默认 slot**，写成 `slot="icon"` 反而不会被渲染（assignedSlot=null，
  SVG 尺寸 0）。直接放 `<svg>` 即可。
- 用 `chrome --headless --window-size=390,844` 截图会得到 **526px 宽**的布局（Chrome 有最小窗口宽度），
  误判成页面横向溢出。正确做法是 CDP `Emulation.setDeviceMetricsOverride`。

## 13. 真机部署与仓库分叉（2026-12-07 13:20）

网页这次不是在 Windows 上改完就算，直接部署到了设备，过程中暴露两件事。

### 服务端改动（缺一不可）

1. `viewer_node.py` 原来只注册 `/`、`/ws`、`/health`，`/vendor/material-web.js` 是 404，
   自定义元素不会升级、页面只剩裸文本。已加：
   `if os.path.isdir(web_root/vendor): app.router.add_static('/vendor', ...)`。
2. `setup.py` 的 `glob('cam_viewer/web/*')` **不含子目录**，vendor 不会装进 install；
   而且改成 `web/*` 后会把 `vendor/` 目录本身当文件拷，构建直接报
   `can't copy ... web/vendor`。现在拆成两条：`web/*.html` + 显式 `web/vendor/material-web.js`。
3. `colcon --symlink-install` 生成的 vendor 软链目标是 `build/.../vendor/material-web.js`，
   而 build 里并没有这个文件 → 软链悬空、`isdir` 为假、静态路由仍不注册。
   现场做法是往 `install/.../web/vendor/` 放**实体文件**。这个属于 colcon 的坑，后续应改在构建脚本里处理。

### embed 模式

App 自带顶栏/底栏，网页再画一遍标题就是两个「看护摄像头」。App 的 URL 现在固定带 `embed=1`：

- `body.embed header, body.embed footer { display:none }`
- `body.embed .app { grid-template-rows: minmax(0, 1fr) }` —— 只写 display:none 会让唯一剩下的
  `main` 落进 `auto` 行，画面贴顶、下面大片黑；必须同时改行模板。

### 仓库分叉（未解决，需决定）

设备上那份仓库有 **4 个从未推送到 GitHub 的本地提交**（`2ccfba9` 卡死判定、
`a4cd908` 网页调参/服务端出图/告警、`721817d` 一键起节点+CI、`afabd06` 脚本路径/ONNX），
远端这 9 个提交里没有它们。`git pull --rebase` 在 `index.html` 冲突（本地功能 JS vs 新版 UI），
已 `--abort` 回退，**没有丢任何东西**。

本次部署的临时做法：

- 以设备 HEAD 的 `index.html` 为底，把新 UI 套上去（保留「调参」面板与快捷键 T），
  手工 scp 回设备；
- 设备侧 `viewer_node.py` / `setup.py` / `index.html` 的改动**未提交**，只在工作区；
- 手机 APK 用 Windows 仓库构建（0.3.0），与设备源码不要求同步。

**要彻底解决**，需要把设备那 4 个提交推到 GitHub，再与远端这 9 个做一次真正的合并
（不是 rebase）——这属于需要你拍板的事，我没动。

## 14. v0.3.1：末轮打磨与首个 Release（2026-12-07 13:35）

- 暂停按钮从右侧居中挪到**右下角**（拇指区，不挡视频中线）。
- 关于页与 todo 一致：**没有上导航栏**，hero 直接顶到状态栏；切回其他页时顶栏恢复。
- 版本 0.3.0 → **0.3.1**（versionCode 4）。
- Release 包用调试签名（`~/.android/debug.keystore`）：与已装 debug 包同签名，可直接覆盖升级；
  换正式签名会导致所有已装用户必须卸载重装，等有分发需求再说。
- 产物：`app/build/outputs/apk/release/app-release.apk`（8.6 MB），已挂到 GitHub Release `v0.3.1`。

## 15. v0.3.2：设置页、更新检查（2026-12-07 15:20）

- 顶栏标题随页变化：画面 / 设置（About 仍然无顶栏）；底栏「连接」改名「设置」。
- 暂停按钮从右侧居中改到**右下角并抬高到网页工具条上方**（`padding bottom = 76dp`），
  解决和「全屏/检测框/详情/调参/截图/录制」那排图标重叠。
- 设置页新增**画面设置**三项，都是真生效的：保持屏幕常亮、切走时暂停、回来自动续播
  （存 `SharedPreferences`，`MainActivity.selectTab` / `onResume` 读取）。
- 关于页新增**检查更新**（参考 todo）：
  - 进页面自动请求 `api.github.com/.../releases/latest`，有新版本时 hero 下出提醒横幅；
  - 「应用」卡片里多一行「检查更新」，点击手动查，状态显示 检查中/已是最新/可更新/检查失败；
  - 更新弹窗给「下载」（浏览器打开 APK asset）和「打开发布页」。
  - 版本比较按数字段，避免 v0.3.10 < v0.3.9 这类字符串比较错误。
- 版本 0.3.2 / versionCode 5。

## 16. v0.3.2 同版本修订（2026-12-07 16:00）

- 关于页 hero 文案「看护摄像头」→「远程画面」；删除「分发方式」行（首屏因此能看到「检查更新」）。
- **版本号按要求保持 v0.3.2 (5)**，Release 资产直接替换；已装旧 0.3.2 的机器不会收到更新提示。

## 17. 后续（v0.2 起）






1. 阶段 2：设备端 H.264 硬编 → MediaMTX(WebRTC)，App 换播放地址即可，壳不用重写。
2. 事件告警：服务端推送 → App 通知栏点开即看（需要 FCM 或厂商推送，工作量另算）。
3. 多设备/多家属：设备列表 + 收藏，配置从单条改为一组。
4. 双向对讲：WebRTC 音频 track，权限模型要重新设计。

## 18. 截图/录制落盘 + 全面改名（2026-12-07 16:20）

> 本节记录 16:20 当时的实现，其中录制走 `MediaRecorder` 分片。**该方案已在真机被证伪并被
> 抓帧 + 原生编码取代**，当前实现见 §20。以下保留为决策过程记录，不回改。

### 18.1 原来为什么不能用

网页的截图/录像最终都走 `<a download>` 下载 `blob:` URL。桌面浏览器正常，
但 Android WebView 不会为 blob URL 触发系统下载，`MainActivity` 里既没有
`DownloadListener` 也没有 JS Bridge，所以 App 里点按钮基本没反应。
服务端只推帧，不保存任何图片/录像，文件全部在端上生成。

### 18.2 实现

- 新增 `CaptureBridge.kt`（`@JavascriptInterface`，注册名 `RemoteViewCapture`）：
  - `saveSnapshot(name, base64)` → `Pictures/远程画面/`
  - `beginRecording(name, mime)` → 返回会话 id，临时文件放 `cacheDir/capture/`
  - `appendRecording(id, base64)` → 分片追加写
  - `endRecording(id)` → 合并进 `Movies/远程画面/`，删临时文件
  - 四个入口都校验来源必须是用户配置的服务地址（由 `AtomicReference` 提供，
    在 `load()` 里设置；`pauseStream()` 和错误页清空），错误页/第三方页面调用一律拒绝。
- `index.html`：
  - `blobToBase64()` 用 8192 字节分块转 binary string 再 `btoa`，避免 `apply` 栈溢出；
    老 WebView 没有 `Blob.arrayBuffer()` 时退回 `FileReader`。
  - 截图：canvas → PNG → base64 → `saveSnapshot`。
  - 录制：`ondataavailable` 每片走 `appendRecording`，用 Promise 链保证顺序；
    `onstop` 再 `endRecording`，避免整段录像一次性过桥。
  - 没有 bridge 时（桌面浏览器）保持原来的 `<a download>`，行为不变。
- 存储：Android 10+ 用 MediaStore `RELATIVE_PATH` 写相册，无需权限；
  Android 9 及以下写 `getExternalFilesDir()` 下的 `远程画面/`，免运行时权限但相册看不到。
- 文件名统一 `远程画面_YYYYMMDD_HHMMSS.png / .webm`。

### 18.3 改名对照

| 原 | 新 |
|---|---|
| 包名 / namespace / applicationId | `com.example.remoteview` |
| Kotlin 源码目录 | `java/com/example/remoteview/` |
| App 名称、设置页标题 | 远程画面 |
| 网页 `<title>` / `<h1>` | 远程画面 |
| SharedPreferences 文件 | `remoteview.xml` |
| Compose 主题 | `RemoteViewTheme` |
| WebView User-Agent / JS Bridge | `RemoteView/0.3.2` / `RemoteViewCapture` |
| Release 资产名（目标） | `远程画面-X.Y.Z.apk` |
| `docs/看护产品技术路线.md` | `docs/远程画面技术路线.md` |

- 描述硬件的「USB 摄像头」改写成「摄像头」；历史验收记录里的旧包名原文保留，
  作为改名前的事实记录，不回改。
- GitHub 仓库名仍为 `ros2-vision-stack`：这是技术栈名，改了会让所有既有链接、
  `UpdateChecker` 的 API 地址失效，收益为零。
- `UpdateChecker` 优先找 `远程画面-` 开头的 APK，找不到就退回任意 `.apk`，
  这样在资产还没重传时检查更新也不会失效。
- 版本号按要求**保持 v0.3.2 (5)**。

### 18.4 已知限制

1. 换包名后手机上是另一个 App，旧地址和令牌不迁移，需要重新填一次；旧包不会自动卸载。
2. 录制中离开画面页会触发 `beforeunload` → `rec.stop()`，最后一片分片可能来不及写完。
   录制期间不要切页或按暂停。
3. WebView 对 `MediaRecorder` / `canvas.captureStream` 的支持没在真机验证（当时 `adb devices` 为空）；
   不支持时网页会明确 toast，不会假装成功。

## 19. 仓库结构拍平（2026-12-07 16:40）

用户确认「整个 git 仓库才是完整的 ROS2 项目」，取消 `usb-cam-link/` 这层历史嵌套：
`android/`、`ros2_ws/`、`scripts/`、`docs/` 全部提升到根目录，和前者平级；
根 `README.md` 合并完整文档，`.gitignore` / `.gitattributes` 也提到根。
`usb_cam_link`（ROS 包名，下划线）不变；设备上 `WORK` / `PROJECT` 默认从
`$HOME/usb-cam-link` 改为 `$HOME/ros2-vision-stack`。

编译在新路径重新验证通过（26s）。脚本同步源 `/mnt/d/Workplace/robot/usb-cam-link`
改为 `/mnt/d/Workplace/robot`，并新增 `.workbuddy/`、参考仓库、`*.lnk`、APK 的排除项，
避免把本地工作区数据同步到设备。设备端软链需重建后才能跑通，见验收记录 §7.12。

## 20. 录制改为抓帧 + 原生编码（2026-12-07 18:30）

§18 记录的 `MediaRecorder` 分片方案在真机被证伪：4 秒录制期间 `ondataavailable` 一次都不触发，
`canvas.captureStream()` 虽有 track、`state` 也确实是 `recording`，但产不出任何分片，
`endRecording` 写文件报 ENOENT。这是 WebView 的实现缺陷，不是代码顺序问题（已用 Promise 链排除）。

**新方案**：
- 网页 `toggleRecord()` 起 `beginVideo(name, w, h)`，宽度封顶 640、按画布比例算高，
  每 150 ms `grabFrame()` 把 canvas 画到临时 canvas、`toDataURL('image/jpeg', 0.72)` → `appendFrame`。
- 原生新增 `VideoEncoder.kt`：`COLOR_FormatYUV420Flexible` 的 `MediaCodec` H.264 编码器 +
  `MediaMuxer` 封装 MP4；JPEG 解 Bitmap 后转 NV12 送入；帧率 15、宽高按 2 对齐。
- `CaptureBridge` 对应把 `beginRecording` / `appendRecording` / `endRecording` 换成
  `beginVideo` / `appendFrame` / `endVideo`，会话类型持有编码器实例；`endVideo` 先 `stop()`
  再把缓存 mp4 写进 `Movies/远程画面/`。来源白名单校验不变。
- `beforeunload` 改为 `clearInterval(frameTimer)` + `endVideo(videoId)` 收尾。

**真机结果**：4 秒录制得到 640×360、61 帧、420 KB 的 MP4（`ftyp mp42`，duration=4000 ms）。
截图无需权限弹窗也确认了（MediaStore 写自有文件免权限）。

**部署注意**：公网服务返回的是设备上的旧页面，必须把桥接合并到设备 `index.html` 并保留它独有的
调参面板；备份后再上传，见验收记录 §7.15。

## 21. 紫绿色 / 截图按钮 / 英文包名（2026-12-07 18:52）

§20 的抓帧编码方案方向正确，但首次真机回放画面呈紫绿色，且截图按钮完全没反应。三个独立根因：

**21.1 录像紫绿色**
- `rgbToNv12()` 把 `Bitmap.getPixels()` 的 `0xAARRGGBB` 通道读反了：`and 0xFF` 是 B 不是 R，
  `shr 16` 是 R 不是 B。R/B 互换直接造成紫绿偏色。
- Y 平面按 2×2 块连续写 4 像素，而 NV12 要求 Y 逐行连续；UV 才是 2×2 共用一对。
- `COLOR_FormatYUV420Flexible` 把具体布局交给编码器，可能选 NV21（V 在前）导致 UV 反序。
- 修复：通道归位、Y 逐行、UV 用标准 BT.601 full-range 系数、`COLOR_FormatYUV420SemiPlanar` 明确 NV12。

**21.2 截图按钮无反应**
- 网页定义了 `screenshot()` 却从未给 `tb.shot` 绑定 click，是孤儿函数；另外 `canvas.toBlob()`
  在该 WebView 上回调不触发。CDP 直接触发 DOM click 曾掩盖了这个问题。
- 修复：补 `tb.shot.addEventListener('click', screenshot)`；截图改同步 `canvas.toDataURL()` 拿 data URL。
- 桌面浏览器无桥接时仍用 `<a download>`，行为不变。

**21.3 英文包名**
- 交付 APK 改 `remote-view-0.3.2.apk`；`UpdateChecker` 优先匹配 `remote-view-*.apk`，
  兼容旧的 `远程画面-` 资产，最后才退回任意 `.apk`。版本号保持 v0.3.2。

**21.4 排查方法论**（可复用）
- 不靠 CDP 的 `onclick` / IIFE 内部变量判断绑定与帧状态：`addEventListener` 不体现在 `onclick`，
  内部变量从外部读不到。以**文件落盘 + logcat + 真实像素**为准。
- 录像帧数骤降先看 `dumpsys power` 的 `mWakefulness`：熄屏会节流 WebView 定时器，不是编码丢帧。
- 设备页面改完要复核**线上服务**返回的 DOM，不只是设备文件；服务重载有时序。
- 详见验收记录 §7.16。
