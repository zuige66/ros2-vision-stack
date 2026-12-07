<div align="center">

# 远程画面

**摄像头 → V4L2 → ROS 2 →（可选）YOLOv8 → WebSocket → 浏览器 / Android App**

端到端 18~24 ms ｜ 稳定 20 fps ｜ 浏览器零安装 ｜ 服务端不落盘

[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![ROS 2](https://img.shields.io/badge/ROS_2-Humble-22314E)
![Ubuntu](https://img.shields.io/badge/Ubuntu-22.04-E95420)
![Android](https://img.shields.io/badge/Android-remoteview-3DDC84)
![C++](https://img.shields.io/badge/C%2B%2B-17-00599C)
![Python](https://img.shields.io/badge/Python-3.10-3776AB)

[快速开始](#快速开始) · [这是什么](#这是什么) · [架构](#架构) · [配置](#配置) · [排障](#排障) · [文档](#文档)

</div>

![系统全景](docs/images/system-overview.svg)

## 这是什么

一台 Ubuntu 机器接 USB 摄像头采集，可选跑 YOLOv8 把画面里的东西认出来，
浏览器和家属手机上的「远程画面」App 都能实时看到画面和检测框。
公网靠 frp 转发一个端口，云主机只跑 frps，不存项目代码也不存帧。

| 指标 | 实测值 |
|---|---|
| 视频流 | 1280×720 @ 20 fps，MJPG 直通不重编码，JPEG 发 CompressedImage |
| 推理耗时 | YOLOv8n，GTX 1060 上 29~32 ms/帧；Pi 5 纯 CPU 约 5~8 fps |
| 端到端延迟 | 18~24 ms（局域网直连） |
| 公网带宽 | 建议压到 1.7 Mbps 以内（`-p width:=640 -p height:=480 -p fps:=15.0`） |
| 家属端 | 浏览器零安装；App 单 Activity + Compose，填一次地址和令牌 |

**为什么推理可选**：采集和推流不依赖模型；没加载权重时画面照常出，只是没有框。
工具条的「检测框」按钮会直接提示服务端是否启用了检测，不会让人以为按钮坏了。

**为什么服务端不存帧**：`cam_viewer` 内存里只留最新一帧，WebSocket 推出去就完了。
截图和录像都在端上生成，只落手机本地，不上传服务器。

## 架构

四个 ROS 2 节点/进程靠一个话题和一个 WebSocket 串起来：

| 组件 | 位置 | 语言 | 职责 |
|---|---|---|---|
| `usb_cam_link` | Ubuntu / Pi | **C++** | V4L2 取帧 → JPEG → 发布 `CompressedImage`；固定曝光/增益 |
| `cam_viewer` | Ubuntu / Pi | **Python** | 订阅 → 可选 YOLOv8 推理 → aiohttp + WebSocket 推给浏览器 |
| `frps` / `frpc` | 云主机 / 设备 | Go | 只转发 18000 端口；云主机上没有项目代码 |
| 远程画面 App | 家属手机 | **Kotlin** | WebView 嵌页面，原生补导航/设置/关于与截图录像落盘 |

**为什么不会积压**：话题 QoS 用 `BEST_EFFORT + KEEP_LAST(1)`，只保留最新一帧。
旧帧在视频流里没有价值，堆着只会涨延迟；前端收到帧时若上一帧还在解码，也直接丢。

**令牌不是登录**：它是设备 `viewer.yaml` 里的固定字符串，服务端拿它比对请求参数。
浏览器打开要带 `?token=`，首次通过种 7 天 Cookie；App 自动拼，手机上不用记。
详见 [`docs/跨网访问.md`](docs/跨网访问.md)。

## 目录结构

```
.
├── android/      远程画面 App（Compose + WebView 壳，包名 com.example.remoteview）
├── ros2_ws/      ROS 2 工作区：usb_cam_link（采集）、cam_viewer（网页）
├── scripts/      WSL / 树莓派 / PC 的启动、部署、体检脚本
├── docs/         方案、计划、验收记录、常用命令、图片
├── AGENTS.md     项目约定（含"禁止截图调试 UI"红线）
└── README.md     本文件
```

## 快速开始

### 0. 前提

- Ubuntu 22.04 + ROS 2 Humble（开发在 WSL2，插着 UVC 免驱摄像头）
- 完整 JDK 17（只编 App 时需要；VS Code 扩展自带的残缺 JRE 会缺 `jlink`）
- 树莓派上 22.04/Humble 与 24.04/Jazzy 通用

### 1. 采集端出流

两个终端，缺一不可（Windows 上在 WSL2 里跑）：

```bash
bash scripts/wsl/02_run_cam.sh             # A：采集
bash scripts/wsl/03_run_viewer.sh --yolo   # B：网页 + 检测（去掉 --yolo 就是纯预览）
```

浏览器打开 `http://<本机IP>:8000`。只有网页节点在跑时会一直显示"等待第一帧"；
启动到端口可用约 30 秒（要加载 YOLO 模型），早于 30 秒测到 000 不是故障。

树莓派上：

```bash
bash scripts/pi/install_deps.sh
bash scripts/pi/build.sh
bash scripts/pi/start_cam.sh      # 另开终端
bash scripts/pi/start_viewer.sh
```

### 2. 家属端安装

Release 包在 [`releases`](https://github.com/zuige66/ros2-vision-stack/releases)，
或自己构建：

```bash
cd android
export JAVA_HOME=/path/to/jdk-17
./gradlew assembleRelease
adb install -r app/build/outputs/apk/release/app-release.apk
```

首次打开填 frp 映射后的公网地址和令牌，点「测试连接」确认再保存。
App 的详细说明见 [`android/README.md`](android/README.md)。

### 3. 公网访问（可选）

云主机只跑 frps 转发 18000，设备端跑 frpc。公网上 SSH 到 Ubuntu 机器不通，
这是预期的——要 SSH 得单独加一条 frp 映射。详见 [`docs/跨网访问.md`](docs/跨网访问.md)。

## 配置

改 YAML 后重启节点即可，不用重编译。

`ros2_ws/src/usb_cam_link/config/cam.yaml`

| 参数 | 默认 | 说明 |
|---|---|---|
| `width` / `height` / `fps` | 1280 / 720 / 20.0 | 分辨率与目标帧率；公网带宽紧张就降到 640×480@15 |
| `fourcc` | `MJPG` | MJPG 直通不重编码，改 YUYV 会增加 CPU 负担 |
| `quality` | 80 | JPEG 质量，带宽紧张可降到 70 |
| `exposure` / `gain` | 固定值 | 避免自动曝光来回跳导致清晰度波动 |

`ros2_ws/src/cam_viewer/config/viewer.yaml`

| 参数 | 默认 | 说明 |
|---|---|---|
| `token` | 见文件 | 固定访问令牌，浏览器用 `?token=` 传；**不要提交到 git** |
| `model` | 可选 | YOLOv8n 权重路径；不填就不推理，画面照常出 |
| `port` | 8000 | 网页服务监听端口 |

环境变量（都可选）：

| 变量 | 默认 | 用途 |
|---|---|---|
| `ROS_DOMAIN_ID` | `0` | 两端必须一致，否则互相看不见 |
| `WORK` / `PROJECT` | `$HOME/ros2-vision-stack` | 脚本里的工作目录（设备上的软链） |
| `PROJECT_SRC` | `/mnt/d/Workplace/robot` | WSL 同步脚本的 Windows 源路径 |

## 排障

| 现象 | 原因 | 处理 |
|---|---|---|
| 页面一直"等待第一帧" | 采集节点没出流，或只起了网页节点 | `curl /health` 看 `frames_in/out`；起 `02_run_cam.sh` |
| 画面停住但连接还在 | 采集中断、看门狗 2 秒没收到新帧 | 看采集端终端日志；重启 `usb_cam_node` |
| `Device or resource busy` | 自启服务和手动脚本抢摄像头 | `systemctl --user stop vision-cam` 后再手动跑 |
| App 显示"令牌错误" | 令牌与 `viewer.yaml` 不一致 | 进设置页重填；浏览器可临时带 `?token=` 验证 |
| App 连不上但浏览器能开 | 地址没带协议或端口错 | 填 `http://IP:18000`，先点「测试连接」 |
| 检测框按钮点了没框 | 服务端没加载权重 | 按钮会直接提示原因；重启时加 `-p model:=<权重路径>` |
| 公网 SSH 不上 Ubuntu | 没有 SSH 映射，设备无固定公网 IP | 预期行为；局域网可 SSH，公网需另配 frp 隧道 |
| 端口 8000 起来了但 30 秒内访问失败 | YOLO 模型还在加载 | 等 30 秒再测，不是故障 |

## 性能实测

同一套链路，局域网直连与公网 frp 转发的对比与逐项数据见 [`docs/验收记录.md`](docs/验收记录.md)。

## 文档

| 文档 | 内容 |
|---|---|
| [`android/README.md`](android/README.md) | App 的功能、截图录像落盘、构建安装、调试参数 |
| [`docs/常用命令.md`](docs/常用命令.md) | 日常只用这一页 |
| [`docs/设计说明.md`](docs/设计说明.md) | 架构与每条技术取舍的实测依据 |
| [`docs/远程画面技术路线.md`](docs/远程画面技术路线.md) | 产品路线与方案选型 |
| [`docs/树莓派部署.md`](docs/树莓派部署.md) | 上电即出画面、开机自启、局域网访问 |
| [`docs/环境配置清单.md`](docs/环境配置清单.md) | 系统 / ROS / 依赖 / 环境变量 |
| [`docs/跨网访问.md`](docs/跨网访问.md) | frp 穿透与公网访问 |
| [`docs/安卓App开发计划.md`](docs/安卓App开发计划.md) | App 的迭代记录 |
| [`docs/验收记录.md`](docs/验收记录.md) | 实测数据与复现命令 |

## 已知限制

- **只支持 UVC 免驱摄像头**，同一时刻只能有一个进程占用设备。
- **单路视频流**，没有多摄像头/多家属的隔离。
- **服务端不存帧、不提供回放**，截图和录像只在手机本地。
- **公网 SSH 不通**：云主机只转发画面端口，设备无公网固定 IP。
- **App 换过包名**：从 `com.example.wheelcam` 改为 `com.example.remoteview`，
  旧安装的地址和令牌不迁移，同版本号也不会触发更新提示。

## License

[MIT](LICENSE)

---

<details>
<summary><b>English</b></summary>

A real-time camera pipeline: V4L2 capture on Ubuntu/Raspberry Pi → ROS 2 Humble →
optional YOLOv8 inference → aiohttp + WebSocket → browser and an Android companion app.

`usb_cam_link` (C++) captures JPEG frames and publishes `CompressedImage` with
`BEST_EFFORT + KEEP_LAST(1)` so the queue never builds up. `cam_viewer` (Python)
subscribes, optionally runs YOLOv8, and pushes frames plus vector boxes to any browser
over a small WebSocket protocol. A cloud host runs only frps, forwarding port 18000;
it stores neither code nor frames. Screenshots and recordings stay on the phone.

```bash
bash scripts/wsl/02_run_cam.sh             # capture
bash scripts/wsl/03_run_viewer.sh --yolo   # web + detection
cd android && ./gradlew assembleRelease    # Android app
```

</details>
