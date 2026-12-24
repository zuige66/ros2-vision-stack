# 银尔达 Y100E（Air780E）Cat.1 DTU 与测试底板使用

> 适用：手头有银尔达 **Y100E（Air780E 方案）4G Cat.1 DTU 通信/定位模块 + 测试底板 + SIM 卡**，想接到
> 树莓派或服务器做数据上报。先看清定位，避免把它当成“4G 网卡”用错。
>
> 依据：银尔达官方资料（`yinerda.yuque.com/yt1fh6/4gdtu`、`dtu.yinerda.com`）与合宙 Air780E 文档整理；
> 具体引脚/丝印以你手上底板为准，不同批次底板（YED-M-Test-C 等）接口数量略有差异。

## 0. 先说结论：它是 DTU，不是 4G 网卡

| 能力 | 说明 |
|---|---|
| **串口 ↔ 4G 透传** | 模块内部已配 DTU 透传固件，把 TTL 串口数据自动打包成 TCP / UDP / MQTT / HTTP / WebSocket 发到服务器，双向收发 |
| **定位** | 模块带独立 GNSS（GPS+北斗，ATGM336H）或基站/WiFi 定位；通过 DTU/IOT 平台任务或 NMEA 使用 |
| **USB 口** | 主要用于固件升级和抓调试日志，**不会**像手机热点那样给树莓派提供 `wwan0/usb0` 网络接口 |
| **不能做** | 不能跑 `frpc`、不能直接把 `/ws` 视频页面暴露到公网；串口默认 115200 bps（约 92 kbps 上限）也远不够传视频 |
| **固件注意** | 银尔达说明 AT 版本和 DTU 版本硬件不同，**不能互刷**；不要随手刷 Air780E AT 固件 |

> 想让 Pi 走 4G 上网 + 公网页面：需要 **4G 路由器 / USB 4G 网卡 / AT 固件版 Air780E（RNDIS/ECM/PPP）**，
> 这块 Y100E DTU 更合适做**传感器遥测、GNSS 定位上报、短信/告警**，不是视频通道。

## 1. 硬件准备与接线

需要：SIM 卡（4G 流量卡/手机卡，开通数据）、4G 天线（**必须接**）、GPS 天线（可选，室外朝天空）、
电源（测试底板 DC 座一般 5~12 V，推荐 12 V/1 A 以上、≥10 W）、USB-TTL/CH340（电脑或 Pi 调试用）。

底板常见接口（按丝印核对）：

| 项目 | 接法/注意 |
|---|---|
| 电源 VIN/GND | 接底板 DC 5~12 V（推荐 12 V 1 A，功率 ≥10 W）；**USB 调试口一般只供信号，不带足射频供电** |
| SIM 卡 | 断电插卡，缺口方向按卡槽丝印，插到“咔”一声；不能用纯物联网贴片卡替代外置卡槽时注意版本 |
| 4G 天线 | 接 IPEX 口或 SMA 口，**开机前务必接好**，不接天线容易信号差/驻波异常 |
| GPS 天线 | 接 GNSS IPEX 口，陶瓷有源天线放室外或窗边朝上；室内常定位不到 |
| USB/串口测试口 | 底板若带 USB-TTL（CH340），直接 USB 插电脑或 Pi；若只有 TTL 排针，用 USB-TTL 线：模块 RX←USB-TTL TX、模块 TX→USB-TTL RX、GND 共地 |
| 按键 | BOOT：下载模式（按住再上电）；Reload：长按 7 秒恢复出厂；PWR/开机键：长按 1.5 秒开关机（部分底板自动开机） |

> 注意：如果模块核心板单独供电，Air780E 方案工作电压 **3.3~4.2 V**（峰值电流 2 A），不要直接接 5 V；
> 底板带 DC 降压则可直接 5~12 V。不要把 12 V 接到 Pi 的 3V3/5V 引脚，也不要把模块 VCC 与 Pi GPIO 直连供电。

### LED 状态（快速判断）

| NET LED 现象 | 含义 |
|---|---|
| 亮 5 s / 灭 5 s | SIM 卡不识别（查卡方向/是否欠费/卡片类型） |
| 100 ms 快速闪烁 | SIM 卡正常，但注册不了 4G 网络（查信号/天线/APN/套餐） |
| 500 ms 慢闪 | 已注册 4G，但还没连上服务器（查服务器地址/端口/参数是否更新） |
| 1000 ms 慢闪（或常亮） | 已成功连上服务器，正常透传 |
| 1PPS LED（GPS） | 定位成功后 1 s 闪一次；不亮表示未定位（室内正常） |

## 2. 先在电脑上调通（推荐顺序）

1. 断电插 SIM、接 4G 天线、接底板电源，开机；确认 NET LED 进入慢闪。
2. USB 接电脑，Windows 装 CH340 驱动；Linux 一般自动识别 `/dev/ttyUSB0`（`lsusb`/`dmesg | tail` 确认）。
   串口参数通常 **115200、8N1**（以模块当前参数为准；YEDTestTools 可直接选串口）。
