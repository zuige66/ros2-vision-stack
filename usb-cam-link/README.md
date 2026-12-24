# USB 摄像头 → ROS 2 → YOLOv8n → 浏览器实时画面 + MPU6050 3D 姿态

**USB 摄像头 → V4L2 采集 → JPEG → ROS 2 →（可选）YOLOv8n ONNX → WebSocket → 浏览器 canvas / 立方体三轴姿态**

树莓派 5 独立运行 ｜ 1280×720@30 采集 ｜ 20 fps 推流（与推理彻底解耦）｜ YOLOv8n ONNX416 ~100 ms/帧 ｜ MPU6050 100 Hz 独立通道 ｜ 浏览器零安装 ｜ 不写内核模块

[核心特性](#核心特性) · [性能实测](#性能实测树莓派-5) · [架构](#二架构三线程解耦) · [实时性原理](#四实时性原理预览与推理解耦) · [IMU 与三轴几何](#五imu-姿态链路与三轴几何) · [界面设计规范](#六网页界面设计规范) · [与同学项目对比](#七与同学项目对比吸收与改进) · [树莓派部署](#九树莓派部署) · [参数](#十参数)

**仓库**：https://github.com/zuige66/ros2-vision-stack.git（作者 lirui）

一台树莓派 5 接一颗免驱 USB 摄像头，局域网或公网任意设备打开浏览器就能看到实时画面；
打开检测后，画面里的东西由 YOLOv8n 认出来，框、类别、置信度以矢量形式叠在 canvas 上；
网页还可以切到 **传感器** 页，看 MPU6050 的姿态读数和一个随姿态旋转的**几何立方体 + 三轴坐标图**（X 红 / Y 绿 / Z 蓝），以及 MLX90614 红外测温的物体温度 / 环境温度。
预览、推理、IMU 是三条互不阻塞的链路——推理慢不会拖慢画面，视频卡不会拖慢姿态。
不写内核模块：用内核自带的 `uvcvideo` 驱动 + 自己实现的 V4L2 采集层。

## 核心特性

- **三线程解耦（实时性关键）**：ROS 回调只覆盖最新帧并立刻写预览槽；推理独立线程只追最新帧、结果写检测缓存；aiohttp 只推最新版本。画面不再"推理完才发一帧"。
- **MJPG 零重编码直通**：采集节点把摄像头原始 JPEG 原样发布；`cam_viewer` 不解码、不重新编码，单帧经过网页节点只花亚毫秒级（实测采集时间戳→节点收到 0.7~7.7 ms，平均 ~2 ms）。
- **推理可选 + 自动降级**：`model` 留空就是纯预览；权重缺失、ort/torch 异常时自动退化为纯预览，画面照常推。Pi 5 上 ONNX Runtime（imgsz=416）实测 95~110 ms/帧，约 9.5 fps，独立于 20 fps 画面流。
- **检测缓存带时间戳**：帧头带 `dets` 与 `det_age_ms`，检测框异步更新、允许滞后一个推理周期，不再阻塞画面；`/health` 暴露 `infer_fps`、`det_age_ms`。
- **IMU 独立高速通道**：MPU6050（I2C1，WHO_AM_I=0x68 已实测确认）由独立线程读取，开源库 [ahrs](https://github.com/Mayitzin/ahrs) 的 Mahony 四元数滤波消零漂，经 `/ws/imu` 以约 95~100 Hz 推送 JSON；不与图像帧绑定。
- **MLX90614 红外测温**：与 MPU6050 共用 I2C1（0x5A 不冲突），同线程 4Hz 读物体/环境温度，并入 `/ws/imu` 同一份 JSON，在网页「传感器」页的红外温度卡显示；单独失败不影响姿态。
- **三轴几何 IMU 图**：Canvas 2D 手写 3D 立方体 + 三根高亮粗箭头轴（X 红 / Y 绿 / Z 蓝，带箭头与标签），默认等轴测视角，静止时也能同时看到立方体三个面和全部三轴；随 roll/pitch/yaw 实时旋转，无 WebGL/three.js 依赖。
- **黑白灰大字界面**：纯黑白灰配色（无蓝绿渐变/光晕）、Nunito 圆润粗体大字、全部说明改为悬浮提示、Google 开源 Material Web 组件（tabs / icon button / dialog / progress，本地打包 + 本地字体）；纯静态单文件 + 本地 vendor，离线可用。
- **公网低带宽自适应**：局域网连接照旧 20 fps / 1280×720；公网经 frp 的连接自动切 `mode=low`（约 8 fps / 640px JPEG / ~0.5 Mbps），不再把云服务器带宽和隧道队列塞满，`/health` 不再被拖到几秒。
- **工程鲁棒性**：JPEG SOI/EOI 坏帧校验、V4L2 热插拔重连与卡死检测、token + 7 天 Cookie 鉴权（`/health` 免令牌）、frp 公网穿透、`/snapshot.jpg?box=1` 服务端出图、人形跳变 webhook、`/api/controls` 网页调曝光/增益。
- **可测**：`test_imu.py` + `test_viewer_helpers.py`（28 项 pytest，含 MLX90614 红外测温与 fd 泄漏回归）；`web_ui_smoke.js`（32 项前端按钮/协议/传感器切换冒烟）；`ws_check.py` 协议校验；`web_ui_smoke.js` 不依赖浏览器。

## 性能实测（树莓派 5）

环境：Raspberry Pi 5 Model B（8 GB，4×Cortex-A76）/ Ubuntu 24.04.5 LTS / ROS 2 Jazzy / Python 3.12 /
YOLOv8n ONNX（`imgsz=416`，ONNX Runtime 1.20.1）/ USB 摄像头 1280×720 MJPG@30 / MPU6050（I2C1）。
实测日期 2026-12-23，数据来自 `/health` 与 WebSocket 帧头统计（`scripts/tests` 同类探针）。

| 指标 | 优化前（单 worker：推理完才推流） | 优化后（预览/推理解耦） |
|---|---|---|
| 采集 | 1280×720 MJPG@30，约 55~60 KB/帧 | 同左，MJPG 直通零重编码 |
| 网页出流帧率 | **9.5~9.9 fps**（被推理 ~100 ms 卡住） | **19.8~20.4 fps**（`stream_fps=20`；设 `30.0` 可跟满采集 30 fps） |
| 网页帧间隔 | ~100 ms，随推理耗时抖动 | ~50 ms 稳定；画面不等推理 |
| 推理耗时 / 帧率 | ~100~110 ms，9.1~9.6 fps | 同左，但完全在独立线程（`infer_fps≈9.4~9.6`） |
| 单帧等待推理 | 每帧 ~100 ms（体感延迟主因） | **0 ms**（检测框异步滞后，`det_age_ms` 平均 ~50 ms、最大约 200 ms） |
| 采集时间戳→节点 `lat_ms` | 0.7~4.6 ms | 0.7~7.7 ms（仍不含转发/浏览器解码） |
| 端到端画面延迟 | 约 150~250 ms+，随推理抖动 | 预览路径只剩采集节拍 + 转发 + 浏览器解码（局域网 ~20 fps；公网低带宽模式 8 fps / 640×360） |
| 带宽 | ~4.4 Mbps @ ~10 fps | 局域网 ~5~9 Mbps @ 20 fps；**公网自动低带宽 ~0.48 Mbps @ 8 fps（640px JPEG q58）** |
| IMU 更新率 | 无 / 绑在图像帧率上 | **94~96 Hz 独立 `/ws/imu`**，静止 Roll/Pitch 噪声 <0.1° |

> 体感延迟对比请分清口径：`lat_ms` 是采集端时间戳到网页节点收到帧的时间（毫秒级）；
> 旧实现真正的问题是**收到帧后还要等推理结束才发**（~100 ms 固定延迟 + 抖动），
> 现在这段等待已经从预览路径移除。检测框仍会比画面慢一个推理周期，属于实时系统
> "要最新画面、框允许异步"的取舍，见下一节。

### 公网卡顿排查（2026-12-24）

把预览提到 20 fps 后，局域网正常（20 fps / 5~9 Mbps），但公网页越来越卡、`/health` TTFB 涨到 3~9 s。
在 Pi 上查 `ss -tnpq` 看到 frpc 隧道发送队列和本机 viewer→frpc 队列积到 MB 级：18~20 fps 的
720p MJPG（约 9 Mbps）远超云端 frp 中继可用带宽（约 1 Mbps），TCP 队列越堆越深，画面和接口请求一起排队。

修复：**按连接限速/降码率，而不是全局降帧**。

- 统一入口 `viewer_node.py:_ws`：局域网连接（`?lan=1`）保持 20 fps / 1280×720 原始 MJPG；
  公网页面自动请求 `?mode=low`（8 fps、缩到 640px、JPEG q58，Pi 5 上约 5~7 ms/帧转码）；
  旧页面漏带参数时，来自回环（frp 转发）的连接也默认按 low 处理，避免再次塞满隧道。
- 实测公网：`fps=8`、码率 **0.48 Mbps**、节点延迟 ~2 ms、`/health` TTFB **0.13 s**（此前 3~9 s）；
  浏览器加载 ~1.0 s，画面 640×360 显示但检测框仍按原图 1280×720 坐标缩放对齐。
- 可用 `?mode=low&fps=6&maxw=480&q=50` 进一步降码率；`fps`/`maxw`/`q` 也可单独覆盖。

## 实际效果

| 图一 · 本机（Ubuntu 台式机） | 图二 · 局域网另一台电脑 |
|---|---|
| <img src="docs/images/local-view.jpg" width="440" alt="本机浏览器里的画面"> | <img src="docs/images/lan-view.jpg" width="440" alt="局域网笔记本访问同一路流"> |
| `http://localhost:8000`，摄像头对着房间 | 笔记本打开 `http://10.44.213.201:8000`，**客户端零安装** |

图二是实拍：左边显示器是采集/网页节点的日志，右边笔记本浏览器里是同一路画面。
两台机器只共用同一个 Wi-Fi，笔记本上没装 ROS、没装 Python、没装任何插件，
打开浏览器就是实时画面——这就是模式 B（一体式）要交付的形态。

**开了 YOLO 之后**（实拍，`--yolo` 启动）：

<img src="docs/images/yolo-view.jpg" width="720" alt="浏览器里的检测框：keyboard 79%">

框和标签是前端 canvas 画的，图像本身不二次编码，所以延迟和纯预览时一样。
标签里的百分比是置信度，画面暗到只有键盘轮廓时它仍能认出来（`keyboard 79%`）。

**当前界面与解耦后的推流**（树莓派 5 + 黑白灰大字界面，实测截图）：

<img src="docs/images/stage-view.png" width="720" alt="黑白灰界面：画面、白色检测框与顶部帧率/码率/入站延迟">

顶部是实时读数（帧率 / 码率 / 入站延迟），画面上的检测框为白色矢量框；
同一时刻的 `/health`：`fps 20.1`、`infer_fps 9.2`、`infer_ms 108.7`、`det_age_ms 35.9`。
画面流不等推理，检测框按推理节奏异步刷新。

**IMU 页**（实拍，MPU6050 静止在桌面，几何立方体 + 三轴坐标 + 实时读数）：

<img src="docs/images/imu-view.png" width="720" alt="IMU 姿态页：立方体与 X/Y/Z 三轴几何图、Roll/Pitch/Yaw 读数">

本机实测（Ubuntu 22.04 台式机 + USB 摄像头 + GTX 1060）：

| 指标 | 实测值 |
|---|---|
| 采集 | 1280×720 @ 20 fps，MJPG 直通，JPEG 质量 80（这颗模组 720p 上限就是 20 fps） |
| 网页出流 | 19.5~19.9 fps，每帧约 57 KB，带宽约 **9 Mbps** |
| YOLOv8n 推理 | **29~32 ms/帧**（GPU，imgsz 640）；同机纯 CPU 是 565 ms |
| 检测框 | 前端 canvas 绘制，随帧下发，不额外占带宽 |
| 局域网访问 | 另一台电脑浏览器直开 `http://<IP>:8000`，客户端不装任何东西 |

> **环境已经装好，只想再跑一次？**两个终端：
> ```bash
> bash ~/usb-cam-link/scripts/wsl/02_run_cam.sh            # 终端 A：采集
> bash ~/usb-cam-link/scripts/wsl/03_run_viewer.sh --yolo  # 终端 B：网页 + 检测
> ```
> 浏览器开 `http://<本机IP>:8000`（`--yolo` 去掉就是纯预览）。
> **两个终端都要在跑**：只有网页节点时，页面会一直"等待第一帧"。

---

## 一、先回答"USB 驱动"这件事

老师说的"做一个 USB 的驱动，放到 Linux 内核上，让 Linux 读到摄像头数据"，
在 Linux 上的实际落地分两层，本项目做的是**上层那一层**：

```
┌──────────────────────────────────────────────────────────┐
│ 内核态：uvcvideo.ko（Linux 自带，不用你写）               │
│   USB 主机控制器收到 URB 中断 → 解析 UVC 协议（VS/VC）    │
│   → 把等时传输的原始帧放进 vb2 缓冲区队列                 │
│   → 注册字符设备 /dev/videoN，实现 V4L2 ioctl 接口        │
└───────────────────────────┬──────────────────────────────┘
                            │  ioctl(VIDIOC_*) + mmap + poll
┌───────────────────────────▼──────────────────────────────┐
│ 用户态：本项目的 usb_cam_link（这才是要写的代码）          │
│   S_FMT 协商格式 → REQBUFS 申请缓冲 → mmap 映射           │
│   → QBUF 入队 → STREAMON 开流 → DQBUF 取帧 → 编码 → 发布  │
└──────────────────────────────────────────────────────────┘
```

判断依据：只要摄像头是 **UVC 免驱**（插上 `dmesg` 里能看到 `uvcvideo` 绑定），
内核已经把它变成一个标准 V4L2 设备，**任何"自己写 USB 驱动"的工作都是重复造轮子**。
真正的内核模块只有在设备走厂商私有协议（非 UVC）时才必要。

如果你后面需要向老师演示"驱动确实在内核里"，最直接的证据不是代码，而是这几条命令：

```bash
lsusb                                   # 看到摄像头的 VID:PID
sudo dmesg | grep -i uvcvideo           # 看到 uvcvideo 绑定 + 分辨率列表
lsmod | grep uvcvideo                   # 看到模块已加载
ls -l /dev/video*                       # 看到注册出来的字符设备
v4l2-ctl --list-devices                 # 看到 driver name 与 bus info
```

## 二、架构（三线程解耦）

```
USB 摄像头（UVC，1280×720 MJPG@30）
        │  V4L2：ioctl + mmap + poll（usb_cam_node，C++）
        ▼
  /image_raw/compressed  ← JPEG 原样直通，QoS BEST_EFFORT + KEEP_LAST(1)
        │  DDS / RTPS（同机共享内存，不排队）
        ▼
  cam_viewer（Python，单进程三线程）
  ├─ ROS 回调线程：覆盖最新 JPEG；≤0.1 ms 内写预览帧头（带检测缓存）并 +版本号
  ├─ 推理线程：只取最新帧 → YOLOv8n ONNX(416) ≈100 ms → 写检测缓存（不碰输出槽）
  └─ aiohttp 线程：/ws 每 5 ms 查版本号，变了就推；/ws/imu 独立推姿态；HTTP API
        │
        │  WebSocket /ws：二进制帧 [4B 小端头长][JSON 头][JPEG 原图]
        │  WebSocket /ws/imu：约 100 Hz JSON 姿态
        ▼
  浏览器：canvas 解码 JPEG + 用帧头 dets 画矢量框；IMU 页用 Canvas 2D 渲染立方体 + 三轴

MPU6050（I2C1 0x68）
  └─ ImuReader 线程（100 Hz 采样、ahrs Mahony 四元数滤波、静止检测）→ snapshot 槽 → /ws/imu
```

常用部署也含 frp 公网穿透：Pi 上 `frpc` 把本机 8000 映射到云端 `frps` 的远端端口；
网页与 WebSocket 共用同一鉴权（`?token=` 首次种 7 天 Cookie），`/health` 免令牌。

| 节点 / 线程 | 语言 | 职责 | 不做的事 |
|---|---|---|---|
| `usb_cam_node` | C++ | V4L2 取流、MJPG 校验/直通、发布 `CompressedImage` | 不解码、不推理 |
| `cam_probe` | C++ | 摄像头体检：格式、分辨率、帧率、控件能力 | 不进 ROS 图 |
| `cam_viewer` ROS 回调 | Python | 只存最新帧 + 拼预览帧头 | 不做推理 |
| `cam_viewer` 推理线程 | Python | 只追最新帧做 YOLO，写检测缓存 | 不阻塞画面 |
| `cam_viewer` HTTP/WS | Python aiohttp | 推送帧、IMU、截图、调参、鉴权 | 不做推理 |
| `ImuReader` | Python | MPU6050 采样 + ahrs Mahony 四元数滤波 + 静止判定 | 不碰图像 |

两个节点发布/订阅的关系只有一条图像话题 +（可选）一条检测结果话题；IMU 不进 ROS 图，
直接由节点内线程提供 `/ws/imu`，少一层转发延迟，也不依赖 vision_msgs。

## 三、目录结构

```
usb-cam-link/
├── ros2_ws/src/
│   ├── usb_cam_link/                  [C++ / ament_cmake]
│   │   ├── include/usb_cam_link/      v4l2_camera.hpp, v4l2_controls.hpp
│   │   ├── src/
│   │   │   ├── v4l2_camera.cpp        V4L2 八步：S_FMT/REQBUFS/mmap/QBUF/STREAMON/DQBUF
│   │   │   ├── v4l2_controls.cpp      曝光/增益/亮度按固定顺序锁死 + 回读校验
│   │   │   ├── cam_node.cpp           ROS 节点：取帧 → JPEG → 发布
│   │   │   └── probe_main.cpp         体检工具（纯 C++，不依赖 ROS）
│   │   ├── config/cam.yaml            全部参数，改完重启即可
│   │   └── launch/cam.launch.py
│   └── cam_viewer/                    [Python / ament_python]
│       ├── cam_viewer/viewer_node.py  订阅 + 预览线程 + 推理线程 + aiohttp（/ws、/ws/imu、/snapshot.jpg、/api/controls）
│       ├── cam_viewer/imu.py          MPU6050 I2C 驱动 + ahrs Mahony/Madgwick 四元数滤波（缺依赖退回卡尔曼）+ 相对姿态 + mock
│       ├── cam_viewer/mlx90614.py     MLX90614 红外测温 SMBus 驱动（物体/环境温度）+ mock
│       ├── cam_viewer/web/index.html  前端单文件：黑白灰大字 UI + canvas 画面 + 立方体三轴几何
│       ├── cam_viewer/web/vendor/     本地 vendor（material-web 2.5.0 打包 112KB + Nunito woff2，离线可用）
│       ├── test/                      pytest：imu / jpeg_size / 控件名校验（不需要设备）
│       ├── config/viewer.yaml
│       └── launch/
│           ├── viewer.launch.py
│           └── bringup.launch.py      一条命令起采集 + 网页（yolo:=true 开检测）
├── scripts/
│   ├── pc/attach_camera.ps1           Windows 侧把摄像头直通进 WSL
│   ├── wsl/
│   │   ├── 00_install_ros_humble.sh   装 ROS 2 Humble + 依赖（含自动选源）
│   │   ├── 01_sync_build.sh           同步源码到 WSL 家目录并编译
│   │   ├── 02_run_cam.sh              起采集节点
│   │   ├── 03_run_viewer.sh           起网页节点
│   │   ├── 04_build_probe_only.sh     没装 ROS 时单独编体检工具
│   │   ├── lib_mirror.sh              镜像实测与选源的公共函数（被 00/07 source）
│   │   ├── 05_switch_apt_mirror.sh    历史工具：只换清华（已不推荐）
│   │   ├── 06_fix_apt_proxy.sh        历史工具：只开 DIRECT（已并入 07）
│   │   ├── 07_pick_apt_mirror.sh      实测七镜像挑能下 .deb 的源（403 时用它）
│   │   ├── 08_diag_pipeline.sh        链路体检：真实 V4L2 吞吐 / ROS 侧是否通
│   │   ├── 10_run_fake_cam.sh         起合成帧源（没摄像头/坏帧时验链路）
│   │   ├── 11_focus_check.py          实时对焦评分：调镜头时看数字，不靠眼睛
│   │   └── 99_check_env.sh            环境自检
│   ├── tests/
│   │   ├── ws_check.py                网页协议校验：HTTP/握手/帧格式/JPEG/节奏
│   │   ├── web_ui_smoke.js            前端按钮冒烟（node 跑，不需要浏览器）
│   │   ├── fake_cam.py                合成帧源：棋盘格+帧号+色带，替代摄像头
│   │   └── pub_image.py               把一张照片当摄像头发（验检测用）
│   ├── pi/
│   │   ├── env.sh                     公共环境：按 /opt/ros/* 探测发行版（Humble/Jazzy 通用）
│   │   ├── install_deps.sh            apt 运行时依赖（aiohttp/opencv/v4l-utils）+ ahrs 滤波库
│   │   ├── wheels/ahrs-0.4.0-py3-none-any.whl  离线 wheel（pip 源缺包时用）
│   │   ├── install_yolo.sh            torch + ultralytics + 权重（numpy 钉 <2）
│   │   ├── export_onnx.sh             导出 ONNX / ncnn：Pi 上纯 CPU 推理快 2~3 倍
│   │   ├── build.sh                   树莓派上编译
│   │   ├── start_cam.sh               前台手动跑采集（调试）
│   │   ├── start_viewer.sh            前台手动跑网页（调试）
│   │   ├── install_service.sh         装两个开机自启服务（用户级 systemd + linger）
│   │   ├── vision-cam.service.in      采集服务模板
│   │   ├── vision-viewer.service.in   网页服务模板
│   │   ├── net_info.sh                局域网访问地址自检（IP/端口/防火墙/自测）
│   │   └── cam_ctl.sh                 status/start/stop/restart/log/dev/url
│   ├── relay/                        云端中转（跨网用，阶段 1 frp / 阶段 2 MediaMTX）
│   │   ├── start_relay.sh            在 VPS 上起 frps 或 mediamtx
│   │   └── push_h264.sh              设备端摄像头 -> H.264/MPEG-TS -> SRT 推流
│   └── fetch_model.sh                 下载 yolov8n.pt
└── docs/
    ├── images/                        README 用的两张实拍/截图
    ├── 设计说明.md                    每个技术取舍的依据（含 V4L2 细节）
    ├── 树莓派部署.md                   Pi 5 上电即出画面 + 局域网浏览器访问的完整流程
    ├── 常用命令.md                    按场景查的命令清单（含"看本机 IP / 异机访问"）
    ├── 验收记录.md                    每轮实测的数据留档
    └── 环境配置清单.md                 版本清单、WSL 与树莓派的差异
```

## 四、实时性原理：预览与推理解耦

### 1. 旧实现慢在哪

旧版 `cam_viewer` 只有一个 worker：`取帧 → 推理（~100 ms）→ 写输出槽 → 推流`。
于是：

```
采集 30 fps ──► [ 推理 100 ms ] ──► 推流 10 fps
                   ▲ 每帧都要在这里排队等
```

推理不仅把帧率压到 ~10 fps，还把**每一帧的发送时间推迟了约 100 ms**；推理偶发抖动
（实测 100~255 ms）时画面跟着抖。`header.lat_ms` 只有 ~2 ms 会让人误以为"延迟很低"，
但那是"节点收到帧"的时间，真正到浏览器还要再加上推理等待。

### 2. 新实现的三步

1. **ROS 回调线程**（`_on_image`）：只做 `bytes(msg.data)`、覆盖 `_raw`、`_raw_seq++`。
   拿到最新帧后直接生成预览帧头并写入 `_out`、`_version++`——不推理、不重新编码，
   单帧耗时约 0.1 ms。
2. **推理线程**（`_worker`）：等 `_raw_seq` 变化，取最新 JPEG 解码 → YOLO ONNX 推理
   → 把 `dets` 列表整体替换到 `_dets`、记录推理完成时刻 `_det_at`。推理慢时自然跳过
   中间采集帧，绝不影响预览输出槽。
3. **aiohttp 线程**：`/ws` 每 5 ms 查一次 `_version`，有变化就把最新
   `[4B][JSON][JPEG]` 发给每个客户端；没变化不占带宽。

```
采集 30 fps ──► 预览路径（0 ms 等待）────────────► 推流 20 fps
        └────► 推理线程（~100 ms）─► 检测缓存 ─► 帧头 dets（最多滞后一个推理周期）
```

### 3. 帧头与节流

`[4B 小端头长][JSON 头][JPEG 原始字节]`，JSON 头字段：

| 字段 | 含义 |
|---|---|
| `w` / `h` / `bytes` | 原图宽高与 JPEG 字节数 |
| `det` | 检测模型是否启用（未启用时前端不画框并提示） |
| `dets` | 最近一次检测结果缓存（`x1,y1,x2,y2,cls,name,conf`，原图像素坐标） |
| `infer_ms` | 最近一次推理耗时（ms） |
| `lat_ms` | 采集端时间戳 → 网页节点收到帧的时间（ms）；时间戳缺失为 -1 |
| `det_age_ms` | 检测缓存距今的时间（ms）；未推理过为 -1；视觉上等于"框比画面慢多久" |
| `n` | 检测框数量（`len(dets)`） |
| `fps` | 预览输出帧率（最近窗口） |

- **`stream_fps` 令牌桶**：采集 30 fps、上限 20 fps 时不是"每两帧发一帧"（会掉到 15 fps），
  而是容量为 2 的令牌桶按 2/3 比例均匀出帧，实测 **19.8~20.4 fps**；设 `0` 表示不节流。
- **按连接节奏控制**：`stream_fps` 是全局上限；每条 `/ws` 连接另有独立令牌桶（`lan=1` 20 fps；
  公网 `mode=low` 8 fps + 640px 缩小重编码），避免慢链路把 frp/客户端缓冲堆满。
- **前端丢旧**：浏览器解码期间到达的新帧直接丢弃（`if (decoding) return`），永远不让
  解码队列积压；检测框坐标是原图像素坐标，缩放后与当前帧天然对齐。
- **框滞后但画面不卡**：这是实时系统的取舍——人眼对画面流畅度远比对框的 100 ms 滞后敏感。
  帧头带 `det_age_ms` 方便观察和后续做预测（如速度补偿）。

## 五、IMU 姿态链路与三轴几何

### 1. 硬件与参数

型号：**MPU-6050**（常见 GY-521 模块，`WHO_AM_I(0x75)` 实测读回 `0x68`）。接树莓派 I2C1（40pin 物理引脚）：
`VCC→3V3(pin1)`、`GND→GND(pin6)`、`SDA→GPIO2(pin3)`、`SCL→GPIO3(pin5)`，AD0 接 GND 时地址 `0x68`
（参数 `imu_addr: 104`）；`imu_enabled: true` 才会碰 I2C，`imu_mock: true` 可不接硬件演示。需要 `smbus2`、
`ahrs`（可选，缺了退回内置卡尔曼）与 `/dev/i2c-1`（`i2c` 组权限）。启动后前约 2 秒静止校准陀螺零偏与重力基准，
之后 `roll/pitch` 是相对校准姿态的增量（静止为 0°）。

**红外测温：MLX90614**（GY-906 等 4 脚模块，地址 `0x5A`，参数 `ir_addr: 90`），与 MPU6050 **共用 I2C1**：
`VCC→3V3(pin1)`、`GND→GND(pin6)`、`SDA→GPIO2(pin3)`、`SCL→GPIO3(pin5)`（SDA/SCL 直接并联，地址不冲突）。
读温走 SMBus（100kHz）：寄存器 `0x06` 环境温度 TA、`0x07` 物体温度 TOBJ1（`0x08` 是 TOBJ2，
单区模块恒 0 不可用），`°C = raw*0.02 - 273.15`。`i2cdetect` 用 read byte 探针，MLX90614 会 NACK，
**扫描看不到 `5a` 属正常**；用 `i2cget -y 1 0x5a 0x06 w` / `0x07 w` 能读到约 `0x39xx` 即正常。
`ir_enabled: true` 时由同一 `ImuReader` 线程按 `ir_hz`（默认 4Hz）读取，并入 `/ws/imu` 同一份 JSON；
红外初始化失败或中途掉线只在网页显示"不可用"并每 2 秒重试，**不影响姿态与视频**。`ir_mock: true` 可无硬件演示。

MPU6050 **自带片上温度传感器**（寄存器 `0x41/0x42`，`temp = raw/340 + 36.71`），网页「芯片温度」显示的就是它；
测的是芯片结温（自热后比环境高 1~3°C），只适合看传感器是否过热，**不能当环境/物体测温**；
物体/环境温度看 MLX90614 的「红外温度」。

### 2. 数据流与解算

```
MPU6050 14B 原始数据 (ax,ay,az,temp,gx,gy,gz)
   ├─ 加速度计归一化 → gravity_basis → relative_tilt → acc_roll / acc_pitch
   ├─ 陀螺仪扣零偏 → gx/gy/gz (°/s)
   ├─ ahrs Mahony（6 轴，无磁力计，k_P=1.0/k_I=0.3）：四元数姿态 + 零偏在线估计
   │    加速度模长偏离 1g 时只做陀螺积分（不被运动加速度带偏）
   ├─ 机体重力向量 → relative_tilt → roll / pitch（相对校准姿态）
   ├─ 静止检测（三轴角速度 <1.5°/s 且模长偏离 <0.35 m/s²）→ 显示 yaw 缓慢衰减
   └─ yaw：无磁力计，仅陀螺积分 + 静止回收（相对近似航向）
              │ 约 100Hz 更新 snapshot（带 seq）
              ▼
     /ws/imu JSON：valid, calibrating, still, t, roll, pitch, yaw,
                   gx, gy, gz, ax, ay, az, temp, hz, mock, filter, error,
                   ir_valid, ir_obj, ir_amb, ir_error（MLX90614，默认 4Hz 更新）
```

IMU 与图像完全解耦：`ImuReader` 是独立线程，`/ws/imu` 是独立 WebSocket 路由，
视频卡顿/切到传感器页关闭图像 WS 都不影响姿态/红外流。网页切到传感器页时关闭 `/ws`（省带宽/CPU），
切回摄像头再重连 `/ws`；`/health.imu` 免 token 可探活。MPU6050 硬件缺失或 I2C 失败时只在传感器页
显示"传感器不可用"，视频链路照常；MLX90614 单独失败只显示红外不可用，姿态照常。

网页端**不做插值/平滑**：后端 Mahony 四元数滤波已经把噪声滤过（静止 roll/pitch 噪声 <0.01°），
100 Hz 数据在 rAF 下直接渲染；文字面板节流到约 20 Hz（3D 立方体仍每帧用最新数据），避免 100 Hz 写 DOM 拖慢主线程。
二次平滑只会额外引入几十到上百毫秒滞后。

### 3. 网页里的立方体 + 三轴几何图

IMU 页不再画 PCB 元件建模，而是一个简洁的几何图形（Canvas 2D 手写，无 WebGL/three.js 依赖）：

- **立方体**：6 个面按法线做背面剔除，灰阶按面法线与光照方向点积分层（26~84 灰），
  白色描边圆角连接；默认把视角预先旋转成等轴测（pitch +26° / yaw +38°），
  这样传感器静止（角度≈0°）时也能同时看到三个面和 X/Y/Z 三轴，而不是只看到正对镜头的一个面。
- **三轴（视觉重点）**：X 红 `#ff5a5f`、Y 绿 `#45d07c`、Z 蓝 `#4c9cff`，从中心向外画粗实线
  + 大箭头；负半轴用同色细虚线表示；轴标签用 900 字重圆体大字带深色描边，并夹紧在画布内防裁切。
- **参考系**：纯黑底 + 中性灰刻度环（45° 主刻度/15° 次刻度）+ 随 roll 反向倾斜的虚线地平线；
  无渐变、无光晕，整页唯一彩色就是三轴本身，便于一眼分辨方向。
- **性能与适配**：每帧只算 6 个面 + 3 条轴，桌面/手机都是 60 fps；画布按 DPR 自适应，
  手机竖屏自动切上下布局、画布高度 `min(38vh, 360px)`。

## 六、网页界面设计规范

> 2026-12-24 按用户反馈重做界面。这四条是长期约定，后续改页面也要遵守（完整版见
> [`docs/界面设计规范.md`](docs/界面设计规范.md)）：
>
> 1. **简单配色，尽量黑白灰**：主色只有黑/白/灰，禁止蓝绿渐变、霓虹光晕、彩色卡片背景；
>    仅 IMU 的 X/Y/Z 三轴允许用红/绿/蓝区分方向。
> 2. **文字全部增大、加粗、圆润**：统一用 Nunito（拉丁/数字，本地 woff2 变量字体）+ 中文
>    Noto Sans SC / PingFang SC，字重 700~900；标题 24~28px、正文 15~19px、指标读数 32px、
>    IMU 角度 50px；不用细体小字。
> 3. **不放小字提醒，提醒全部悬浮显示**：页面只保留标签和数值；说明文字统一写在
>    `data-tip` 属性里，鼠标悬浮或键盘聚焦时弹出白底黑字大号圆角气泡（16px/700），
>    按钮、指标、IMU 读数、底部状态都这么处理。
> 4. **组件用 Google 开源 Material Web，布局大气**：`@material/web` 2.5.0 用 esbuild 本地打包成
>    `web/vendor/material-web.js`（112KB，离线可用），使用 `md-tabs`/`md-primary-tab`、
>    `md-filled-tonal-icon-button`、`md-filled-button`、`md-dialog`、`md-circular-progress`；
>    图标采用 Material Icons 路径、本地内联 SVG；留白宽松、控件 48~54px、圆角 18~26px/999px。

### 落地细节

- **布局**：顶栏 84px（品牌 + Material tabs + 帧率/码率/入站延迟三个大号读数）；画面区全幅
  canvas + 四角灰色取景框；底部浮动胶囊工具条（全屏 / 检测框 / 详情 / 调参 / 截图 / 录制）；
  底栏只留帧数、连接、检测状态、分辨率，标签在左、粗体数值在右（14~17px，不是小字提醒）。
- **IMU 页**：左侧立方体+三轴几何图（`#0b0b0b` 平色底、1px 边框、26px 圆角），右侧
  MPU-6050 标题 + 状态胶囊 + Roll/Pitch/Yaw 50px 大数字 + 采样/温度 + 角速度/加速度；
  原来那段"角度为相对校准姿态…"的说明已删掉，改成悬停在标题/角度行时显示。
- **细节**：`prefers-reduced-motion` 关闭呼吸灯与过渡；保留键盘 focus-visible 大号焦点框；
  检测框改黑白灰阶；详情弹窗 `md-dialog` 黑灰配色 + `md-filled-button` 关闭；
  原来的 Material 弹窗行为、全部 DOM ID 和 32 项 `web_ui_smoke.js` 断言保持不变。
- **设计输入**：本地没有现成 UI skill，参考 Anthropic 官方 `frontend-design` skill 的方法
  （先定主题与 token 再写样式，避免模板化卡片堆叠）；组件与字体均来自 Google/开源社区并本地化，
  页面运行时不请求任何外部 CDN。

## 七、与同学项目对比：吸收与改进

对比对象：[`github.com/zywongher/zywongher`](https://github.com/zywongher/zywongher)
（`vision_project`：`vision_cam` / `vision_detect` / `vision_probe` / `vision_imu` 四个
ROS 2 节点 + Kotlin 安卓 App + frp 模板 + 实机演示视频；树莓派 5，640×480@20 fps，
YOLO11n PyTorch CPU）。结论按 2026-12-23 仓库内容整理。

### 1. 值得吸收的优点（已采纳/对齐）

| 优点 | 我们的做法 |
|---|---|
| 预览与推理解耦，画面不被推理拖慢 | 进一步做到回调线程直接出帧，连额外 preview 线程的编码都省了 |
| IMU 走独立 `/ws/imu` 高频通道，不绑图像帧 | 同样独立通道 + 独立 `ImuReader` 线程，约 95~100 Hz |
| 帧协议 `[4B 头长][JSON 头][JPEG]`，前端矢量画框 | 保留并扩展头字段：`det_age_ms`、`infer_ms` 等 |
| 推理失败降级纯预览，不拖垮链路 | 保留；权重/依赖异常只告警 |
| JPEG SOI/EOI 坏帧检测、拔插重连、token 鉴权、frp 公网 | 采集端已实现，且补了卡死检测、Cookie 鉴权、5 秒首帧自检 |
| README 讲清底层原理（USB/V4L2/DDS/帧协议/卡尔曼/局限） | 本 README 增补"三线程解耦 / 帧协议 / IMU 三轴 / 界面规范 / 对比"章节 |
| 原生安卓 App、演示视频 | 暂未做；网页已通过 `body.embed` 兼容 WebView |

### 2. 它的可改进点（我们做的不一样）

- **预览线程重编码 JPEG**：对方的 `detect_node` 在回调里把 JPEG 解码成 numpy 图像，
  预览线程每帧再 `cv2.imencode` 成 JPEG 推流——每帧多一次解码 + 一次编码（Pi 5 上约
  10~20 ms，且 JPEG 有二次压缩损失）。我们全程 **MJPG 直通不重编码**，回调里只切
  引用和拼帧头。
- **采集分辨率/帧率更低**：对方 640×480@20 fps、每帧 40~52 KB；我们 1280×720@30，
  每帧 55~60 KB，细节更好；用 `stream_fps` 令牌桶在 20 fps 推流控制带宽。
- **推理更慢**：对方 YOLO11n PyTorch CPU 180~330 ms（约 3~6 fps）；我们导出
  YOLOv8n ONNX、ONNX Runtime `imgsz=416` 实测 95~110 ms（约 9.5 fps），CPU 占用更低。
- **检测框缓存缺少新鲜度信息**：对方直接挂全局缓存；我们帧头带 `det_age_ms` 与
  `/health.infer_fps`，能判断框滞后多久，前端也能知道检测器是否启用。
- **网页 IMU 渲染较基础**：我们先做过 GY-521 PCB 建模，后按反馈精简为"几何立方体 +
  高亮三轴箭头"（更直观、更轻）；并把页面改成黑白灰大字 + 悬浮提示 + Material Web 组件。
- **公网带宽**：对方跑 640×480@20 fps 带宽压力小；我们保持局域网 1280×720@20 fps 清晰度，
  公网连接自动降为 8 fps / 640px / 0.5 Mbps 并保留 1 Mbps 隧道余量。
- **文档与可测性**：补充 25 项 pytest + 32 项前端冒烟 + 实测前后对比表；命令与部署脚本
  全部保留，方便复现。

### 3. 仍需保留的差异/局限

- 安卓原生 App 与演示视频未做（对方有）；`vision_msgs` 未安装时检测结果不发 ROS 话题
  （网页画框不受影响），需要的话 `sudo apt install ros-$ROS_DISTRO-vision-msgs`。
- 对方 README 自述的实测数据（20 fps / 7~50 ms）基于其 640×480@20 链路；我们的 20 fps
  是 1280×720 解码前直通、检测框异步，两者口径不同，不宜只比单一数字。
- 双方都受限于 CPU 推理上限（Pi 5 无 NPU）；要更高检测帧率需要量化/小模型或 AI 加速卡。

## 八、快速开始（WSL2）

前提：Windows 11 + WSL2 + **Ubuntu-22.04** 发行版 + 插着 USB 摄像头。

### 第 0 步：装 usbipd-win（只一次）

WSL2 是虚拟机，看不到 Windows 的 USB 设备，需要把设备"借"过去。

```powershell
cd D:\Workplace\robot\usb-cam-link
powershell -ExecutionPolicy Bypass -File .\scripts\pc\install_usbipd.ps1
```

> **winget 用不了怎么办**：如果 `winget install` 报
> `InternetOpenUrl() failed 0x80072f7d`，那是本机 schannel 访问 GitHub
> release 资源域名的问题，与权限无关。上面的脚本会直接用 MSI 安装
> （内置 `usbipd-win_5.3.0_x64.msi`，没有就从 gh-proxy 镜像下），
> 只弹一次 UAC。装完**重开一个终端**让 PATH 刷新。

装好后：

```powershell
.\scripts\pc\attach_camera.ps1 -List          # 先看设备列表，确认 VID:PID
.\scripts\pc\attach_camera.ps1                # 默认直通 32e6:9221
```

`bind` 那一步需要管理员权限（脚本会打印现成命令，复制到管理员窗口跑一次即可），
`attach` 每次插拔或重启 WSL 后都要重做。

> 本机 `usbipd` 会提示 `Unknown USB filter 'hrdevmon'`：这是第三方安全软件的
> USB 设备管控驱动，普通 `bind` 会被挡住，**必须加 `--force`**。
> 如果 `--force` 之后 `attach` 成功但 WSL 里仍没有 `/dev/video*`，
> 临时退出该安全软件（或关掉它的 USB 管控）再试一次。

### 第 1 步：装环境（只一次）

```bash
# 在 Ubuntu 22.04 里（本项目现在就跑在 Linux 上，WSL2 与原生 Ubuntu 都行）
cd ~/Workplaces/ros2/ros2-vision-stack/usb-cam-link

# 装 ROS 2 Humble + 依赖。auto 会实测各镜像"真实 .deb 能否下载"再选源，
# 系统源和 ROS 源一起换好（清华索引 200 但 .deb 403，会被自动跳过）
bash scripts/wsl/00_install_ros_humble.sh

# 装不动时先诊断，别瞎换源：
bash scripts/wsl/07_pick_apt_mirror.sh --dry-run   # 只探测，不动系统文件
bash scripts/wsl/07_pick_apt_mirror.sh             # 挑一个能用的源写进去并复验
```

> 想强制指定源：`--mirror ustc|aliyun|huawei|tencent|nju|official|tuna`。
> 签名密钥也有三路回退（GitHub raw → gh-proxy → keyserver）。

> `05_switch_apt_mirror.sh`（换清华）和 `06_fix_apt_proxy.sh`（给镜像开 DIRECT）
> 是排查过程中留下的工具，现在**不再需要先跑**——`00` 和 `07` 已经合了这两件事。
> 清华源在本机 IP 段被 WAF 风控，`.deb` 一律 403，别再用它。

装完让 video 组生效并导入环境：

```bash
newgrp video                                    # 当前终端立刻生效，不用重启 WSL
echo 'source /opt/ros/humble/setup.bash' >> ~/.bashrc
source ~/.bashrc
```

### 第 2 步：确认摄像头真的可用

```bash
bash scripts/wsl/04_build_probe_only.sh
~/cam_probe
```

要看到三样东西：

1. 能力行里有 `视频采集`（只有 `流式IO` 的是 metadata 节点，打不出一帧）
2. 格式表里有 `MJPG` 或 `YUYV`，并记下你要的分辨率对应的**帧率**
3. 控件表里有 `Exposure Time, Absolute`、`Gain`、`Power Line Frequency`
   （这三项是 `cam.yaml` 要写的，缺了就是模组不支持，得改配置而不是硬写）

控件表里的名字是**内核显示名**（带逗号和空格），不是 `exposure_absolute` 这种符号名。
`cam_probe --set` 两种都认。

顺手可以直接验一下控件能不能写、写完实际生效多少（会回读）：

```bash
~/cam_probe /dev/video0 --set power_line_frequency=1   # 50Hz 去频闪
~/cam_probe /dev/video0 --set exposure_absolute=250    # 25ms，30fps 够用
```

哪一项不对，先解决它再往下走（排障表见第六节）。

### 第 3 步：编译

```bash
bash scripts/wsl/01_sync_build.sh
```

源码就是仓库本身，编译**就地**做（产物落在 `ros2_ws/{build,install,log}`，已被 `.gitignore` 忽略）。
脚本仍然支持"从别处同步再编译"的老用法，但只有 `PROJECT_SRC` 与 `WORK` 不同时才会 rsync。

> 早年这套流程是"源码在 Windows 的 D 盘、编译在 WSL 家目录"，因为跨文件系统的
> 9p 挂载对 inode 和权限支持不全、慢且容易出怪问题。现在项目自己就在 Linux 上，那层同步没必要了。

### 第 4 步：跑起来

一条命令起整条链路（采集 + 网页，可选检测）：

```bash
source ~/Workplaces/ros2/ros2-vision-stack/usb-cam-link/ros2_ws/install/setup.bash
ros2 launch cam_viewer bringup.launch.py               # 纯预览
ros2 launch cam_viewer bringup.launch.py yolo:=true    # 带检测
ros2 launch cam_viewer bringup.launch.py width:=640 height:=480 fps:=15   # 省流量
```

浏览器打开 <http://localhost:8000>。

想分别控制两个节点（各看各的日志）仍然可以开两个终端：

```bash
bash ~/Workplaces/ros2/ros2-vision-stack/usb-cam-link/scripts/wsl/02_run_cam.sh
bash ~/Workplaces/ros2/ros2-vision-stack/usb-cam-link/scripts/wsl/03_run_viewer.sh

画面下方有一条工具条，鼠标直接用：

| 按钮 | 作用 |
|---|---|
| 全屏 | 全屏的是整个舞台而不是只有画面，所以全屏中工具条仍可点；Esc 退出 |
| 检测框 | 显示/隐藏 YOLO 框，开着是绿色。关掉后右上角目标统计照常更新 |
| 详情 | 原始帧 header + `/health`，排查时不用开终端 |
| 调参 | 曝光 / 增益 / 亮度等 V4L2 控件，**滑条拖动即时生效**，值从驱动回读。以前改这些要编辑 yaml 再重启，树莓派上等于断流几秒。面板底部还有「服务端截图」 |
| 截图 | 存 `cam_YYYYMMDD_HHMMSS.png`，**含检测框**，所见即所得 |
| 录制 | 开始/停止，存 `cam_YYYYMMDD_HHMMSS.webm`，录制中按钮上走秒 |

> 快捷键 `F` / `B` / `I` / `T` 仍然保留，但它依赖页面有焦点——切过窗口、点过地址栏之后
> 就收不到 `keydown` 了。这就是这几个动作都做成按钮的原因。
>
> 调参面板的控件表是**驱动给的**（`v4l2-ctl --list-ctrls`），换一颗摄像头滑条自己就跟着变，
> 不用在前端维护"哪个模组支持什么"。同一套接口也从命令行能调：
>
> ```bash
> curl -s localhost:8000/api/controls | python3 -m json.tool | head -30
> curl -s -X PUT localhost:8000/api/controls \
>      -H 'Content-Type: application/json' \
>      -d '{"name":"brightness","value":0}'
> curl -s 'localhost:8000/snapshot.jpg?box=1' -o snap.jpg   # 服务端出图，带框
> ```

### 第 5 步：先分段验，再判断是谁的问题

页面没画面时，"哪儿断了"有四种情况，外观完全一样。别靠猜，分两段验：

```bash
# 终端 C：协议校验（不看浏览器、不依赖摄像头）
python3 scripts/tests/ws_check.py
```

它按顺序验四层：HTTP 服务 → WebSocket 握手 → `[4B头长][JSON][JPEG]` 格式 →
JPEG 完整性（`FFD8`/`FFD9`）与帧率。哪一层红，就是哪一层的问题。

想彻底排除摄像头，把采集端换成合成源（不需要先编译工作空间）：

```bash
# 停掉 02_run_cam.sh，然后
bash ~/usb-cam-link/scripts/wsl/10_run_fake_cam.sh
```

画面是棋盘格 + 帧号 + 移动竖条 + 底部色带，用途很直接：
帧号跳号=丢帧，竖条一跳一大截=卡顿，色带左蓝右红=通道装反了。
这一段全绿而真摄像头不行，问题就只在 V4L2 采集层，与网页/推流无关。

> 合成源**不要和采集节点同时跑**：同一个话题两个发布者，画面会来回跳。

### 第 6 步：开 YOLO 检测（可选）

检测是**可选模块**，不装也完全能跑，只是不画框。开它三步：

**① 装依赖 + 下权重**（一条命令，约 1GB，装到 `~/.local`，不用 sudo）

```bash
bash ~/usb-cam-link/scripts/pi/install_yolo.sh --mirror aliyun
```

脚本在 x86 上同样能跑（会提示架构，不影响）。它做三件事：先把 `numpy` 钉在 `<2`
再装 `ultralytics`、校验 import、下 `~/yolov8n.pt`（6MB）。

> 两个已经踩过的坑，脚本里都处理了：
> **桌面版 Ubuntu 默认没有 `python3-pip`**（`No module named pip`），脚本会用 get-pip
> 装到 `~/.local`；**清华源在部分 IP 段会 403**（索引 200、`.whl` 被 WAF 拦，
> 和 apt 换源那次是同一件事），所以用 `--mirror aliyun`，装失败也会自动换源重试。
> x86 上还会先装 CPU 版 torch，省掉 2.5GB 的 CUDA 依赖。
>
> 顺带一个副作用：ultralytics 会把 `opencv-python 4.11` 装进 `~/.local`，
> 盖住系统那个 4.5.4（`python3 -c "import cv2; print(cv2.__file__)"` 能看到）。
> 实测网页节点照常跑；万一哪天真报 `libGL` 之类的错，`pip3 uninstall opencv-python`
> 就退回系统版，不影响检测。

> 为什么钉 `numpy<2`：pip 默认拉 numpy 2.x 装进 `~/.local`，而用户目录优先级高于
> `/usr/lib/python3/dist-packages`，系统的 `python3-opencv` 是照 numpy 1.x 的 ABI 编的，
> 一 import 就报 `numpy.core.multiarray failed to import`，节点直接起不来。

**② 告诉节点权重在哪**：改 `ros2_ws/src/cam_viewer/config/viewer.yaml`

```yaml
    model: "/home/zuige/yolov8n.pt"   # 空字符串 = 纯预览，不画框
```

改完要重新 build 一次（`colcon build --packages-select cam_viewer`，或用
`01_sync_build.sh`），因为节点读的是 `install/` 下那份。只想临时试：
不改文件，启动时加 `--yolo`（等价于 `-p model:=$HOME/yolov8n.pt`）。

**③ 重启网页节点**，浏览器刷新就能看到框

```bash
bash ~/usb-cam-link/scripts/wsl/03_run_viewer.sh --yolo
curl -s localhost:8000/health    # "detector":true 就是权重加载成功
```

> **漏掉权重时表现是"画面正常、点检测框没框"**——节点不会报错，只是没加载模型。
> 所以判断有没有开检测，别看画面，看 `curl localhost:8000/health` 里的
> `"detector"`。网页底部也有「检测器 已启用/未启用」，未启用是黄色；
> 这时点「检测框」按钮会直接在画面上提示原因，而不是默默什么都不发生。

确认生效不用盯画面，看两处：HUD 的 `det` 变成开、`推理` 后面出现毫秒数；
或者 `/health` 里的 `"detector": true`。没生效就看同一条里的 `"detector_error"`，
它写的是具体原因（没装 ultralytics / 权重路径不对 / 权重文件损坏）。

> 摄像头不在手上也能验：`python3 scripts/tests/pub_image.py docs/images/lan-view.jpg 5`
> 把一张照片当摄像头发到同一个话题，正常应检出 `laptop`（置信度 0.95 左右）。
> 它和真摄像头不能同时发，先停采集节点。

**能调的四个参数**（都在 `viewer.yaml`）：

| 参数 | 默认 | 说明 |
|---|---|---|
| `imgsz` | 640 | 推理输入边长。想快就 480 / 416，精度掉一点 |
| `conf` | 0.4 | 低于它的框不画。误检多提到 0.5，漏检多降到 0.3 |
| `classes_csv` | 空 | 只检某几类：`"0"` 只检人，`"0,2,3"` 人/车/摩托。留空 = COCO 80 类全检 |
| `threads` | 4 | torch 线程数，按物理核给 |

**检测结果同时进 ROS 图**（可选，别的节点要订阅它才装）：

```bash
sudo apt install -y ros-$ROS_DISTRO-vision-msgs
ros2 topic echo /detections --once
```

一帧一条 `vision_msgs/Detection2DArray`。两个细节：

- `header.stamp` 用**原帧时间戳**，不是推理完成时刻——下游做多传感器融合时时间对不上等于没用
- `bbox` 坐标是**原图像素**，不是归一化值，和网页 canvas 用同一套坐标

没装这个包时节点照常跑，只在启动日志里说一句，网页画框完全不受影响。

**事件告警**（可选，看护场景用）：`viewer.yaml` 里把 `webhook` 填成任意收 POST 的地址
（ntfy、企业微信机器人、自己写的转发都行），人形出现/离开各发一条 JSON：

```bash
curl -s localhost:8000/health | grep -o '"detector":[a-z]*'
# viewer.yaml: webhook: "http://127.0.0.1:9000/hook"  → 收到
# {"event":"person_in","t":1796567083.18,"n":1,"conf":0.91}
```

只在**状态跳变**时发，不是每帧一条——看护要的是"有人进来了"，不是推送刷屏。

**开检测后画面帧率不再下降**：新版把预览与推理解耦，预览按 `stream_fps`（默认 20）独立出帧，
推理线程只追最新帧、结果异步写入帧头缓存；所以画面保持 20 fps，检测框更新率约等于推理帧率
（Pi 5 约 9.5 fps），框比画面最多滞后一个推理周期（帧头 `det_age_ms` 可查）。
`/health` 的 `dropped` 现在是"被 `stream_fps` 节流跳过的帧 + 被新帧覆盖的采集帧"，
不再表示画面被推理阻塞。

实测（ultralytics 8.4 / torch 2.14）：

| 平台 | `imgsz=640` | `imgsz=416` |
|---|---|---|
| **GTX 1060 6G（cu126 版 torch）** | **29~32 ms → 可跑满 20 fps 采集** | 约 20 ms |
| A10-7850K（2014 老四核，纯 CPU） | 565 ms → 1.8 fps | 270 ms → 3.6 fps |
| Pi 5（CPU，ONNX Runtime） | 5~8 fps（PyTorch 历史值） | **9.5~10 fps**（实测 ~95~110 ms/帧；预览仍 20 fps 不受影响） |
| Pi 4（CPU） | 2~3 fps | 5 fps 左右 |

判断到底走没走 GPU，别看画面，看 HUD 的 `推理` 毫秒数：**几十毫秒级 = GPU，
几百毫秒 = 还在 CPU**。

验证方式是拿一张笔记本照片喂进话题：`laptop 0.955`、`tv 0.493`，框位置对。
也就是说链路是通的，**慢是因为 CPU 推理，不是推流**。

> 台式机/笔记本上有独显的话，别用 CPU 版 torch。两个坑必须先知道：
>
> **① 只写 `--upgrade torch` 不会生效。** pip 只比版本号，装着的 `2.14.1+cpu`
> 和索引里的 `2.14.1+cu126` 在它眼里"已经满足"，直接跳过，一个字节都不下载。
> 必须把带 `+cuXXX` 的完整版本号写死。
>
> **② 索引要按驱动选。** 驱动 550（`nvidia-smi` 右上角 `CUDA Version: 12.4`）用
> **cu126**：cu124 索引里没有 cp310 的 x86_64 轮子（只有 2.6 及更早的旧命名），
> cu128 要更新的驱动。CUDA 12.x 有次版本兼容，550 跑 12.6 的轮子没问题。
>
> ```bash
> /usr/bin/python3 -m pip install --user --upgrade \
>     --index-url https://download.pytorch.org/whl/cu126 \
>     "torch==2.14.1+cu126" "torchvision==0.29.1+cu126"
>
> /usr/bin/python3 -c "import torch; print(torch.__version__, torch.cuda.is_available())"
> # 期望：2.14.1+cu126 True
> ```
>
> 实测约 4.1GB（torch 869MB + cudnn/cublas/nccl/triton 等运行库），
> 2~3MB/s 下约 45 分钟。装的时候别中断，torch 和 nvidia 包版本是绑死的。
> `viewer.yaml` 不用改，ultralytics 自动选 GPU。
>
> 三个常见报错：
>
> | 现象 | 原因 |
> |---|---|
> | `Retrying … 127.0.0.1:10808 Connection refused` | shell 里设了 `http_proxy` 但代理客户端没开。`unset http_proxy https_proxy` 或把代理打开 |
> | `Requirement already satisfied: torch … +cpu` | 没写死版本，见上面 ① |
> | `CUDA driver version is insufficient` | 索引选高了，降一档（cu128 → cu126） |


## 九、树莓派部署

两种形态，同一套源码：

| 形态 | Pi 上跑什么 | 谁来看 | 适用 |
|---|---|---|---|
| **B 一体式**（推荐） | 采集 + 网页 | 局域网任意设备浏览器开 `http://<Pi>:8000` | 演示、交付、日常使用 |
| A 分离式 | 只采集 | 上位机跑 `cam_viewer`，开 `localhost:8000` | 需要 PC 显卡跑重推理时 |

模式 B 的客户端**零安装**：不用装 ROS、不用装 Python，Win10 打开浏览器就行。
`viewer.yaml` 里 `bind` 默认就是 `0.0.0.0`，前端用 `location.host` 拼 WebSocket 地址，
所以异机访问不需要改任何代码。

```bash
# 在 Pi 上（完整流程见 docs/树莓派部署.md）
git clone https://github.com/zuige66/ros2-vision-stack.git ~/ros2-vision-stack
ln -sfn ~/ros2-vision-stack/usb-cam-link ~/usb-cam-link

bash ~/usb-cam-link/scripts/wsl/00_install_ros_humble.sh   # 22.04；24.04 用 Jazzy，见文档
bash ~/usb-cam-link/scripts/pi/install_deps.sh
bash ~/usb-cam-link/scripts/pi/build.sh

# 分段验证：设备 → 采集 → 网页 → 本机 /health，全绿再往下
bash ~/usb-cam-link/scripts/pi/start_cam.sh
bash ~/usb-cam-link/scripts/pi/start_viewer.sh

# 满意后装自启（采集 + 网页两个服务，带 linger，上电即出流）
bash ~/usb-cam-link/scripts/pi/install_service.sh
```

日常：

```bash
bash scripts/pi/cam_ctl.sh status        # 两个服务 + 设备 + 8000 端口 + 话题频率
bash scripts/pi/cam_ctl.sh log cam-viewer  # 网页节点实时日志
bash scripts/pi/cam_ctl.sh url           # 局域网该用哪个地址（含防火墙自检）
```

脚本里的 ROS 路径按 `/opt/ros/*` 探测，**没有写死 humble**：Pi 4 + 22.04(Humble) 与
Pi 5 + 24.04(Jazzy) 都能直接用。

关于推理：Pi 5 上 YOLOv8n ONNX（imgsz=416）实测 9.5~10 fps（约 95~110 ms/帧），
**但页面预览仍按 `stream_fps`（默认 20）出流**，检测框异步滞后一个推理周期；想跟满
30 fps 采集把 `viewer.yaml` 的 `stream_fps` 改 `30.0`。想要 30 fps 都带新鲜框，只能
上 AI 加速卡，或者把推理放回 PC（模式 A）。当前 Pi 上以用户级 systemd 服务运行
`usb-cam`、`cam-viewer`、`frpc`，详见 `docs/树莓派部署.md`。

## 十、参数

改 `ros2_ws/src/usb_cam_link/config/cam.yaml` 后重启节点即可，不用重新编译。

| 参数 | 默认 | 说明 |
|---|---|---|
| `device` | `/dev/video0` | 采集节点，用 `cam_probe` 确认不是 metadata 节点 |
| `fourcc` | `MJPG` | 驱动直接给 JPEG，零重编码、CPU 几乎不占。本机实测 MJPG 全尺寸 30fps |
| `width`/`height`/`fps` | 1280 / 720 / 30 | 本机 MJPG 实测支持 1080p30；YUYV 只有 640x480@30 |
| `quality` | 80 | **只对 YUYV 转码有意义**，MJPG 直通时改它无效 |
| `buffers` | 4 | **必须 > 1**，设 1 帧率砍半 |
| `exposure` | 250 | 单位 100µs，250 = 25ms；30fps 的上限是 333 |
| `gain`/`brightness` | 8 / 0 | 固定值，避免自动算法来回跳。偏暗先加 gain（0~63） |
| `power_line_freq` | 1 | 去频闪：0=关 1=50Hz 2=60Hz。国内给 1 |
| `lock_controls` | true | 关掉就交回自动曝光，暗光下会掉帧、亮度漂移 |
| `reconnect` | true | **拔掉不退出**，停在那里等设备回来自动续上 |
| `reconnect_interval` | 1.0 | 重连重试间隔（秒） |
| `reconnect_after_errors` | 20 | 连续多少次取帧失败判定掉线；**帧超时不计**，那是正常空转 |
| `reconnect_scan` | true | 重连时扫 `/dev/video0..9`，插到另一个 USB 口也能认出来 |
| `stall_timeout` | 10.0 | **卡死判定**：多少秒没有任何帧就重开设备，0 = 关掉。和"拔掉"不是一回事——拔了会报错，挂死不报错 |

> **热插拔**：`reconnect: true`（默认）时拔掉摄像头，进程**不退出**，只打一行
> `设备掉线，已释放 /dev/video0，等待重新插入`，然后每秒试一次。插回去（或换一颗
> 插上）1 秒内自动恢复推流，页面从「画面已停止」直接回到实时画面，**不用重启节点、
> 不用 restart 服务、不用重跑脚本**。
>
> 为什么不用 systemd 的 `Restart=always` 顶这件事：服务配了
> `StartLimitBurst=5 / 60s`，摄像头不在的那一分钟里重启 5 次就被 systemd 拉黑
> （`start request repeated too quickly`），之后插上也不动了，只能手动
> `systemctl --user reset-failed`。进程内重连没有这个坑。

> 上面这些默认值都来自 `cam_probe` 对 FHD C3 Camera 的实测，换一颗摄像头务必先跑一遍
> `~/cam_probe` 再改——不同模组的帧率表和控件范围差别很大。

`cam_viewer` 侧：

| 参数 | 默认 | 说明 |
|---|---|---|
| `model` | 空 | 空 = 纯预览；填路径才启用检测 |
| `imgsz`/`conf`/`iou` | 640 / 0.4 / 0.7 | 推理输入与阈值 |
| `classes_csv` | `""` | 只检指定类别，如 `"0"` 只看人；留空 = 80 类全检 |
| `threads` | 4 | torch 线程数，按物理核给 |
| `port`/`bind` | 8000 / `0.0.0.0` | 改成 `127.0.0.1` 就只允许本机访问 |
| `stream_fps` | 20.0 | 所有连接预览推流帧率**全局上限**（0 = 每个采集帧都推；容量 2 令牌桶保持约 20 fps）。公网连接另有低带宽上限 8 fps，见下方 WebSocket 查询参数 |
| `token` | 空 | 空 = 不校验；穿透/映射到公网前必须填 |
| `device` | `/dev/video0` | `/api/controls` 读写 V4L2 控件用，和采集节点同一个 |
| `dets_topic` | `/detections` | 检测结果发 `vision_msgs/Detection2DArray` 的话题名；没装 vision_msgs 就不发 |
| `frame_id` | `camera_optical_frame` | 检测消息的坐标系，和图像一致 |
| `webhook` | 空 | 人形出现/离开时 POST 一条 JSON；留空不发 |
| `imu_enabled` | true | 启用 MPU6050（I2C1）姿态采集；false = 完全不碰 I2C，行为和以前一致 |
| `imu_bus` / `imu_addr` | 1 / 104 | I2C 总线号与地址（104 = `0x68`；AD0 接 3V3 时为 105 = `0x69`） |
| `imu_hz` | 100.0 | 采样/推送频率（**必须写成浮点**，YAML 里写 100 会被识别成整型导致参数类型报错） |
| `imu_mock` | false | 无硬件演示：带零漂的仿真姿态，网页仍可看到三轴几何旋转 |
| `ir_enabled` | true | 启用 MLX90614 红外测温（I2C1，与 MPU6050 共总线）；false = 不碰该器件 |
| `ir_bus` / `ir_addr` | 1 / 90 | I2C 总线号与地址（90 = `0x5A`，模块出厂固定地址） |
| `ir_hz` | 4.0 | 红外读取频率（必须浮点）；物体/环境温度随 `/ws/imu` 推送 |
| `ir_mock` | false | 红外无硬件仿真（与 `imu_mock` 都开为全仿真） |

`/ws` 查询参数（不改 yaml，按连接生效）：

| 参数 | 说明 |
|---|---|
| `lan=1` | 私网页（localhost / 192.168.* / 10.* / 172.16-31.* / *.local）自动带上，20 fps 原始 720p |
| `mode=low` | 公网页自动带上：8 fps、`maxw=640`、`q=58`；旧页面漏参数时来自回环（frp）的连接也按 low 处理 |
| `fps` / `maxw` / `q` | 单独覆盖帧率上限 / 最大宽度（0 = 不缩放）/ JPEG 质量（25~90）；如 `?mode=low&fps=6&maxw=480&q=50` |

> **网页顶部「摄像头 / 传感器」切换**：传感器页通过 `ws://<host>:8000/ws/imu` 接收约 100Hz 的
> JSON 姿态（`roll/pitch/yaw`、`gx/gy/gz`、`ax/ay/az`、`temp`、`still`、`valid`、`calibrating`、`error`）
> 以及 MLX90614 红外温度（`ir_valid`、`ir_obj` 物体温度、`ir_amb` 环境温度、`ir_error`，默认 4Hz 更新并入同一帧 JSON）；
> 左侧几何立方体 + X/Y/Z 三轴箭头 + 右侧上下两张卡（上「姿态」MPU-6050：Roll/Pitch/Yaw、角速度/加速度、
> 采样与芯片温度；下「红外温度」MLX90614：物体温度大字 + 环境温度）；和图像 WebSocket 同一套 `token`/Cookie 鉴权，
> `/health` 里的 `imu` 字段免令牌可探活。MPU6050 没接、I2C 没开或没装 `smbus2` 时只在网页
> 提示"传感器不可用"，视频链路不受影响；红外单独失败只显示"不可用"并自动重试，姿态读数照常。
> `roll/pitch` 是相对启动校准姿态的增量，`yaw` 无磁力计仅陀螺积分近似。

## 十一、排障

| 现象 | 原因 | 处理 |
|---|---|---|
| apt 装包每个 `.deb` 都 `403 Forbidden`，但 `apt update` 全部正常 | **镜像站 WAF 拦了你这个 IP 段**（清华实测：索引 200、`.deb` 403，拦截页写着"您所在的网段近期向本站发送过异常请求"）。索引是小文件能过，`pool/` 下的大文件被拦 | 换源，别修网络：`bash scripts/wsl/07_pick_apt_mirror.sh`。本机实测 **ustc / aliyun / huawei / tencent / nju / archive 全部可用**，只有清华不可用 |
| `403 Forbidden [IP: 127.0.0.1 10808]`（IP 是本地回环） | WSL mirrored 网络把 Windows 系统代理（Clash/V2Ray）映射进来，`.deb` 请求先被本地代理接走 | 这一层已由 `07` 自动处理（写 `/etc/apt/apt.conf.d/99-mirror-direct` 逐主机 DIRECT）。注意区分：**IP 是 127.0.0.1 才是代理问题，是真实 IP 就是镜像站拦你** |
| 装了 `ros-humble-*` 报 `Unable to locate package` | ROS 源写进去了但索引没更新，或 ROS 源站点挂了 | `sudo apt-get update` 看 `packages.ros.org`/镜像那一行；`00` 脚本会单独探 ROS 源 |
| `setup.bash: line 8: AMENT_TRACE_SETUP_FILES: unbound variable` | ROS 的 `setup.bash` 里有未加保护的变量引用，在任何开了 `set -u` 的脚本里 source 它都会炸。不是你写错了 | 本项目所有脚本已在 `source` 前后加 `set +u` / `set -u`。自己写脚本时也要这么包一层 |
| `newgrp video` 提示 `Password:` 然后 `Invalid password` | 你还没被加进 video 组（`usermod` 那步没执行到） | 先 `sudo usermod -aG video $USER`，再 `newgrp video`（此时不会再要密码） |
| WSL 里没有 `/dev/video*` | USB 没直通 | `.\scripts\pc\attach_camera.ps1`，再看 `lsusb` |
| `permission denied` | 不在 video 组 | `sudo usermod -aG video $USER` 后 `wsl --shutdown` 重进 |
| 能打开但一帧不出 | 选到了 metadata 节点 | `cam_probe` 找带"视频采集"的那个，改 `device:` |
| `Device or resource busy` | 被别的进程占着 | `systemctl --user stop usb-cam`，关掉 Cheese/浏览器占用 |
| 帧率只有 10fps | 自动曝光拉长积分时间 | `lock_controls: true`，`exposure` 调小 |
| 帧率只有 10fps（另一种） | 用了 MJPG 但模组上限就是 10 | 换 `fourcc: YUYV`，看 `cam_probe` 的帧率表 |
| 画面延迟越跑越大 | 订阅端用了 RELIABLE 深队列 | 两端都必须是 `BEST_EFFORT + KEEP_LAST(1)` |
| 浏览器一片空白，`/health` 里 `frames_in` 不涨 | 采集节点没出流 | 看终端 A 的日志，确认话题名一致 |
| 页面显示「已连接，等待第一帧」 | WebSocket 通了但一帧没收到：**最常见是采集那个终端根本没启动**（只开了网页节点） | 先确认终端 A 在跑；再 `bash scripts/wsl/08_diag_pipeline.sh --ros` 看 `node list` / `topic hz` / `frames_in` |
| 两个终端都在跑，仍然一帧没有 | 两边 DDS 口径不一致（一个只听 lo、一个走所有网卡） | 各敲一次 `printenv ROS_LOCALHOST_ONLY ROS_DOMAIN_ID`，两个脚本启动时也会打印这一行；不一致就用 `DDS_LOCAL=1` 同时重启两边 |
| 页面遮罩显示「画面已停止 · 已有 N 秒没收到新帧」 | 曾经有画面，现在断了（采集节点退出/设备掉了/链路卡死） | 看采集端终端：出现「等待摄像头插入」就是设备掉了，插回去 1 秒内自动恢复；没有这句说明节点真的退了 |
| 拔掉摄像头，采集终端立刻退出 | 老版本的退出条件（`errors > 100`）在 UVC 掉线时毫秒内就满足，等于「一拔就退」 | 现在默认 `reconnect: true`，不再退出；确实想让它退就设 `reconnect: false` |
| 插回去没反应，日志里也没有「已重新连上」 | 设备被别的东西占着，或换了编号但 `reconnect_scan` 关了 | `sudo fuser -v /dev/video*` 看占用；把 `reconnect_scan` 打开，或手动把 `device` 改成 `cam_probe` 报出来的那个节点 |
| 不确定断在哪一层 | 浏览器只会说"等待第一帧"，HTTP / 握手 / 帧格式 / JPEG 四种问题长得一样 | `python3 scripts/tests/ws_check.py`，四层逐段打印，缺 EOI 就是采集端在发坏帧 |
| 想确认「ROS 2 → 网页」本身没问题 | 摄像头可能才是问题源，但没法定 | 换成合成源：`bash scripts/wsl/10_run_fake_cam.sh`，画面是棋盘格+帧号，全绿说明链路没问题 |
| 画面撕裂成彩条、下半部糊成色块 | **坏帧**：等时传输丢字节。WSL 走 usbip 时内核常**不置** `V4L2_BUF_FLAG_ERROR`，坏数据照样被当成好帧交上来（实测 5 帧坏 3 帧，`FF D9` 的 `FF` 都丢了） | 节点已加 SOI/EOI 结构校验，坏帧直接丢弃并计入 `坏帧 N`；`v4l2-ctl --stream-to` 直抓可确认责任方；根治只能上真实 USB 口 |
| 日志报 `@30.0fps` 但统计只有 10fps 左右 | `@30.0fps` 是 `VIDIOC_G_PARM` 的**回读**，只代表驱动答应了；真实吞吐要数帧 | `bash scripts/wsl/08_diag_pipeline.sh`（先停采集节点），逐个格式掐秒表 |
| 画面整体糊、全画面找不到一处锐利边缘（不是色块、不是撕裂） | **光学问题**，与链路无关。用 `11_focus_check.py` 或网页上的「清晰度」打分确认（个位数=完全没焦）。常见三种：镜头保护膜没撕、定焦模组对焦距离太近（拉到 1 米外再看）、模组本身失焦 | `python3 scripts/wsl/11_focus_check.py` 边调边看分数；单帧只有 30~40 KB 也是同一件事的旁证 |
| 有画面但不画框 | 没装 ultralytics / 权重路径不对 | 看 `cam_viewer` 启动日志的 warn |
| `_ARRAY_API not found`、`numpy` 报错 | numpy 被顶到 2.x | `pip3 install "numpy<2" --force-reinstall` |
| `import cv2` 失败 | 混装了 apt 与 pip 两套 OpenCV | 只留 apt 的 `python3-opencv`，卸掉 pip 的 `opencv-python` |
| `bind` 报权限错误 | 需要管理员 | 管理员 PowerShell 里跑一次 `usbipd bind --force --busid x-y` |
| 出现 `Unknown USB filter 'hrdevmon' may be incompatible` | 第三方安全软件的 USB 设备管控驱动在拦 | `bind` 加 `--force`；attach 后 WSL 里仍看不到设备就临时退出该安全软件 |
| `Unrecognized command or argument 'Ubuntu-22.04'` | usbipd **5.x** 的 `--wsl` 直接接发行版名；`--wsl --distribution X` 是 4.x 的写法 | 脚本已按版本自动换写法；手动命令：`usbipd attach --wsl Ubuntu-22.04 --busid 2-9` |
| 跑 `.ps1` 中途报 `NativeCommandError` 直接退出 | PowerShell 5.1 在 `$ErrorActionPreference='Stop'` 下把外部命令的 stderr 当致命错误 | 仓库里的脚本已改成临时降级 EAP 再调外部命令；自己写脚本时别在 EAP=Stop 下用 `2>&1` 接 stderr |
| 跑 `.ps1` 报"表达式或语句中包含意外的标记"、"字符串缺少终止符" | 文件存成了 UTF-8 无 BOM，PowerShell 5.1 按 GBK 解析中文，字节把引号吃掉了 | 用编辑器另存为 **UTF-8 with BOM**；本仓库的 `.ps1` 都带 BOM，改完别丢 |
| 重启后又要 attach | USB/IP 是会话级 | 正常现象，重跑 `attach_camera.ps1`（可做成开机任务） |

## 十二、已知限制

- **UVC 免驱摄像头**才能用这条路。非 UVC 设备要写内核模块，不在本项目范围。
- **同一时刻只能一个进程占用**摄像头，自启服务和手动脚本会打架。
- **单路视频流**。多摄像头要复制节点实例、改话题名与端口，目前没做多实例隔离。
- **端到端延迟需要两端对时**才有意义（`header.stamp` 是采集端时钟）。
  WSL 与树莓派之间可装 `chrony`；同机自测时该值即真实链路延迟。
- **不做 H.264**。用 JPEG 换的是零插件、零解码延迟，代价是带宽
  （720p MJPG 实测约 33~60 KB/帧；局域网 20 fps 约 5~9 Mbps）。公网经 frp 时自动切
  `mode=low`（8 fps、640px、q58，实测 ~0.48 Mbps），云端 1 Mbps 余量留给 `/health` 与控制请求；
  需要更高公网画质可调 `stream_fps` 或直接改 low 预设。
- **检测框异步滞后**：画面不等待推理，但框比画面最多滞后约一个推理周期
  （Pi 5 约 100 ms + 缓存年龄，帧头 `det_age_ms` 可见），快速运动场景可能看到框略拖后。
- **IMU 无磁力计**：`yaw` 只能陀螺积分 + 静止回零，长时间会漂移；`roll/pitch` 依赖
  加速度计，剧烈运动时可能被短时运动加速度干扰。重启/静止约 2 秒重新校准。
- **前端三轴几何为示意**：立方体是姿态可视化（边长/透视/配色不代表 CAD 尺寸），
  三轴颜色只用于区分方向；角度以右侧传感器读数为准，不做传感器标定。
- **vision_msgs 可能未装**：当前 Pi 上未安装 `ros-jazzy-vision-msgs`（apt 源 403），
  检测结果不发 ROS `/detections` 话题，但网页画框和 `/snapshot.jpg?box=1` 正常。
- **合成源不是摄像头的替代品**。`scripts/tests/fake_cam.py` 完全不经过 V4L2，
  它跑得通只能证明「ROS 2 → 推流 → 前端」没问题，**不能**证明采集层没问题。
  它的定位是"隔离变量"和"演示兜底"，不是绕过硬件。

## 十三、文档

| 文档 | 内容 |
|---|---|
| [`docs/设计说明.md`](docs/设计说明.md) | V4L2 八步细节、每条取舍的实测依据、与参考项目的差异 |
| [`docs/界面设计规范.md`](docs/界面设计规范.md) | 网页 UI 四条硬性规则（黑白灰 / 大圆字 / 悬浮提示 / Material Web）与实现约定 |
| [`docs/树莓派部署.md`](docs/树莓派部署.md) | Pi 5 上电即出画面、局域网浏览器访问、自启与排错 |
| [`docs/环境配置清单.md`](docs/环境配置清单.md) | 版本清单、WSL 与树莓派的配置差异、启动命令 |
| [`docs/验收记录.md`](docs/验收记录.md) | 每条怎么验、看到什么算过；含不通过项与复现命令 |
| [`docs/常用命令.md`](docs/常用命令.md) | **日常只用这一页**：编译/体检/运行/抓帧/对焦/诊断的现成命令 |

## 十四、参考

架构与多条实测结论来自 [ros2-yolo-vision-link](https://github.com/FFFantasy11/ros2-yolo-vision-link)（Ubuntu 24.04 / ROS 2 Jazzy / 树莓派 5）。
本项目按 Ubuntu 22.04 + ROS 2 Humble + WSL2 重做，采集层由 OpenCV `VideoCapture`
换成自己实现的 V4L2 ioctl/mmap，并补了设备体检工具与 WSL USB 直通流程。

## License

MIT

---

## English

A real-time vision + attitude pipeline: **USB camera → V4L2 → ROS 2 → (optional) YOLOv8n → WebSocket → browser + MPU6050 3D view**.

A C++ node captures any UVC camera through raw V4L2 ioctls (`S_FMT` / `REQBUFS` /
`mmap` / `QBUF` / `STREAMON` / `DQBUF`), passes MJPG frames through without re-encoding
and publishes `sensor_msgs/CompressedImage` with `BEST_EFFORT + KEEP_LAST(1)`. A Python
node (**three decoupled paths**) writes a preview frame immediately in the ROS callback,
runs YOLOv8n ONNX (416) asynchronously in a separate inference thread (results go into a
detection cache), and serves HTTP + WebSocket (`/ws` image frames with `[4B length][JSON
header][JPEG]` + vector boxes; `/ws/imu` independent ~100 Hz JSON attitude stream).

On Raspberry Pi 5 (8 GB, Ubuntu 24.04, ROS 2 Jazzy) measured with 1280×720@30 MJPG:
preview **~20 fps** (decoupled from inference), YOLOv8n ONNX416 **~95–110 ms/frame**
(~9.5 fps), `lat_ms` average ~2 ms (capture timestamp → node), detection boxes async
with `det_age_ms` visible in the frame header; MPU6050 (I2C1) runs at **~95 Hz** with
Kalman filtering and an independent `/ws/imu` channel. The web UI has a camera view and
an IMU view with a hand-built Canvas 2D geometric cube and three highlighted axes (X red /
Y green / Z blue) that follow roll/pitch/yaw. The UI uses a black/white/gray palette, large
rounded Nunito typography, hover tooltips for all hints, and locally bundled Google
Material Web components (`md-tabs`, icon buttons, dialog, progress). Public connections
through frp automatically switch to a low-bandwidth mode (~8 fps, 640px JPEG, ~0.5 Mbps)
while LAN keeps 20 fps 1280×720.
See [`docs/树莓派部署.md`](docs/树莓派部署.md) and the Chinese sections above for details.

```bash
bash scripts/wsl/02_run_cam.sh              # terminal A: capture
bash scripts/wsl/03_run_viewer.sh --yolo     # terminal B: web + detection
# open http://<host-ip>:8000
```

Also runs on Raspberry Pi 5 (Ubuntu 24.04 / ROS 2 Jazzy) — see
[`docs/树莓派部署.md`](docs/树莓派部署.md). Inference stays optional and degrades
silently to pure preview when `ultralytics` or the weights are missing.

No kernel module is written: the built-in `uvcvideo` driver binds the device, and the
capture layer is implemented in user space — see
[`docs/设计说明.md`](docs/设计说明.md) for the reasoning.

