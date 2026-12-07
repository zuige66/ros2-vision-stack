# 远程画面 → ROS 2 → YOLOv8 → 浏览器实时画面

**远程画面：摄像头 → V4L2 用户态采集 → JPEG → ROS 2 Humble →（可选）YOLOv8 → WebSocket → 浏览器 canvas**

稳定 20 fps 出流 ｜ 推理 29 ms/帧 ｜ 局域网浏览器零安装 ｜ 不写内核模块

[实际效果](#实际效果) · [架构](#二架构) · [快速开始](#四快速开始wsl2) · [树莓派部署](#五树莓派部署) · [参数](#六参数) · [排障](#七排障)

**仓库**：https://github.com/zuige66/ros2-vision-stack.git

一台机器接摄像头做采集，任何有浏览器的设备打开网址就能看到画面；
再开一个参数，画面里的东西会被 YOLOv8 认出来——框、类别、置信度都在浏览器里实时画。
面向 Ubuntu 22.04，开发在 WSL2，也可直接跑在原生 Ubuntu（本文档的实拍就是这样跑的），
最终部署到树莓派。不写内核模块，用内核自带的 `uvcvideo` 驱动 + 自己实现的 V4L2 采集层。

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

本机实测（Ubuntu 22.04 台式机 + 摄像头 + GTX 1060）：

| 指标 | 实测值 |
|---|---|
| 采集 | 1280×720 @ 20 fps，MJPG 直通，JPEG 质量 80（这颗模组 720p 上限就是 20 fps） |
| 网页出流 | 19.5~19.9 fps，每帧约 57 KB，带宽约 **9 Mbps** |
| YOLOv8n 推理 | **29~32 ms/帧**（GPU，imgsz 640）；同机纯 CPU 是 565 ms |
| 检测框 | 前端 canvas 绘制，随帧下发，不额外占带宽 |
| 局域网访问 | 另一台电脑浏览器直开 `http://<IP>:8000`，客户端不装任何东西 |

> **环境已经装好，只想再跑一次？**两个终端：
> ```bash
> bash ~/ros2-vision-stack/scripts/wsl/02_run_cam.sh            # 终端 A：采集
> bash ~/ros2-vision-stack/scripts/wsl/03_run_viewer.sh --yolo  # 终端 B：网页 + 检测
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

## 二、架构

```
┌──────────── Windows ─────────────┐      ┌───────── WSL2 / Ubuntu 22.04 ─────────┐
│ 摄像头      FHD C3 Camera        │      │                                      │
│   VID 32E6 / PID 9221            │      │  /dev/video0                         │
│        │ usbipd-win 转发          │      │      │ V4L2: ioctl + mmap + poll     │
└────────┼─────────────────────────┘      │      ▼                               │
         └────────── USB/IP ──────────────►│  usb_cam_node  [C++]                 │
                                          │    原始帧 → JPEG（MJPG 则零重编码）  │
                                          │    → /image_raw/compressed           │
                                          │      QoS: BEST_EFFORT, KEEP_LAST(1)  │
                                          │      ▼                               │
                                          │  cam_viewer  [Python]                │
                                          │    订阅 →（可选 YOLOv8）→ HTTP+WS    │
                                          └──────┬───────────────────────────────┘
                                                 │ ws://host:8000/ws
                                                 ▼
                                        浏览器 canvas 画图 + 矢量框
```

两个节点，一个话题：

| 节点 | 语言 | 职责 | 不做的事 |
|---|---|---|---|
| `usb_cam_node` | C++ | V4L2 取流、JPEG 编码、发布 `CompressedImage` | 不解码、不推理、不做图像处理 |
| `cam_viewer` | Python | 订阅、可选推理、HTTP + WebSocket 推流 | 不在回调里推理 |

同一份 V4L2 代码还编出了一个体检工具 `cam_probe`，插上摄像头第一步就跑它。

## 三、目录结构

```
ros2-vision-stack/                      # git 根目录，整个项目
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
│       ├── cam_viewer/viewer_node.py  订阅 + 推理 worker + aiohttp 服务
│       ├── cam_viewer/web/index.html  前端：canvas 画图 + 叠加框 + HUD
│       ├── config/viewer.yaml
│       └── launch/viewer.launch.py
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
│   │   ├── install_deps.sh            apt 运行时依赖（aiohttp/opencv/v4l-utils）
│   │   ├── install_yolo.sh            torch + ultralytics + 权重（numpy 钉 <2）
│   │   ├── build.sh                   树莓派上编译
│   │   ├── start_cam.sh               前台手动跑采集（调试）
│   │   ├── start_viewer.sh            前台手动跑网页（调试）
│   │   ├── install_service.sh         装两个开机自启服务（用户级 systemd + linger）
│   │   ├── vision-cam.service.in      采集服务模板
│   │   ├── vision-viewer.service.in   网页服务模板
│   │   ├── net_info.sh                局域网访问地址自检（IP/端口/防火墙/自测）
│   │   └── cam_ctl.sh                 status/start/stop/restart/log/dev/url
│   └── fetch_model.sh                 下载 yolov8n.pt
├── docs/
    ├── images/                        README 用的两张实拍/截图
    ├── 设计说明.md                    每个技术取舍的依据（含 V4L2 细节）
    ├── 树莓派部署.md                   Pi 5 上电即出画面 + 局域网浏览器访问的完整流程
    ├── 常用命令.md                    按场景查的命令清单（含"看本机 IP / 异机访问"）
    ├── 验收记录.md                    每轮实测的数据留档
    └── 环境配置清单.md                 版本清单、WSL 与树莓派的差异
└── android/                           远程画面 App（Compose + WebView 壳）
    ├── app/src/main/java/.../remoteview/
    ├── app/src/main/res/
    └── gradle/ + gradlew
```

## 四、快速开始（WSL2）

前提：Windows 11 + WSL2 + **Ubuntu-22.04** 发行版 + 插着摄像头。

### 第 0 步：装 usbipd-win（只一次）

WSL2 是虚拟机，看不到 Windows 的 USB 设备，需要把设备"借"过去。

```powershell
cd D:\Workplace\robot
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
# 在 WSL 的 Ubuntu 22.04 里
cd /mnt/d/Workplace/robot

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

源码在 `D:\Workplace\robot`，编译在 `~/ros2-vision-stack`。
**不在 `/mnt/d` 下直接编译**：跨文件系统的 9p 挂载对 inode 和权限支持不全，慢且容易出怪问题。

### 第 4 步：跑起来

两个终端：

```bash
# 终端 A
bash ~/ros2-vision-stack/scripts/wsl/02_run_cam.sh

# 终端 B
bash ~/ros2-vision-stack/scripts/wsl/03_run_viewer.sh
```

浏览器打开 <http://localhost:8000>。

画面下方有一条工具条，鼠标直接用：

| 按钮 | 作用 |
|---|---|
| 全屏 | 全屏的是整个舞台而不是只有画面，所以全屏中工具条仍可点；Esc 退出 |
| 检测框 | 显示/隐藏 YOLO 框，开着是绿色。关掉后右上角目标统计照常更新 |
| 详情 | 原始帧 header + `/health`，排查时不用开终端 |
| 截图 | 存 `cam_YYYYMMDD_HHMMSS.png`，**含检测框**，所见即所得 |
| 录制 | 开始/停止，存 `cam_YYYYMMDD_HHMMSS.webm`，录制中按钮上走秒 |

> 快捷键 `F` / `B` / `I` 仍然保留，但它依赖页面有焦点——切过窗口、点过地址栏之后
> 就收不到 `keydown` 了。这就是这几个动作都做成按钮的原因。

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
bash ~/ros2-vision-stack/scripts/wsl/10_run_fake_cam.sh
```

画面是棋盘格 + 帧号 + 移动竖条 + 底部色带，用途很直接：
帧号跳号=丢帧，竖条一跳一大截=卡顿，色带左蓝右红=通道装反了。
这一段全绿而真摄像头不行，问题就只在 V4L2 采集层，与网页/推流无关。

> 合成源**不要和采集节点同时跑**：同一个话题两个发布者，画面会来回跳。

### 第 6 步：开 YOLO 检测（可选）

检测是**可选模块**，不装也完全能跑，只是不画框。开它三步：

**① 装依赖 + 下权重**（一条命令，约 1GB，装到 `~/.local`，不用 sudo）

```bash
bash ~/ros2-vision-stack/scripts/pi/install_yolo.sh --mirror aliyun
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
bash ~/ros2-vision-stack/scripts/wsl/03_run_viewer.sh --yolo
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

**开检测后帧率会降，这是设计如此，不是卡住了**：推理 worker 只取最新一帧、不排队
（`/health` 里的 `dropped` 就是这个差值），所以页面帧率 = **min(采集帧率, 推理帧率)**。
推理慢于采集时，采集端照常在跑，被合并掉的帧就是 `dropped`。

实测（ultralytics 8.4 / torch 2.14）：

| 平台 | `imgsz=640` | `imgsz=416` |
|---|---|---|
| **GTX 1060 6G（cu126 版 torch）** | **29~32 ms → 可跑满 20 fps 采集** | 约 20 ms |
| A10-7850K（2014 老四核，纯 CPU） | 565 ms → 1.8 fps | 270 ms → 3.6 fps |
| Pi 5（CPU） | 5~8 fps | 10~15 fps |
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


## 五、树莓派部署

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
ln -sfn ~/Workplaces/ros2/ros2-vision-stack ~/ros2-vision-stack

bash ~/ros2-vision-stack/scripts/wsl/00_install_ros_humble.sh   # 22.04；24.04 用 Jazzy，见文档
bash ~/ros2-vision-stack/scripts/pi/install_deps.sh
bash ~/ros2-vision-stack/scripts/pi/build.sh

# 分段验证：设备 → 采集 → 网页 → 本机 /health，全绿再往下
bash ~/ros2-vision-stack/scripts/pi/start_cam.sh
bash ~/ros2-vision-stack/scripts/pi/start_viewer.sh

# 满意后装自启（采集 + 网页两个服务，带 linger，上电即出流）
bash ~/ros2-vision-stack/scripts/pi/install_service.sh
```

日常：

```bash
bash scripts/pi/cam_ctl.sh status        # 两个服务 + 设备 + 8000 端口 + 话题频率
bash scripts/pi/cam_ctl.sh log cam-viewer  # 网页节点实时日志
bash scripts/pi/cam_ctl.sh url           # 局域网该用哪个地址（含防火墙自检）
```

脚本里的 ROS 路径按 `/opt/ros/*` 探测，**没有写死 humble**：Pi 4 + 22.04(Humble) 与
Pi 5 + 24.04(Jazzy) 都能直接用。

关于推理：Pi 5 跑 YOLOv8n 大约 5~8 fps（imgsz 640），页面帧率就等于推理帧率。
想要 30fps 带框，只能上 AI 加速卡，或者把推理放回 PC（模式 A）。

## 六、参数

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

## 七、排障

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

## 八、已知限制

- **UVC 免驱摄像头**才能用这条路。非 UVC 设备要写内核模块，不在本项目范围。
- **同一时刻只能一个进程占用**摄像头，自启服务和手动脚本会打架。
- **单路视频流**。多摄像头要复制节点实例、改话题名与端口，目前没做多实例隔离。
- **端到端延迟需要两端对时**才有意义（`header.stamp` 是采集端时钟）。
  WSL 与树莓派之间可装 `chrony`；同机自测时该值即真实链路延迟。
- **不做 H.264**。用 JPEG 换的是零插件、零解码延迟，代价是带宽
  （720p30 MJPG 实测约 2~5 Mbps，浏览器 canvas 直接解，不需要任何播放器）。
- **合成源不是摄像头的替代品**。`scripts/tests/fake_cam.py` 完全不经过 V4L2，
  它跑得通只能证明「ROS 2 → 推流 → 前端」没问题，**不能**证明采集层没问题。
  它的定位是"隔离变量"和"演示兜底"，不是绕过硬件。

## 九、安卓 App（家属端）

网页是给调试和电脑看的；家属手机上装的是 `android/` 下的壳应用（包名 `com.example.remoteview`，
v0.3.0 起是**单 Activity + 上下导航**：顶栏标题/状态/感叹号，底栏「画面 / 连接 / 关于」，
UI 用 Jetpack Compose + Material 3 Expressive）。
它不重写播放器，只把网页装进全屏 WebView，再补上"家属不会操作"的那部分：

| 能力 | 行为 |
|---|---|
| 导航 | 底栏三页：**画面 / 设置 / 关于**；顶栏标题随页切换（画面 / 设置） |
| 提示 | 页面上不放说明小字；地址/令牌/带宽/暂停/中继全部收进右上角 **感叹号** 弹窗 |
| 设置 | 地址 + 令牌 +「测试连接 / 保存并观看」，另有**画面设置**三项：保持常亮、切走时暂停、回来自动续播 |
| 更新 | 关于页自动检查 GitHub 最新 Release；有新版本时顶部出提醒横幅，卡片里有「检查更新」行，可跳下载 |
| 断线 | 自动重连，退避 3→5→8→10 秒，不设次数上限；错误卡显示原因与倒计时 |
| 令牌错（401/403） | **停止**自动重试，卡片直接给「去设置」，避免重试风暴 |
| 地址错（404） | 同上，提示检查地址 |
| **暂停** | 画面**右下角**「暂停」：跳 `about:blank` **断开视频流**，服务端连接归零、不耗流量；「继续观看」重新加载（约 1 秒） |
| 关于 | 与 `d/workplace/todo` 同款且**无顶栏**：mesh 渐变 hero + 下拉内容覆盖 + 开发者卡片 + 应用/项目卡片 + 检查更新 |
| 常亮 | 看多久都不熄屏；转屏不重建 WebView |
| **截图 / 录制** | 画面工具条的相机 / 录制按钮：截图存 `Pictures/远程画面/`，录像存 `Movies/远程画面/`，文件名 `远程画面_时间戳.png/.webm`；**只存手机，不上传服务器** |

App 里截图/录制走 `RemoteViewCapture` JS Bridge：canvas 的 blob 转 base64 分片交给原生写 MediaStore
（Android 9 及以下写应用外部私有目录，免存储权限）。桌面浏览器没有这个对象，仍走原来的
`<a download>`。录制期间不要切页或按暂停——页面卸载会让最后一片分片来不及写完。

> **改名提示**：包名已从 `com.example.wheelcam` 改为 `com.example.remoteview`，手机上是另一个 App，
> 旧的地址和令牌不迁移，需要重新填一次；旧包不会自动卸载。版本号仍为 v0.3.2。

构建（必须显式指定 JDK 17，否则会被 VS Code 的残缺 JRE 劫持）：

```bash
cd android
export JAVA_HOME=/path/to/jdk-17
./gradlew assembleDebug
# 产物：app/build/outputs/apk/debug/app-debug.apk（debug 包约 13 MB，含 Compose 调试工具）
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

首次打开按提示填 `frp 映射后的公网地址` 与 `viewer.yaml` 里的 `token`，点「测试连接」确认再保存。

> **关于 token**：它是设备 `viewer.yaml` 里的**固定字符串**（不是每次生成），App 会自动拼
> `?token=`，所以手机上不用记。用电脑浏览器直接开 `http://<设备IP>:8000` 会返回
> 「需要访问令牌」，把地址补成 `http://<设备IP>:8000/?token=<token>` 即可，
> 首次通过会种 7 天 Cookie，之后刷新不用再带参数。
> 局域网自用嫌麻烦可以把 `token: ""` 改回去并重启 cam-viewer，但**公网 18000 会变成谁都能看**，
> 只在确认端口没暴露时这么做。

> 调试钩子（仅 debug 包生效，release 忽略）：
> `adb shell am start -n com.example.remoteview/.MainActivity -e screen about`
> 直达关于页（`setup` / `info` 同理）；`--ez paused true` 以暂停态启动，用来验证"零流量"。

网页在 2026-12-07 整体重做，改为 **Google 官方 Material Web Components**（`@material/web` 2.5，
打包成单个 76 KB 的 `web/vendor/material-web.js`，不依赖 CDN）：

- 顶栏只有标题 + 三个数字（fps / Mbps / ms），**去掉了原来那个会呼吸的小绿点**
- 视频区纯黑，没有边框/卡片/统计块
- 工具条是单行圆形图标（全屏 / 检测框 / 详情 / 截图 / 录制），详情用 `md-dialog`
- 页脚只留 收发 与 连接
- 原来那 8 个指标块：关键的三个留在顶栏，其余进「详情」弹窗

阶段 1 的前提没变：**设备端先把码率压到 1.7 Mbps 以内**（`-p width:=640 -p height:=480 -p fps:=15.0`），
服务器出网 < 2 Mbps 时重连救不了，只会看到延迟越积越大。

方案与计划见 [`docs/实时视频_安卓方案.md`](docs/实时视频_安卓方案.md)、
[`docs/安卓App开发计划.md`](docs/安卓App开发计划.md)（含真机验收清单）。

## 十、文档

| 文档 | 内容 |
|---|---|
| [`docs/设计说明.md`](docs/设计说明.md) | V4L2 八步细节、每条取舍的实测依据、与参考项目的差异 |
| [`docs/树莓派部署.md`](docs/树莓派部署.md) | Pi 5 上电即出画面、局域网浏览器访问、自启与排错 |
| [`docs/环境配置清单.md`](docs/环境配置清单.md) | 版本清单、WSL 与树莓派的配置差异、启动命令 |
| [`docs/验收记录.md`](docs/验收记录.md) | 每条怎么验、看到什么算过；含不通过项与复现命令 |
| [`docs/常用命令.md`](docs/常用命令.md) | **日常只用这一页**：编译/体检/运行/抓帧/对焦/诊断的现成命令 |
| [`docs/实时视频_安卓方案.md`](docs/实时视频_安卓方案.md) | 传输两阶段（frp → MediaMTX/WebRTC）、安卓三种播放方式、带宽决策表 |
| [`docs/安卓App开发计划.md`](docs/安卓App开发计划.md) | 家属端 App 的范围、工程结构、重连策略、任务分解与验收清单 |

## 十一、参考

架构与多条实测结论来自 [ros2-yolo-vision-link](https://github.com/FFFantasy11/ros2-yolo-vision-link)（Ubuntu 24.04 / ROS 2 Jazzy / 树莓派 5）。
本项目按 Ubuntu 22.04 + ROS 2 Humble + WSL2 重做，采集层由 OpenCV `VideoCapture`
换成自己实现的 V4L2 ioctl/mmap，并补了设备体检工具与 WSL USB 直通流程。

## License

MIT

---

## English

A real-time vision pipeline: **USB camera → V4L2 → ROS 2 → (optional) YOLOv8 → browser**.

A C++ node captures from any UVC camera through raw V4L2 ioctls (`S_FMT` / `REQBUFS` /
`mmap` / `QBUF` / `STREAMON` / `DQBUF`), converts frames to JPEG (MJPG modules pass
through without re-encoding) and publishes `sensor_msgs/CompressedImage` with
`BEST_EFFORT + KEEP_LAST(1)`, so the queue can never build up. A Python node subscribes,
optionally runs YOLOv8n on the latest frame only (no queuing), and pushes the original
frame plus vector boxes to the browser over `[4B length][JSON header][JPEG]` WebSocket.

Measured on Ubuntu 22.04, 1280×720 @ 20 fps, ~57 KB/frame (~9 Mbps), YOLOv8n at
**29~32 ms/frame** on a GTX 1060 (565 ms on CPU). Client needs nothing but a browser.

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

