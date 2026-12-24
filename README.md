<div align="center">

# 视觉感知终端

**摄像头 → V4L2 → ROS 2 →（可选）YOLOv8 ONNX → WebSocket → 浏览器 / Android App**

**MPU-6050 姿态 + MLX-90614 红外测温 → 独立 `/ws/imu` → 网页「传感器」页**

**Y100E 4G Cat.1 DTU → 串口透传 → 云主机 TCP 9000 → 状态页 [8.219.255.21:9001](http://8.219.255.21:9001/)**

三线程解耦 ｜ 浏览器零安装 ｜ 服务端不落盘 ｜ 支持 Pi 完全独立运行 ｜ 4G 遥测上公网

[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![ROS 2](https://img.shields.io/badge/ROS_2-Jazzy-22314E)
![Ubuntu](https://img.shields.io/badge/Ubuntu-24.04-E95420)
![Android](https://img.shields.io/badge/Android-remoteview-3DDC84)
![C++](https://img.shields.io/badge/C%2B%2B-17-00599C)
![Python](https://img.shields.io/badge/Python-3.12-3776AB)

[快速开始](#快速开始) · [这是什么](#这是什么) · [架构](#架构) · [4G 遥测](#4g-遥测y100e-dtu) · [配置](#配置) · [排障](#排障) · [技术原理](#技术原理详解) · [独立运行](#独立运行不插网线不依赖路由器) · [文档](#文档)

</div>

![系统全景](docs/images/system-overview.svg)

## 演示视频

![演示动图](docs/images/demo.gif)

GIF 动图（8 fps / 420px，约 4.3 MB，循环播放）可直接在网页查看；[原视频 MP4（13.6 秒，约 32 MB）](docs/videos/demo.mp4) 更清晰。

画面包含：网页实时视频 + YOLO 检测框、顶部「传感器」页的 MPU-6050 姿态与 MLX-90614 红外温度卡片。

## 4G 遥测（Y100E DTU）

不依赖路由器/网线也能把传感器数据送到公网：Pi 的 `dtu_uplink.py` 订阅本机 `/ws/imu`
（姿态 + MLX-90614 红外），按 2 Hz 写成 JSON 行 → `/dev/ttyUSB0`（USB-TTL）→ 银尔达
**Y100E（Air780E）Cat.1 DTU** → 4G 基站/核心网 → 云主机 `8.219.255.21:9000` 接收落盘
→ 打开状态页看最新数值。

| 项目 | 说明 |
|---|---|
| 公网状态页 | <http://8.219.255.21:9001/>（黑白灰 9 张卡片，1 s 刷新；原始数据 `/latest.json`） |
| Pi 发送端 | `scripts/pi/dtu_uplink.py`，用户级服务 `dtu-uplink`（2 Hz，自动重连） |
| 云端接收端 | `scripts/relay/dtu_receiver.py`，systemd `y100e-receiver`，落盘 `/opt/y100e/data/telemetry.jsonl` |
| 接线 | USB-TTL：`TXD→底板 RXD`、`RXD→底板 TXD`、`GND→GND`，`VCC 不接`；底板独立 DC 供电 + 4G 天线 + SIM |
| 串口 / 通道 | `115200 8N1`，模块主动 TCP 出站到 `8.219.255.21:9000`（模块无需公网 IP） |
| 实测 | `valid=true, ir_valid=true, ir_obj≈22.8 °C, ir_amb≈23.5 °C, hz≈97`，约 2 Hz 刷新 |

![4G 遥测状态页](docs/images/4g-telemetry.png)

*云端状态页 `http://8.219.255.21:9001/`：横滚/俯仰/航向、芯片温度、红外物体/环境温度、采样 Hz 与在线状态（黑白灰，无小字说明）。*

![Y100E 测试底板与树莓派接线实拍](docs/images/4g-dtu-hardware.jpg)

*实拍：树莓派 5 + Y100E 测试底板（独立供电）、4G 天线、面包板与杜邦线接线；USB-TTL 只接 TX/RX/GND，VCC 不接。*

> **为什么 4G 只传遥测不传画面**：Y100E 是串口 DTU（不是 4G 网卡），串口 115200 上限约 11.5 KB/s（92 kbps），
> 现有 720p 视频流要 0.5~1.6 MB/s；Cat.1 空口上行实测也只有 1~3 Mbps。要实时画面请走
> Wi‑Fi/网线 + `frpc`，或换 Cat.4 模组当网卡；Y100E 最多做 320×240 每 2~3 s 一张的慢速抓拍。
> 完整接线、DTU 参数、排障与带宽评估见 [`docs/Y100E_4G_DTU接入.md`](docs/Y100E_4G_DTU接入.md)。

## 这是什么

一台 Ubuntu / 树莓派接 USB 摄像头采集，可选跑 YOLOv8（ONNX Runtime）把画面里的东西认出来，
浏览器和家属手机上的「视觉感知终端」App 都能实时看到画面与检测框；板载 I2C 另接
MPU-6050 与 MLX-90614，网页可切到「传感器」页看 3D 姿态、角速度/加速度与红外温度。
公网靠 frp 转发一个端口，云主机只跑 frps，不存项目代码也不存帧。

| 指标 | 实测值（树莓派 5，2026-12-24） |
|---|---|
| 视频流 | 1280×720 MJPG @ 30 fps，**MJPG 直通不重编码**，JPEG 发 `CompressedImage` |
| 预览推流 | 局域网最高 30 fps（`stream_fps=30`；设 20 可省约 1/3 带宽）；公网自动 `mode=low`：8 fps / 640px / q58，约 **0.5~0.7 Mbps** |
| 检测 | YOLOv8n ONNX（`imgsz=416`、2 线程、`det_fps=8`）；单帧约 **95~160 ms（约 6.6~10 fps）**，与预览完全解耦，框滞后 `det_age_ms` 可观测 |
| 入站延迟 | 采集时间戳 → 网页节点收到帧：**0.7~7.7 ms**（不含推理、转发与浏览器解码） |
| 传感器 | MPU-6050 约 **94~97 Hz**（Mahony 四元数滤波，静止 Roll/Pitch 噪声约 0.01°/0.006°）；MLX-90614 4 Hz，物体/环境温度 |
| 独立运行 | 支持 Pi 自建 Wi‑Fi 热点 / 4G 模组 / 本地屏，**不插网线、不依赖路由器**；见 [独立运行方案](docs/独立运行方案.md) |
| 家属端 | 浏览器零安装；Android App 单 Activity + Compose，填一次地址和令牌 |

**为什么推理可选**：采集和推流不依赖模型；`model` 留空或权重加载失败时自动退化为纯预览，只是没有框。
工具条的「检测框」按钮会直接提示服务端是否启用了检测。

**为什么服务端不存帧**：`cam_viewer` 内存里只保留最新一帧，WebSocket 推出去就完了。
截图和录像都在端上生成，只落手机本地，不上传服务器。

**为什么开检测画面也不卡**：预览和推理拆成两条路径——回调线程只覆盖最新帧并直接产出
预览帧，推理线程只追最新帧、结果写缓存，aiohttp 只推最新版本。画面帧率不再被推理耗时拖住，
检测框允许异步滞后一个推理周期（详见 [技术原理详解](docs/技术原理详解.md)）。

## 架构

四个 ROS 2 节点/进程靠一个话题和两个 WebSocket 串起来：

| 组件 | 位置 | 语言 | 职责 |
|---|---|---|---|
| `usb_cam_link` | Ubuntu / Pi | **C++** | V4L2 `mmap` 取帧 → MJPG 直通 → 发布 `CompressedImage`；固定曝光/增益；断线/卡死重连 |
| `cam_viewer` | Ubuntu / Pi | **Python** | 订阅图像 → 三线程（回调 / ONNX 推理 / aiohttp）→ `/ws` 推图、`/ws/imu` 推姿态与红外；HTTP 页面/健康/快照/调参 |
| `frps` / `frpc` | 云主机 / 设备 | Go | 只转发 18000 端口；云主机上没有项目代码，也不存帧 |
| Y100E DTU + 云端接收端 | Pi 串口 / 云主机 | 固件 / Python | `dtu_uplink.py` → USB-TTL → 4G → `dtu_receiver.py`（TCP 9000 收、HTTP 9001 看），只传 JSON 遥测 |
| 视觉感知终端 App | 家属手机 | **Kotlin** | WebView 嵌页面，原生补导航/设置/关于与截图录像落盘 |

**为什么不会积压**：话题 QoS 用 `BEST_EFFORT + KEEP_LAST(1)`，只保留最新一帧；
`cam_viewer` 内部单槽覆盖 `_raw`，WebSocket 按 `_version` 去重，只发最新帧。
旧帧在视频流里没有价值，堆着只会涨延迟；前端收到帧时若上一帧还在解码，也直接丢。

**为什么传感器单独一条连接**：姿态 100 Hz、画面 8~30 fps；`/ws/imu` 是独立 WebSocket，
每帧 JSON 约 300 字节，视频卡顿或切页都不影响姿态解算与红外读数。

**令牌不是登录**：它是设备 `viewer.yaml` 里的固定字符串（**不提交到 git**）。浏览器打开带
`?token=`，首次通过种 7 天 Cookie；App 自动拼。`/health` 免令牌仅做状态探活。
详见 [`docs/跨网访问.md`](docs/跨网访问.md)。

## 目录结构

```
.
├── android/      视觉感知终端 App（Compose + WebView 壳，包名 com.example.remoteview）
├── ros2_ws/      ROS 2 工作区：usb_cam_link（采集）、cam_viewer（网页/检测/传感器）
├── scripts/      WSL / 树莓派 / PC 的启动、部署、体检脚本
├── docs/         技术原理、方案、部署、验收记录、常用命令、图片
├── AGENTS.md     项目约定（含“禁止截图调试 UI”红线）
└── README.md     本文件
```

> 历史部署目录 `~/usb-cam-link`（连字符，指向旧结构 `.../ros2-vision-stack/usb-cam-link`）仍可工作：
> `cam_ctl.sh` 会自动识别 `~/usb-cam-link/ros2_ws` 是否存在，否则使用 `~/ros2-vision-stack`；
> WSL/Pi 脚本默认也支持就地运行（仓库根即工作目录）。

## 快速开始

### 0. 前提

- Ubuntu 22.04 / 24.04 + ROS 2（Humble 或 Jazzy）；树莓派 5 上为 Ubuntu 24.04 + Jazzy
- 完整 JDK 17（只编 App 时需要；VS Code 扩展自带的残缺 JRE 会缺 `jlink`）
- 摄像头：UVC 免驱（当前实测 1280×720 MJPG 支持 30 fps）
- 传感器（可选）：MPU-6050（I2C1 0x68）+ MLX-90614（I2C1 0x5A），`ubuntu` 需在 `i2c` 组

### 1. 采集端出流

两个终端，缺一不可（WSL2 或原生 Ubuntu 均可）：

```bash
bash scripts/wsl/02_run_cam.sh             # A：采集
bash scripts/wsl/03_run_viewer.sh --yolo   # B：网页 + 检测（去掉 --yolo 就是纯预览）
```

浏览器打开 `http://<本机IP>:8000`。只有网页节点在跑时会一直显示“等待第一帧”；
节点启动到端口可用约 30 秒（要加载模型），早于 30 秒测到 000 不是故障。

也可以一条命令（先 `colcon build` 并 source 安装目录）：

```bash
ros2 launch cam_viewer bringup.launch.py                # 采集 + 网页
ros2 launch cam_viewer bringup.launch.py yolo:=true     # 再开检测
```

### 2. 树莓派部署

```bash
bash scripts/pi/install_deps.sh
bash scripts/pi/build.sh
bash scripts/pi/start_cam.sh      # 另开终端；或装上用户级服务后用 cam_ctl 管理
bash scripts/pi/start_viewer.sh
```

Pi 5 上的日常控制（服务为**用户级 systemd**，当前默认不开机自启）：

```bash
bash ~/usb-cam-link/scripts/pi/cam_ctl.sh startall   # 采集 + 网页 + frpc
bash ~/usb-cam-link/scripts/pi/cam_ctl.sh stopall    # 一键全停（降温）
bash ~/usb-cam-link/scripts/pi/cam_ctl.sh status     # 服务/设备/端口/温度
```

传感器接线、MLX-90614 寄存器与测试方法、开机自启与烧录见 [`docs/树莓派部署.md`](docs/树莓派部署.md)。

### 3. 家属端安装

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

### 4. 公网访问（可选）

云主机只跑 frps 转发 18000，设备端跑 frpc：

```
http://8.219.255.21:18000/?token=<见 viewer.yaml>
```

公网上 SSH 到设备不通，这是预期的——要 SSH 得单独加一条 frp 映射。
公网连接会自动走 `mode=low`（8 fps / 640px / q58，约 0.5~0.7 Mbps），不把云主机带宽和隧道队列塞满。
详见 [`docs/跨网访问.md`](docs/跨网访问.md)。

### 5. 4G 遥测（可选，Y100E DTU）

Y100E 测试底板插 SIM + 4G 天线并独立供电，USB-TTL 接 Pi 后，用户级服务 `dtu-uplink`
每 2 秒把 `/ws/imu` 的姿态 + 红外 JSON 透传到云主机，手机/电脑打开
<http://8.219.255.21:9001/> 即可查看（不依赖网线/路由器，但只传遥测、不传视频）：

```bash
systemctl --user status dtu-uplink          # Pi：上行服务（需 cam-viewer 在跑）
systemctl --user restart dtu-uplink
python3 ~/usb-cam-link/scripts/pi/dtu_probe.py   # 读模块 IMEI/ICCID/信号 CSQ/通道状态
```

完整接线、DTU 参数、串口直配与排障见 [`docs/Y100E_4G_DTU接入.md`](docs/Y100E_4G_DTU接入.md)。

## 技术原理详解

想了解“为什么这么设计”，看 [`docs/技术原理详解.md`](docs/技术原理详解.md)（参考同类项目
[`zywongher/zywongher`](https://github.com/zywongher/zywongher) 的写法，按本项目实测整理）：

- 全链路图：设备层 USB/UVC、I2C → 进程间 ROS 2 DDS → 网络层 WebSocket/TCP → 应用层协议
- 通信方式与协议：为什么 MJPG 直通 + WebSocket 二进制帧，为什么不用 HTTP 轮询 / RTSP / base64
- 频率选择：30 fps 采集、8 fps 公网、8 Hz 检测、100 Hz IMU、4 Hz 红外的依据
- 延迟优化：QoS 丢旧保新、三线程解耦、令牌桶、版本去重、低带宽自适应与测量口径
- 滤波：MPU-6050 零偏校准 + Mahony 四元数 + ZUPT；MLX-90614 读数与坏值处理
- YOLO 低帧数：ONNX Runtime、416、2 线程、限速、异步框，以及还能怎么优化
- 实测数据、复现命令、与参考项目异同

## 独立运行（不插网线、不依赖路由器）

当前 Pi **已切到板载 Wi‑Fi（`wlan0` 静态 `192.168.1.51`，`zuige_wifi`）作为默认出口**，`eth0`
（`192.168.1.50`）保留为备用；实测拔掉网线（`eth0 down`）后，局域网 `http://192.168.1.51:8000`
与公网 `http://8.219.255.21:18000` 均正常（30 fps、红外在线）。要让手机/电脑不经过路由器也能看：

| 方案 | 做法 | 适用 |
|---|---|---|
| **A 自建 Wi‑Fi 热点** | 板载 `wlan0` 开 AP，手机直连访问 `http://10.42.0.1:8000` | 现场/教室演示，零外设；**不连云主机，公网入口不可用** |
| **B 4G/5G 模组** | USB dongle 或 HAT + 流量卡，`frpc` 经蜂窝网连云主机 | 真正独立、可远程 |
| **C 本地屏** | HDMI/DSI 屏 + Chromium kiosk 打开 `127.0.0.1:8000` | 完全离线，不连任何其他设备 |

> **为什么拔网线会影响访问**：数据链路（USB 摄像头、I²C 传感器、Pi 本机推理/网页）不依赖网线；
> 受影响的是"外部怎么进来"——拔掉 `eth0` 后局域网 `192.168.1.50:8000` 没了，`frpc` 也没有上行云主机
> （公网 `:18000`）的出口。Pi 5 自带板载 Wi‑Fi（`brcmfmac` 驱动、`wlan0`，支持 AP 模式），因此用
> **自建热点**后手机直连 `10.42.0.1:8000` 即可局域网访问；要同时保留公网，可让 Pi 以 STA 模式连手机热点
> （Wi‑Fi 同时承担局域网+公网上行），或加 4G 模组。单块板载 Wi‑Fi 同一时刻只能做 AP 或 STA 之一。

完整步骤、命令、回退方式和注意事项见 [`docs/独立运行方案.md`](docs/独立运行方案.md)。

## 配置

改 YAML 后重启节点即可，不用重编译。

`ros2_ws/src/usb_cam_link/config/cam.yaml`

| 参数 | 默认 | 说明 |
|---|---|---|
| `width` / `height` / `fps` | 1280 / 720 / 30.0 | 分辨率与目标帧率；带宽紧张可降 640×480 |
| `fourcc` | `MJPG` | MJPG 直通不重编码，改 YUYV 会增加 CPU 负担 |
| `buffers` | 4 | V4L2 缓冲数；实测 1 会让帧率砍半 |
| `exposure` / `gain` | 250 / 8 | 固定曝光/增益，避免自动曝光来回跳导致清晰度波动 |
| `stall_timeout` | 10.0 | 设备还在但一帧不给时的卡死重开阈值 |
| `lock_controls` | true | 锁死曝光/增益/亮度/去频闪，检测框更稳 |

`ros2_ws/src/cam_viewer/config/viewer.yaml`

| 参数 | 默认 | 说明 |
|---|---|---|
| `token` | `""`（本地填写） | 固定访问令牌；**不要提交到 git**，浏览器用 `?token=` 传 |
| `model` | `""` / 路径 | `.onnx` 走 ONNX Runtime；留空不推理；文件缺失自动退化纯预览 |
| `imgsz` | 416 | ONNX 输入尺寸；416 在 Pi 5 上约 95~160 ms/帧 |
| `threads` | 2 | 推理线程数；Pi 上留 2 核给推流/解码/IMU |
| `det_fps` | 8.0 | 检测刷新上限；0 为不限 |
| `stream_fps` | 30.0 | 预览推流上限；公网 `mode=low` 会另限到 8 fps |
| `conf` / `iou` | 0.4 / 0.7 | 置信度与 NMS 阈值 |
| `classes_csv` | `""` | 只检指定类别 id（如 `"0"` 只看人） |
| `imu_enabled` / `imu_bus` / `imu_addr` | true / 1 / 104 | MPU-6050；`imu_addr` 十进制 104=0x68，105=0x69 |
| `imu_hz` | 100.0（**浮点**） | 采样/推送频率；写成整数 `100` 会触发参数类型错误 |
| `imu_filter` / `imu_dlpf` | `mahony` / 3 | ahrs 四元数滤波；缺依赖退回内置卡尔曼 |
| `ir_enabled` / `ir_bus` / `ir_addr` | true / 1 / 90 | MLX-90614；`ir_addr` 90=0x5A；地址固定与 MPU 不冲突 |
| `ir_hz` | 4.0 | 红外读取频率；失败单独重试 2 s，不影响姿态/视频 |
| `imu_mock` / `ir_mock` | false | 无硬件调试仿真数据 |

环境变量（都可选）：

| 变量 | 默认 | 用途 |
|---|---|---|
| `ROS_DOMAIN_ID` | `0` | 两端必须一致，否则互相看不见 |
| `WORK` / `PROJECT_SRC` | 仓库自身 | WSL/同步脚本的源与工作目录；就地编译时相同 |
| `PROJECT` | `$HOME/usb-cam-link`（存在时）否则 `$HOME/ros2-vision-stack` | 树莓派脚本里的项目根目录 |

## 排障

| 现象 | 原因 | 处理 |
|---|---|---|
| 页面一直“等待第一帧” | 采集节点没出流，或只起了网页节点 | `curl /health` 看 `frames_in/out`；起 `02_run_cam.sh` 或 `cam_ctl.sh startall` |
| 画面停住但连接还在 | 采集中断、卡死看门狗未收到新帧 | 看采集端日志；`cam_ctl.sh restart` |
| `Device or resource busy` | 自启服务和手动脚本抢摄像头 | 停掉旧进程/服务后再手动跑（同一时刻只允许一个进程占设备） |
| 网页显示“传感器不可用” | I2C 未开、传感器未接、没装 `smbus2` | 看 `/health.imu.error`；`i2cdetect -y 1` 应见 `68`；MLX 0x5A 需用 `i2cget` 读，不会出现在 `i2cdetect` |
| 红外显示不可用但姿态正常 | MLX 未接好/读数异常 | 看 `/health.imu.ir_error`；接好后 2 秒内自动重连，无需重启 |
| App 显示“令牌错误” | 令牌与 `viewer.yaml` 不一致 | 进设置页重填；浏览器可临时带 `?token=` 验证 |
| 检测框按钮点了没框 | 服务端没加载模型/权重路径错 | 按钮会直接提示原因；检查 `model` 路径并重启 |
| 公网画面卡、`/health` 慢 | 隧道带宽被高清流塞满 | 确认走 `mode=low`（8 fps/640px/q58）；或加 `?fps=6&maxw=480&q=50` |
| 公网 SSH 不上设备 | 只映射了画面端口，设备无公网固定 IP | 预期行为；要 SSH 需另加 frp 隧道 |
| 端口 8000 起来了但 30 秒内访问失败 | 模型还在加载 | 等 30 秒再测，不是故障 |

## 性能实测

| 项 | 数据 |
|---|---|
| Pi 5 预览 | `fps ≈ 30`（`stream_fps=30`，1280×720 MJPG 直通） |
| Pi 5 检测 | ONNX 416 / 2 线程：`infer_ms ≈ 95~160 ms`、`infer_fps ≈ 6.6~10`、`det_age_ms` 随之为一个周期 |
| 公网 low | 截图实测 9 fps / **0.72 Mbps** / 入站延迟 1.1 ms（8 fps 上限 + 令牌桶） |
| 传感器 | MPU 约 94~97 Hz，静止 Roll/Pitch 噪声约 0.01°；MLX 4 Hz 室温实测约 21.5 °C（物体）/ 22.3 °C（环境） |
| 稳定性 | 修复 I2C fd 泄漏后 `viewer_node` 仅占 2 个 `/dev/i2c-1` fd；MLX/MPU 掉线自动重连，不影响视频 |

完整实测与复现命令见 [`docs/验收记录.md`](docs/验收记录.md) 与 [`docs/技术原理详解.md`](docs/技术原理详解.md)。

## 文档

| 文档 | 内容 |
|---|---|
| [`docs/技术原理详解.md`](docs/技术原理详解.md) | 全链路/协议/频率/延迟/滤波/YOLO 优化/独立运行原理 |
| [`docs/独立运行方案.md`](docs/独立运行方案.md) | 热点/4G/本地屏：不插网线、不依赖路由器的做法与回退 |
| [`android/README.md`](android/README.md) | App 的功能、截图录像落盘、构建安装、调试参数 |
| [`docs/常用命令.md`](docs/常用命令.md) | 日常只用这一页 |
| [`docs/设计说明.md`](docs/设计说明.md) | 架构与每条技术取舍的实测依据 |
| [`docs/远程画面技术路线.md`](docs/远程画面技术路线.md) | 产品路线与方案选型 |
| [`docs/树莓派部署.md`](docs/树莓派部署.md) | 部署、传感器接线、上电自启、局域网访问 |
| [`docs/images/demo.gif`](docs/images/demo.gif) / [`docs/videos/demo.mp4`](docs/videos/demo.mp4) | 演示动图 / 原视频（网页实时视频 + 传感器页） |
| [`docs/环境配置清单.md`](docs/环境配置清单.md) | 系统 / ROS / 依赖 / 环境变量 |
| [`docs/跨网访问.md`](docs/跨网访问.md) | frp 穿透与公网访问 |
| [`docs/验收记录.md`](docs/验收记录.md) | 实测数据与复现命令 |
| [`docs/界面设计规范.md`](docs/界面设计规范.md) | 界面与传感器页两张卡片的设计约束 |
| [`docs/Y100E_4G_DTU接入.md`](docs/Y100E_4G_DTU接入.md) | 银尔达 Y100E（Air780E）4G Cat.1 DTU：4G 遥测到公网、USB-TTL 接线、云主机接收端、Pi 发送脚本 |

## 已知限制

- **只支持 UVC 免驱摄像头**，同一时刻只能有一个进程占用设备。
- **单路视频流**，没有多摄像头/多家属的隔离。
- **服务端不存帧、不提供回放**，截图和录像只在端上生成。
- **公网 SSH 不通**：云主机只转发画面端口，设备无公网固定 IP。
- **IMU 无磁力计**：`yaw` 是近似航向（陀螺积分 + 静止回收），不是绝对方向。
- **MPU 芯片温度不是环境温度**：网页「芯片温度」仅作传感器状态参考；环境/物体温度看 MLX-90614。
- **公网 low 模式降分辨率**：640px / 8 fps 是为 ~1 Mbps 中继设计的；要高清需加带宽或换 H.264/WebRTC。
- **App 换过包名**：从 `com.example.wheelcam` 改为 `com.example.remoteview`，旧配置不迁移。
- **独立网络切换步骤未实测**：热点/4G/本地屏是整理好的可执行方案，首次操作按 [`docs/独立运行方案.md`](docs/独立运行方案.md) 保留回退手段。
- **4G DTU 只传遥测不传画面**：Y100E 是串口 Cat.1 DTU（115200 上限约 11.5 KB/s），只承载 2 Hz 姿态/红外 JSON；
  实时视频需 Wi‑Fi/网线 + `frpc` 或换 4G 网卡，Y100E 最多支持低频抓拍。

## License

[MIT](LICENSE)

---

<details>
<summary><b>English</b></summary>

A real-time camera and sensor pipeline: V4L2 capture on Ubuntu / Raspberry Pi 5 → ROS 2 →
optional YOLOv8 ONNX inference → aiohttp + WebSocket → browser and an Android companion app.

- `usb_cam_link` (C++) captures 1280×720 MJPG at 30 fps and publishes `CompressedImage`
  with `BEST_EFFORT + KEEP_LAST(1)` so the queue never builds up.
- `cam_viewer` (Python) runs three decoupled paths: ROS callback, ONNX inference worker,
  and aiohttp server. It pushes `[4B header len][JSON header][JPEG]` frames over `/ws`
  and 100 Hz IMU + 4 Hz IR temperature JSON over an independent `/ws/imu`.
- On the public relay (`frp`), connections automatically switch to `mode=low`
  (8 fps / 640 px / q58, ~0.5–0.7 Mbps); LAN connections keep full 1280×720.
- MPU-6050 is filtered with Mahony (ahrs) + stationary ZUPT; MLX-90614 provides non-contact
  object/ambient temperature over the shared I2C1 bus.
- Standalone operation without a router or Ethernet cable is supported via a Pi Wi‑Fi
  hotspot, a 4G/5G modem, or a local HDMI/DSI kiosk screen.
- A Yinerda Y100E (Air780E) Cat.1 DTU forwards 2 Hz IMU + IR JSON over the Pi UART to a cloud
  receiver (TCP 9000); a minimal black-and-white dashboard is served at
  <http://8.219.255.21:9001/> (telemetry only — not video; 115200 UART ≈ 11.5 KB/s).

```bash
bash scripts/wsl/02_run_cam.sh             # capture
bash scripts/wsl/03_run_viewer.sh --yolo   # web + detection
cd android && ./gradlew assembleRelease    # Android app
```

See [`docs/技术原理详解.md`](docs/技术原理详解.md) (Chinese) for protocols, frequencies,
latency, filtering, and YOLO optimization details.

</details>
