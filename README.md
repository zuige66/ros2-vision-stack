# ros2-vision-stack

**远程画面：摄像头 → V4L2 → ROS 2 →（可选）YOLOv8 → 浏览器实时画面。**

插一颗免驱摄像头，局域网里任何设备打开网页就能看到画面；再开一个参数，
画面里的人、键盘、杯子会被 YOLOv8 框出来。客户端不装任何东西。

<img src="usb-cam-link/docs/images/yolo-view.jpg" width="720" alt="浏览器里的实时画面与检测框">

## 里面有什么

```
ros2-vision-stack/
└── usb-cam-link/        ← 全部代码和文档都在这里
```

| 部分 | 说明 |
|---|---|
| `usb_cam_node`（C++） | V4L2 八步取流（`S_FMT`/`REQBUFS`/`mmap`/`QBUF`/`STREAMON`/`DQBUF`），MJPG 直通不重编码，发 `sensor_msgs/CompressedImage` |
| `cam_viewer`（Python） | 订阅 → 可选 YOLOv8 推理 → aiohttp + WebSocket 推给浏览器，前端 canvas 画框 |
| `cam_probe`（C++） | 摄像头体检工具，插上先跑它，看格式/帧率/控件是否真的支持 |

不写内核模块——UVC 摄像头由系统自带的 `uvcvideo` 接管，本项目的代码全在用户态。

## 跑起来

两个终端，缺一不可：

```bash
bash usb-cam-link/scripts/wsl/02_run_cam.sh            # A：采集
bash usb-cam-link/scripts/wsl/03_run_viewer.sh --yolo  # B：网页 + 检测
```

浏览器开 `http://<本机IP>:8000`（去掉 `--yolo` 就是纯预览）。
只有网页节点在跑时，页面会一直显示"等待第一帧"。

树莓派上（Pi 4/22.04 或 Pi 5/24.04 都行）：

```bash
bash usb-cam-link/scripts/pi/install_deps.sh
bash usb-cam-link/scripts/pi/build.sh
bash usb-cam-link/scripts/pi/start_cam.sh      # 另开终端
bash usb-cam-link/scripts/pi/start_viewer.sh
```

## 实测

1280×720 @ 20 fps，每帧约 57 KB（≈9 Mbps），局域网直连；YOLOv8n 在 GTX 1060 上
**29~32 ms/帧**，同机纯 CPU 要 565 ms。Pi 5 纯 CPU 约 5~8 fps。

## 家属端 App

`usb-cam-link/android/` 是「远程画面」App（包名 `com.example.remoteview`），把网页装进 WebView，
补上导航、设置、断线重连和关于页。画面工具条里的截图/录像**只存手机本地**
（`Pictures/远程画面/`、`Movies/远程画面/`），服务端不保存任何图片或录像。

## 文档

| 文档 | 内容 |
|---|---|
| [`usb-cam-link/README.md`](usb-cam-link/README.md) | 完整说明：架构、参数、排障表、WSL 与树莓派全流程 |
| [`docs/远程画面技术路线.md`](usb-cam-link/docs/远程画面技术路线.md) | 产品路线与方案选型 |
| [`docs/树莓派部署.md`](usb-cam-link/docs/树莓派部署.md) | 上电即出画面、开机自启、局域网访问 |
| [`docs/常用命令.md`](usb-cam-link/docs/常用命令.md) | 日常只用这一页 |
| [`docs/设计说明.md`](usb-cam-link/docs/设计说明.md) | 每条技术取舍的实测依据 |

环境：Ubuntu 22.04 + ROS 2 Humble（开发在 WSL2），树莓派上 22.04/Humble 与 24.04/Jazzy 通用。

## License

MIT
