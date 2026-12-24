<div align="center">

# 视觉感知终端 · Android

家属端安卓壳应用：把网页播放器装进 WebView，补上导航、设置、断线重连和关于页。

![Android](https://img.shields.io/badge/platform-Android-3DDC84)
![Kotlin](https://img.shields.io/badge/Kotlin-2.x-A97BFF)
![Compose](https://img.shields.io/badge/Compose-M3_Expressive-4285F4)

[功能](#功能) · [截图与录像](#截图与录像) · [令牌](#令牌) · [构建安装](#构建安装) · [调试](#调试) · [已知限制](#已知限制)

</div>

![画面页](../docs/images/app-main.jpg)

*画面页：顶栏标题与连接状态，右上角感叹号收起全部说明；视频区纯黑，工具条只有五个图标，暂停在右下角。*

## 功能

单 Activity + 底部导航，UI 用 Jetpack Compose + Material 3 Expressive。

| 页面 | 内容 |
|---|---|
| **画面** | 实时视频、检测框、工具条（全屏 / 检测框 / 详情 / 截图 / 录制）、右下角暂停 |
| **设置** | 服务器地址 + 访问令牌 + 测试连接；画面设置：保持常亮、切走时暂停、回来自动续播 |
| **关于** | 无顶栏，mesh 渐变 hero + 下拉覆盖；开发者 / 应用卡片、检查更新 |

右上角感叹号弹窗放地址、令牌、带宽、暂停、中继等说明；页面上不放成堆的小字。

![关于页](../docs/images/app-about.jpg)

*关于页：无顶栏，hero 直接顶到状态栏，内容下拉覆盖。*

## 截图与录像

画面工具条里的相机和录制按钮，**只存手机，不上传服务器**：

- 截图：`Pictures/远程画面/远程画面_时间戳.png`
- 录像：`Movies/远程画面/远程画面_时间戳.mp4`（640×360、15 fps）

Android 10+ 用 MediaStore 写相册；Android 9 及以下写应用外部私有目录（相册里看不到，
但文件管理器的 `Android/data/<包名>/files/` 下能找到），不需要存储权限。真机已确认：
整个过程**不会弹存储权限**，文件直接落到上述目录。

原理是网页经 `RemoteViewCapture` JS Bridge 把数据交给原生落盘：
- 截图：canvas → 同步 `toDataURL('image/png')` → base64 → `saveSnapshot`。
  不用 `canvas.toBlob()`：本机 WebView 的回调不触发，点按钮会毫无反应。
- 录像：每 150 ms 从 canvas 抓一帧 JPEG → `appendFrame` → 原生 `MediaCodec` 编 H.264（NV12 输入）、
  `MediaMuxer` 封 MP4。WebView 自带的 `MediaRecorder` 在本机产不出分片，故不采用。

> 录像要在屏幕点亮、App 在前台时进行。熄屏会节流 WebView 的 JS 定时器，帧数骤降甚至只剩 1 帧。

桌面浏览器没有这个桥接，截图仍走原来的 `<a download>`，录像会明确提示改用 App。
桥接只在页面来源等于已配置的服务地址时放行。

> 录制期间不要切页或按暂停：页面卸载会提前收尾，可能少录最后几帧。

## 令牌

令牌是设备 `viewer.yaml` 里的**固定字符串**，不是账号登录，也不是每次生成的。
App 保存后自动拼 `?token=`，手机上不用记。电脑浏览器直接开 `http://<设备IP>:8000`
会被拒绝，要补成 `http://<设备IP>:8000/?token=<token>`；首次通过会种 7 天 Cookie。

局域网自用可以把 `token: ""` 改回去并重启 cam-viewer，但公网 18000 会变成谁都能看。

## 构建安装

需要完整 JDK 17（VS Code 扩展自带的残缺 JRE 会缺 `jlink`）：

```bash
cd android
export JAVA_HOME=/path/to/jdk-17
./gradlew assembleDebug      # 调试包，约 13 MB
./gradlew assembleRelease    # 发布包，约 8.6 MB
adb install -r app/build/outputs/apk/release/app-release.apk
# 交付用英文名：把上面的 release 包复制为 remote-view-0.3.2.apk
```

首次打开填 `frp 映射后的公网地址`（如 `http://8.219.255.21:18000`）和令牌，先测连接再保存。

> 包名从 `com.example.wheelcam` 改成 `com.example.remoteview` 后，手机上是**另一个 App**，
> 旧地址和令牌不迁移，需要重新填一次；旧包不会自动卸载。版本号保持 v0.3.2，
> 已装旧包的用户不会收到更新提示。

## 调试

仅 debug 包生效，release 忽略：

```bash
adb shell am start -n com.example.remoteview/.MainActivity -e screen about
adb shell am start -n com.example.remoteview/.MainActivity -e screen setup
adb shell am start -n com.example.remoteview/.MainActivity --ez paused true
```

这台 MIUI 拒绝 `adb shell input`，进指定页面只能用上述启动参数。
排查 UI 一律用文本手段（`uiautomator dump` / `logcat` / CDP `Runtime.evaluate`），
不要用截图，见 [`../AGENTS.md`](../AGENTS.md)。

## 已知限制

- 真机 WebView 的 `MediaRecorder` 能进入 `recording`、`canvas.captureStream()` 也有 track，
  但 `ondataavailable` 始终不触发，产不出分片。录像已改为抓帧 + 原生编码，不依赖它。
- 暂停会跳 `about:blank` 断开视频流（服务端连接归零、不耗流量），继续观看需重新加载约 1 秒。
- 同版本号替换 APK，老用户不会收到更新提醒。

更多实现细节见 [`../docs/安卓App开发计划.md`](../docs/安卓App开发计划.md)。
