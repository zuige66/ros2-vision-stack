# AGENTS.md

本文件是给 AI Agent（以及新接手的人）看的项目约定。**优先级高于个人习惯**：与本文件冲突的做法一律以本文件为准。

---

## 1. 项目是什么

远程画面链路：Ubuntu 上的摄像头 → ROS 2 采集节点 → 网页播放器（HTTP + WebSocket）→
frp 公网映射 → 家属手机上的 Android 壳应用。

```
ros2-vision-stack/         # git 根目录，整个项目
├── ros2_ws/src/
│   ├── usb_cam_link/      # ROS 包名（下划线），采集节点（V4L2 → CompressedImage）
│   └── cam_viewer/        # 网页节点：HTTP + WS + 检测 + 录屏，web/index.html 是前端
├── android/               # 家属端壳应用（Compose + M3，单 Activity 三页）
├── scripts/               # 设备端启动/体检脚本
└── docs/                  # 方案、计划、验收记录、常用命令

注意：目录名 `usb-cam-link`（连字符）已拍平取消；ROS 包名 `usb_cam_link`（下划线）保持不变。
设备上仓库根是 `~/ros2-vision-stack`，脚本里的 `WORK` / `PROJECT` 默认指向它。
```

## 2. 绝对红线

### 2.1 不允许用截图/看图来调试

**禁止**用 `screencap` 截图 + `ViewImage`、或让模型"看一眼"图片来排查 UI/布局/渲染问题。
一次截图 + 视觉分析动辄上万 token，本项目的 UI 问题绝大多数可以用文本手段定位。

允许的排查手段（按优先顺序）：

| 目的 | 用什么 |
|---|---|
| 控件是否存在、在什么位置、什么文本 | `adb shell uiautomator dump` + 读 XML（`bounds` / `text` / `class`） |
| App 是否崩溃、加载到哪一步 | `adb logcat -d` 过滤包名与 `AndroidRuntime`、`FATAL` |
| 当前是哪个页面/哪个进程 | `dumpsys activity activities`、`dumpsys package`、`pidof` |
| WebView 里的真实布局/尺寸 | `webview_devtools_remote_<pid>` + CDP `Runtime.evaluate`（读 `getBoundingClientRect`、`getComputedStyle`） |
| 网页渲染是否正常 | `curl` 页面标记（如 `grep -c md-icon-button`）、`/vendor` 状态码、CDP 求值 |
| 视频链路是否通 | `curl /health`（frames_in/out/fps）、`ss -tin` 看连接 |
| 服务是否活着 | `systemctl --user is-active`、`journalctl --user -u <unit> -n` |

文档/验收里需要"界面长什么样"时，写**可复现的文本描述**（控件、位置、状态），不要贴图。

**唯一例外**：用户明确说"给我看看 / 截图发我 / 发个图"时，可以截图并通过资料库交付；
即便如此，也只在交付时截一次，不要为了自己判断而反复截图。

### 2.2 其他红线

- 令牌（`viewer.yaml` 的 `token`）**不得**写进任何被 git 跟踪的文件、不得提交；文档里只写"见 viewer.yaml"。
- 不要对设备仓库做 `reset --hard` / `push --force` / 删提交。该仓库有未推送的本地提交，见 §6。
- 改完文件必须同步更新对应 `docs/*.md`（用户明确要求）。
- 手机端不允许假设 `adb shell input` 可用：这台 MIUI 拒绝 `INJECT_EVENTS`，点按/滑动/唤醒全部失败。
  需要进入某个页面时用 debug 包的启动参数（见 §4）。

## 3. 常用命令

### 构建 / 安装 Android

```bash
cd android
export JAVA_HOME=~/.../jdk-17          # 必须完整 JDK，VS Code 的 JRE 会缺 jlink
./gradlew assembleDebug                # 调试包（有 debug 启动参数）
./gradlew assembleRelease              # 发布包（调试签名，可直接覆盖 debug）
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

产物：
`app/build/outputs/apk/debug/app-debug.apk`、`.../release/app-release.apk`。

### 构建 / 重启设备端网页

设备上（路径以实际为准，`~/Workplaces/ros2/ros2-vision-stack`）：

```bash
cd ros2_ws
source /opt/ros/humble/setup.bash
colcon build --symlink-install --packages-select cam_viewer
pkill -f "cam_viewer/lib/cam_viewer/viewer_node"
systemd-run --user --collect --unit=camviewer --setenv=DDS_LOCAL=0 \
  /bin/bash -lc 'bash ~/ros2-vision-stack/scripts/pi/start_viewer.sh --yolo'