3. 用银尔达 **YEDTestTools** 的快捷命令读取信息（或串口助手发命令，结尾 `\r\n`）：
   - 读取 IMEI / ICCID / 固件版本 / 信号质量（工具里对应 `config.getimei`、`config.geticcid`、`config.get.firmwarever`、`config.get.csqir` 等预设）
   - 重启：`config.set.reboot`（以工具预设/官方手册为准）
4. 在 **DTU 配置平台** `https://dtu.yinerda.com` 配参数（官方推荐方式，比手敲命令不易出错）：
   - 注册/登录 → 设备管理 → 添加设备（扫模块二维码或填 IMEI；提示“设备不存在”说明未授权，需联系销售）
   - 创建分组：**分组产品型号必须与设备列表中的产品型号一致**，再把设备分进分组
   - 参数配置：串口参数（默认 115200-8-N-1，按你接的设备改）、**网络通道选 TCP**，填服务器地址/端口
     （例如云主机 `8.219.255.21` 加一个空闲端口如 `9000`，记得云安全组/防火墙放行）
   - 保存参数 → **设备断电重启**，等待 20~30 秒自动拉取参数；平台设备在线、NET LED 1 s 慢闪即成功
5. 云端开一个测试监听（临时）：
   ```bash
   # 云主机上临时监听 9000（用完关掉，或换 python 服务）
   nc -lvnp 9000
   ```
   串口助手发送任意文字，云主机 `nc` 里应收到；云主机回发文字，串口助手也应收到。

## 3. 接到树莓派（推荐 USB-TTL，不用改 Pi 的 UART 配置）

当前 Pi 5 / Ubuntu 24.04 只看到 `/dev/ttyAMA10`，40pin 的 GPIO14/15 串口默认没启用，**最省事的是
USB-TTL（CH340）插 Pi 的 USB 口**：

```
Y100E 测试底板/排针          USB-TTL(CH340)              Pi 5 USB
  TX  ------------------->  RX
  RX  <-------------------  TX
  GND --------------------  GND
  VIN/GND ← 独立 DC 电源（不要从 Pi 取电）
```

插上后 Pi 上应出现 `/dev/ttyUSB0`（`ls -l /dev/ttyUSB*`；可能在 `dialout` 组，`ubuntu` 默认有权限）。

最小读写验证（pyserial，`sudo apt install python3-serial` 或 `pip install pyserial`）：

```python
import serial, time
ser = serial.Serial('/dev/ttyUSB0', 115200, timeout=1)
ser.write(b'hello from pi\r\n')
print(ser.read(200))
ser.close()
```

链路是：**Pi 写串口 → DTU 打包 → 4G → 云主机 TCP 端口**；反向同理。

### 如果用 Pi 40pin GPIO UART（可选，较麻烦）

接法：Y100E `TX → Pi GPIO15 (pin 10, RXD)`、`RX → Pi GPIO14 (pin 8, TXD)`、`GND ↔ pin 6 GND`，
电平 3.3 V 兼容；仍需独立给模块供电。Pi 5 Ubuntu 需启用 UART0（Raspberry Pi OS 用 `raspi-config`/`config.txt`
的 `enable_uart=1` + `dtoverlay=uart0`；Ubuntu 24.04 的启动配置走 `/boot/firmware` + U-Boot，按实际固件方式加
overlay，改完重启后用 `ls /dev/ttyAMA*` 确认）。没有把握就用 USB-TTL，不折腾。

## 4. 结合本项目可以怎么用

- **传感器遥测上云**：Pi 把 MPU-6050/MLX-90614 的 JSON 通过串口写进 Y100E，DTU 透传到云主机 TCP 端口，
  云上 Python 服务落库/转发；带宽需求极小（4 Hz 红外 + 100 Hz 姿态约几 KB/s）。
- **GNSS 定位上报**：按银尔达《定位》教程在平台配置定位任务/上报间隔，或通过模块输出的 NMEA（视固件/接线而定），
  在网页或服务器显示位置。
- **不建议**：拿它承载 Pi 的视频推流 / `frpc` 公网页面；串口 115200 上限约 92 kbps，且 DTU 固件不是网卡。

## 5. 排障速查

| 现象 | 处理 |
|---|---|
| NET LED 5 s 亮 5 s 灭 | SIM 不识别：断电重插、换卡、确认是 4G 卡且未欠费 |
| NET LED 100 ms 快闪 | 没注册网络：接好 4G 天线、换位置/换卡试，确认频段支持（B1/B3/B5/B8/B34/B38/B39/B40/B41） |
| 500 ms 慢闪 | 没连上服务器：核对 DTU 平台里 TCP 地址/端口、云安全组是否放行、参数是否已保存并重启拉取 |
| 串口无返回/乱码 | 波特率不是 115200、TX/RX 接反、没共地，或模块未开机（长按开机键） |
| 平台看不到设备 | IMEI 输错或未授权；分组型号与设备型号不一致 |
| GPS 灯不亮 | 室内收不到星，去室外/窗边，天线朝上，冷启动等 35 秒以上 |
