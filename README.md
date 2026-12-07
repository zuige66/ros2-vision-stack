# 远程画面

摄像头 → V4L2 → ROS 2 Humble →（可选）YOLOv8 → WebSocket → 浏览器 / Android App。

局域网里任何设备打开网页就能看实时画面；家属手机装「远程画面」App，填一次地址和令牌即可。
不写内核模块，用系统自带的 `uvcvideo` + 用户态 V4L2 采集。服务端只推帧，不保存图片或录像。

![远程画面 App 画面页](docs/images/app-main.png)

## 快速开始

两个终端，缺一不可（Windows 上在 WSL2 里跑）：

```bash
bash scripts/wsl/02_run_cam.sh             # A：采集
bash scripts/wsl/03_run_viewer.sh --yolo   # B：网页 + 检测（去掉 --yolo 就是纯预览）
```

浏览器打开 `http://<本机IP>:8000`。只有网页节点在跑时会一直显示"等待第一帧"。

树莓派上：

```bash
bash scripts/pi/install_deps.sh
bash scripts/pi/build.sh
bash scripts/pi/start_cam.sh      # 另开终端
bash scripts/pi/start_viewer.sh
```

实测：1280×720 @ 20 fps，YOLOv8n 在 GTX 1060 上 29~32 ms/帧，Pi 5 纯 CPU 约 5~8 fps。
设备端先把码率压到 1.7 Mbps 以内（`-p width:=640 -p height:=480 -p fps:=15.0`），
出网带宽 < 2 Mbps 时重连救不了延迟。

## 架构

```
摄像头 (V4L2/MJPG)
   ↓  usb_cam_link（C++ ROS 2 节点，发 CompressedImage）
ROS 2 Humble
   ↓  cam_viewer（Python，可选 YOLOv8 推理）
aiohttp + WebSocket
   ├── 浏览器：canvas 画帧 + 检测框 + 工具条
   └── Android App：WebView 嵌页面，原生补导航/设置/关于
        ↓  frp 转发 18000 端口（云主机只跑 frps，不存项目代码）
```

浏览器带 `?token=` 访问；App 自动拼。令牌是设备 `viewer.yaml` 里的固定字符串，不是账号登录。

## 目录结构

git 根目录就是整个项目，没有多余的嵌套层：

```
.
├── android/      远程画面 App（Compose + WebView 壳，包名 com.example.remoteview）
├── ros2_ws/      ROS 2 工作区：usb_cam_link（采集）、cam_viewer（网页）
├── scripts/      WSL / 树莓派 / PC 的启动、部署、体检脚本
├── docs/         方案、计划、验收记录、常用命令、截图
├── AGENTS.md     项目约定（含"禁止截图调试 UI"红线）
└── README.md     本文件
```

## 文档

| 文档 | 内容 |
|---|---|
| [`android/README.md`](android/README.md) | App 的功能、构建安装、截图录像落盘、调试参数 |
| [`docs/常用命令.md`](docs/常用命令.md) | 日常只用这一页 |
| [`docs/设计说明.md`](docs/设计说明.md) | 每条技术取舍的实测依据 |
| [`docs/远程画面技术路线.md`](docs/远程画面技术路线.md) | 产品路线与方案选型 |
| [`docs/树莓派部署.md`](docs/树莓派部署.md) | 上电即出画面、开机自启、局域网访问 |
| [`docs/环境配置清单.md`](docs/环境配置清单.md) | 版本清单、WSL 与 Pi 的差异 |
| [`docs/跨网访问.md`](docs/跨网访问.md) | frp 穿透与公网访问 |
| [`docs/安卓App开发计划.md`](docs/安卓App开发计划.md) | App 的迭代记录 |
| [`docs/验收记录.md`](docs/验收记录.md) | 逐轮实测数据 |

环境：Ubuntu 22.04 + ROS 2 Humble（开发在 WSL2），树莓派上 22.04/Humble 与 24.04/Jazzy 通用。

## License

MIT