```

启动到 8000 端口可用要 **~30 秒**（要加载 YOLO 模型）——早于 30 秒测到 000 不是故障。

### debug 启动参数（仅 debug 包生效）

```bash
adb shell am start -n com.example.remoteview/.MainActivity -e screen setup|about|info
adb shell am start -n com.example.remoteview/.MainActivity --ez paused true   # 验证零流量
```

release 包忽略这些参数（`isDebuggable()` 门控）。

## 4. 设备与环境事实

- Ubuntu 设备 IP 会变（DHCP）。SSH 连不上时先扫：
  `for i in $(seq 1 254); do (timeout .6 bash -c "echo >/dev/tcp/192.168.1.$i/22" 2>/dev/null && echo $i) & done; wait`
- 服务：`camnode`（采集）、`camviewer`（网页）、`frpc`（公网映射）都是 **user service**，
  用 `systemctl --user` 查；设备重启后需登录才会起（`linger=no`）。
- 公网入口：`http://8.219.255.21:18000`，健康检查 `/health` 免令牌。
- 浏览器打开要带 `?token=`，首次通过种 7 天 Cookie；App 自动拼。
- 截图/录像**只落手机**，不上传服务端：Android 10+ 走 MediaStore，
  `Pictures/远程画面/` 与 `Movies/远程画面/`；Android 9 及以下写应用外部私有目录。
  桥接名 `RemoteViewCapture`，实现见 `CaptureBridge.kt`；桌面浏览器仍走 `<a download>`。
- 包名 `com.example.remoteview`（2026-12-07 由 `com.example.wheelcam` 改来）：
  换包后手机上属于另一个 App，旧配置不迁移；历史验收记录里的旧包名是当时的事实，不要回改。

## 5. 已知坑（都踩过）

1. **Compose 的 `AndroidView` 里创建 WebView**：这台设备上布局视口高度恒为 0（`100vh` 也是 0），
   页面 canvas 被压成 1×1 像素。必须用原生 `FrameLayout` 装 WebView，Compose 只画浮层。
2. WebView 未完成布局就 `loadUrl` 同样会把页面算成 1 像素 → 用 `loadWhenReady()` 等真实宽高。
3. `viewer_node` 只注册 `/`、`/ws`、`/health`；`/vendor/*.js` 必须显式加静态路由，否则组件 404。
4. `setup.py` 的 `glob('web/*')` 含子目录会构建失败（把 vendor 目录当文件拷）；
   要拆成 `web/*.html` + 显式 `web/vendor/material-web.js`。
5. `--symlink-install` 生成的 vendor 软链可能悬空（目标在 build 里不存在）→ 往 install 放实体文件。
6. 网页 embed 模式只写 `display:none` 会让 `main` 落进 `auto` 行（画面贴顶），
   必须同时 `grid-template-rows: minmax(0,1fr)`。
7. 本机 `git push` 偶发 `schannel: missing close_notify` / 代理 502：重试 2~3 次即可，不要因此改 SSL 配置。

## 6. 仓库状态（未解决）

设备上的 clone 有 **4 个未推送到 GitHub 的本地提交**，与远端主线分叉。未经用户同意，
**不要** rebase / merge / 强制推送；如需改动先看 `git log --oneline --all --graph` 并汇报。

## 7. 发布流程

1. 改代码，更新 `docs/`（验收记录至少加一节：改了什么、怎么验的、结果）。
2. 需要发版时 **升版本号**（`versionCode` / `versionName`），构建 `assembleRelease`。
   注意：同版本号替换资产，老用户不会收到更新提示（检查更新比的是版本号）。
3. 提交并推送 `main`，打 tag `vX.Y.Z`（网络不稳时 GitHub 建 Release 会自动建 tag）。
4. 建 Release 并附 APK，资产名用英文 `remote-view-X.Y.Z.apk`：
   `POST /repos/zuige66/ros2-vision-stack/releases`，
   再 `POST <upload_url>?name=...` 上传（`Content-Type: application/vnd.android.package-archive`）。
5. GitHub API 需要 PAT（只走环境变量/本机凭据，不要写进仓库）。

## 8. 汇报风格

- 结论先行；**事实与推测分开标注**。
- 没验证的事直接说"未验证/未目视"，不要用"应该没问题"糊过去。
- 每次交付给出：改了哪些文件、怎么验证的、还剩什么风险。
