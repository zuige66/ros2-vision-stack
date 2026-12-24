# 银尔达 Y100E（Air780E）Cat.1 DTU：4G 转发传感器数据到公网

> 适用：手头有银尔达 **Y100E（Air780E 方案）4G Cat.1 DTU 通信/定位模块 + 测试底板 + SIM 卡**，
> 想用 **4G 把树莓派的传感器数据实时转发到公网服务器**。
>
> 依据：银尔达官方资料（`yinerda.yuque.com/yt1fh6/4gdtu`、`dtu.yinerda.com`）与合宙 Air780E 文档整理；
> 引脚/丝印以实际底板为准（YED-M-Test-C 等批次接口数量略有差异）。

## 0. 先回答：能不能 4G 转发信息到公网？

**能，而且这就是它最擅长的事。** 之前说“它不是 4G 网卡”，指的只是不能让树莓派借它像 Wi‑Fi 一样上网、
跑 `frpc`、传视频；**把传感器数据经 4G 发到公网服务器完全没问题**：

| 能力 | 说明 |
|---|---|
| **串口 ↔ 4G 透传** | 模块内跑 DTU 固件，把 TTL 串口收到的字节流原样发到配置好的公网 TCP/ UDP/ MQTT/HTTP 地址，**双向收发** |
| **传感器遥测** | 姿态/温度 JSON 每行约 300 字节，2 Hz 才 600 B/s；串口 115200（约 92 kbps）绰绰有余 |
| **公网查看** | 云主机接收端落盘 JSONL，并提供只读状态页，手机/电脑直接打开看最新数值 |
| **定位** | 模块带 GNSS（GPS+北斗），另有定位上报用法（见银尔达《定位》教程） |
| **不能做** | **不能当 4G 网卡**：没有 `wwan0/RNDIS`，不能给 Pi 提供上网出口；不能跑 `frpc`/视频推流（串口 92 kbps 也传不了视频） |
| **固件注意** | 银尔达说明 AT 版本与 DTU 版本硬件不同，**不能互刷**；不要刷 Air780E AT 固件 |

当前落地链路（2026-12-24 已在云主机和 Pi 上部署）：

```
Pi: MPU-6050 + MLX90614
      │ cam_viewer /ws/imu（本机）
      ▼
scripts/pi/dtu_uplink.py ──USB-TTL(/dev/ttyUSB0)──▶ Y100E ──4G──▶ 8.219.255.21:9000（TCP）
                                                                          │
                                            公网状态页 http://8.219.255.21:9001/ ◀── 接收端落盘
```

## 1. 硬件准备与接线

需要：SIM 卡（4G 流量卡/手机卡，开通数据）、4G 天线（**必须接**）、GPS 天线（可选）、
电源（测试底板 DC 座一般 5~12 V，推荐 12 V/1 A 以上、≥10 W）、**USB 转 TTL 模块**（CH340/CH340G/CP2102 都行，3.3 V 电平）、母对母杜邦线 3 根。

底板常见接口（按丝印核对）：

| 项目 | 接法/注意 |
|---|---|
| 电源 VIN/GND | 接底板 DC 5~12 V（推荐 12 V 1 A，功率 ≥10 W）；**USB 口一般只供信号，不带足射频供电** |
| SIM 卡 | 断电插卡，缺口方向按卡槽丝印，插到“咔”一声 |
| 4G 天线 | 接 IPEX/SMA 口，**开机前务必接好** |
| GPS 天线 | 接 GNSS IPEX 口，陶瓷有源天线放窗边/室外朝上（室内常定位不到） |
| 按键 | BOOT：下载模式；Reload：长按 7 秒恢复出厂；PWR/开机：长按 1.5 秒开关机（部分底板自动开机） |

> 模块核心板单独供电时工作电压 **3.3~4.2 V**（峰值 2 A），不要直连 5 V；带 DC 降压的底板可直接 5~12 V。
> 不要把 12 V 接到 Pi 的 3V3/5V 引脚。

### 1.1 USB-TTL 怎么接（重点）

底板排针找到 `TXD`、`RXD`、`GND`（有的标 `TX/RX/G`），**TX 与 RX 交叉**：

| Y100E 测试底板 | USB-TTL 模块（CH340） | 说明 |
|---|---|---|
| **TXD** | **RXD** | 模块发 → Pi 收 |
| **RXD** | **TXD** | Pi 发 → 模块收 |
| **GND** | **GND** | 必须共地 |
| VIN / 5V | **不要接** | 底板单独用 DC 电源供电；USB-TTL 的 VCC/3V3 悬空 |
| — | USB 插头 → **Pi 5 的 USB 口** | 识别为 `/dev/ttyUSB0` |

- **供电分开**：Y100E 底板接 DC 12 V（或 5 V 底板口），USB-TTL 只接 TX/RX/GND 三根信号线，**不要把 USB-TTL 的 VCC 并到底板电源**。
- 如果测试底板**自带 USB 调试口（内置 CH340）**，可以直接用底板 USB 口插 Pi，省掉三根杜邦线，效果一样（也是 `/dev/ttyUSB0`）；先看底板丝印。
- Pi 5 Ubuntu 24.04 内核已带 CH340 驱动（`ch341`），插上即识别，无需装驱动。

插好后在 Pi 上确认：

```bash
ls -l /dev/ttyUSB0                 # 出现即识别成功
dmesg | tail -5                    # 可见 ch341-uart converter now attached to ttyusb0
id | grep dialout                  # 2026-12-24 已把 ubuntu 加入 dialout 组
```

> `ubuntu` 已执行 `sudo usermod -aG dialout ubuntu`，**需要重新 SSH 登录一次**新组才生效；
> 没生效时打开串口会报 `Permission denied: '/dev/ttyUSB0'`。

### 1.2 LED 状态（快速判断）

| NET LED 现象 | 含义 |
|---|---|
| 亮 5 s / 灭 5 s | SIM 卡不识别（查卡方向/欠费/卡类型） |
| 100 ms 快速闪烁 | SIM 正常，但没注册上 4G（查天线/信号/APN/套餐） |
| 500 ms 慢闪 | 已注册 4G，但还没连上服务器（查 DTU 平台地址/端口/云安全组） |
| 1000 ms 慢闪（或常亮） | **已连上服务器，正常透传** |
| GPS 1PPS 灯 | 定位成功后 1 s 闪一次；室内不亮正常 |

## 2. 配置 Y100E（DTU 平台）+ 放行云主机端口

### 2.1 先放行阿里云安全组（必做，否则模块连不上）

云主机 `8.219.255.21` 当前安全组只放行了 `22/80/443/7000/18000`，**9000/9001 外网访问会超时**
（2026-12-24 实测）。在阿里云控制台操作一次即可：

1. 登录阿里云控制台 → **云服务器 ECS** → 实例（公网 IP `8.219.255.21`）→ **安全组** → **配置规则**；
2. **入方向** → **手动添加**：
   - 授权策略：**允许**
   - 协议类型：**自定义 TCP**
   - 端口范围：**`9000/9001`**（只开 `9000` 也可，那状态页 9001 就不通）
   - 授权对象：`0.0.0.0/0`（或填 `0.0.0.0/0` 允许 4G 模块接入）
   - 描述：`Y100E 4G DTU / 遥测状态页`
3. 保存后从本机验证：`curl -m 5 http://8.219.255.21:9001/healthz` 返回 `ok` 即放行成功。

> 说明：`9000` 是裸 TCP，**无鉴权**，只适合传传感器数值（不含敏感信息）；`9001` 是只读状态页，也无鉴权。
> 不想公开状态页时安全组只开 `9000` 即可。

### 2.2 在 DTU 配置平台写参数

1. 断网断电插好 SIM、接好 4G 天线，给底板接 DC 电源开机，确认 NET LED 进入慢闪/快闪状态；
2. 打开银尔达 **DTU 配置平台** `https://dtu.yinerda.com`：
   - 注册/登录 → 设备管理 → 添加设备（扫模块二维码或填 IMEI；提示“设备不存在”说明未授权，联系销售）
   - **创建分组**：分组里的“产品型号”必须与设备列表中的产品型号一致，再把设备分进分组
   - 分组/设备 → **参数配置**：
     - 串口参数：**115200 / 8 / N / 1**
     - 网络通道：**TCP**
     - 服务器地址：**`8.219.255.21`**，端口：**`9000`**
   - 保存参数 → **设备断电重启**，等 20~30 秒自动拉取参数
   - 平台显示设备在线、NET LED 1 s 慢闪 → 透传链路已建立

> 也可以用银尔达 YEDTestTools 看 IMEI/ICCID/信号（串口 115200 8N1），或直接跑
> `scripts/pi/dtu_probe.py`（见 §4.1，**DTU 固件串口命令是逗号分隔**：`config,get,imei\r\n`，
> 点号写法 `config.getimei` 不会报错但没有任何回显）。

## 3. 公网接收端（已部署：8.219.255.21）

代码 `scripts/relay/dtu_receiver.py`（纯标准库，Python 3.10 直接跑），已部署为系统服务：

| 项目 | 值 |
|---|---|
| 程序 | `/opt/y100e/dtu_receiver.py` |
| systemd | `/etc/systemd/system/y100e-receiver.service`（**active / enabled**，模板见 `scripts/relay/y100e-receiver.service`） |
| DTU 接入 | TCP **9000**（`0.0.0.0:9000`） |
| 状态页 | HTTP **9001**：`http://8.219.255.21:9001/`（手机/电脑直接看最新姿态/温度卡片） |
| 接口 | `/latest.json`（最新一帧+计数）、`/healthz`（存活） |
| 落盘 | `/opt/y100e/data/telemetry.jsonl`（每行 `{"ts","peer","data"}`，20 MB 轮转保留 5 份） |

查看日志与数据：

```bash
ssh root@8.219.255.21
journalctl -u y100e-receiver -f          # 实时看接入/数据行
tail -f /opt/y100e/data/telemetry.jsonl  # 落盘的 JSONL
systemctl status y100e-receiver
```

重新部署（改完仓库代码后）：

```bash
scp scripts/relay/dtu_receiver.py root@8.219.255.21:/opt/y100e/dtu_receiver.py
ssh root@8.219.255.21 'systemctl restart y100e-receiver'
```

### 3.1 状态页样式（2026-12-24 改版）

`http://8.219.255.21:9001/` 为**黑白灰**极简风（浅色 / 深色跟随系统），只保留 9 张数值卡片
（横滚、俯仰、航向、芯片温度、红外物体、红外环境、姿态采样 Hz、姿态有效、红外在线），
已去掉顶部统计小字和底部原始 JSON 区（需要原始数据直接调 `/latest.json`）。
`/latest.json` 的 `stats` 增加 `clients` 字段；断线时卡片区显示「连接中断，正在重试…」。
接收服务重启后 `count` 从 0 重新计数，Y100E 会在数秒内自动重连（约 2 Hz 恢复）。

### 3.2 链路本质与 4G 传画面的带宽边界

**链路方向**：Y100E 在运营商 4G 内网（SIM 为私网地址 + CGNAT），**由模块主动发起 TCP 出站连接**到
`8.219.255.21:9000`，不是基站或云主机反向连模块。基站只负责把空口承载接入运营商核心网，
之后经公网路由到云主机；云主机只需监听 9000（收数据）并开放安全组，9001 给浏览器看数据。
9000/9001 都没有鉴权，别传敏感信息。

**4G 直接传画面**：能传“低频抓拍”，不能照搬现在 Pi 上的实时视频网站。

| 链路 / 数据 | 速率（量级） | 说明 |
|---|---|---|
| Y100E 串口 115200 8N1 | ≈11.5 KB/s（92 kbps） | 硬上限，比 4G 空口更先卡住 |
| Cat.1（Air780E）空口 | 理论上行 5 Mbps，实测常见 1~3 Mbps | 受信号/基站负载影响 |
| 传感器 JSON @2 Hz | ≈0.6 KB/s | 占串口约 5% |
| 现有网页视频 720p MJPG 30 fps | ≈1.6 MB/s（13 Mbps） | 超 Cat.1 上行，也超串口 140 倍 |
| YOLO 检测模式 720p JPEG 10.4 fps | ≈520 KB/s（4.2 Mbps） | 超串口约 45 倍 |
| 320×240 JPEG q40 抓拍 | ≈10~15 KB/帧 | 115200 下 0.4~0.7 fps；460800 下约 2~3 fps |

- **方案 A（当前）**：4G 只传 JSON，网页看姿态/温度，最稳、延迟低、省流量。
- **方案 B（可扩展）**：同一条串口加“抓拍通道”（如 `IMG <len>\n` + JPEG 字节流 + `\n`，
  与 JSON 行交错），Pi 用 `/snapshot.jpg?box=1` 缩到 320×240 JPEG q40 每 2~3 s 发一张，
  接收端存 `/opt/y100e/data/latest.jpg`，9001 页面加图片框 + 姿态/温度卡片（相当于原网页精简版）。
  帧率约 0.3~0.5 fps，只能“看个大概”，还需同步把波特率提高到 460800 才有 2~3 fps。
- **方案 C（要原版实时画面）**：换 Cat.4 模组 / 4G 随身 WiFi / 5G CPE 让 Pi 正常上网再跑 `frpc`，
  或继续用 WiFi/网线；Y100E 的 Cat.1 + 串口 115200 做不到 10~30 fps。

## 4. 树莓派端发送（已装到 Pi）

脚本 `scripts/pi/dtu_uplink.py`：订阅本机 `cam_viewer` 的 `/ws/imu`（姿态 + MLX90614 红外快照），
按 `--hz`（默认 2 Hz）把每帧打包成一行 JSON 写进 `/dev/ttyUSB0`，Y100E 透传到公网。
令牌自动从 `viewer.yaml` 读取，不用手填。

```bash
# Pi 上（cam_viewer 需在运行：bash ~/usb-cam-link/scripts/pi/cam_ctl.sh status）

# 1) 不接硬件先干跑，确认能看到 JSON（Ctrl+C 结束；--count 2 发 2 行即退出）
python3 ~/usb-cam-link/scripts/pi/dtu_uplink.py --dry-run --count 2

# 2) USB-TTL 插上、Y100E 配好并连上服务器后，正式发
python3 ~/usb-cam-link/scripts/pi/dtu_uplink.py

# 3) 常用参数
python3 ~/usb-cam-link/scripts/pi/dtu_uplink.py --hz 4 --port /dev/ttyUSB0 --baud 115200
```

长期运行用用户级 systemd 服务（2026-12-24 已在 Pi 安装并运行）：

```bash
bash ~/usb-cam-link/scripts/pi/install_dtu_uplink.sh   # 安装/更新并 enable --now
systemctl --user status dtu-uplink                     # 状态
journalctl --user -u dtu-uplink -f                     # 日志
systemctl --user stop dtu-uplink                       # 手动前台测试前先停（避免抢串口）
```

脚本仅在 WS 有新数据（3 秒内）时才发，`cam-viewer` 停了不会重发旧帧。
USB-TTL 权限问题（用户级 systemd 没继承 `dialout`）由
`scripts/pi/99-usb-ttl.rules` 解决：CH340（`1a86:7523`）设备固定 `0666`，安装脚本自动装到
`/etc/udev/rules.d/`。

启动后会打印（`token` 已打码）：

```
[start] 上行 ws://127.0.0.1:8000/ws/imu?token=*** → /dev/ttyUSB0 @ 115200，2 Hz
[ws] 已连接 /ws/imu
[serial] 已打开 /dev/ttyUSB0 @ 115200
[stat] 已发 60 行，最近 338 字节/行
```

每行 JSON 含：`roll/pitch/yaw`、`gx/gy/gz`、`ax/ay/az`、`temp`、`hz`、`valid`、`ir_valid`、`ir_obj`、`ir_amb`、`seq` 等。
串口拔出/断线会自动重连（2 秒退避），不影响 `cam_viewer` 视频和其它服务。

**没有 Y100E 硬件时模拟整条链路**（`scripts/tools/dtu_sim.py` 用 pty 模拟“串口 ↔ TCP 透传”）：

```bash
python3 ~/usb-cam-link/scripts/tools/dtu_sim.py --peer 8.219.255.21:9000
# stdout 第一行会打印 pty 路径，例如 /dev/pts/7；另开终端：
python3 ~/usb-cam-link/scripts/pi/dtu_uplink.py --port /dev/pts/7 --hz 2 --count 5
```

### 4.1 模块体检（读 IMEI / ICCID / 信号 CSQ）

`scripts/pi/dtu_probe.py` 直接读模块状态，不用装 YEDTestTools：

```bash
systemctl --user stop dtu-uplink       # 先停常驻上行，避免 2 Hz 数据干扰命令
python3 ~/usb-cam-link/scripts/pi/dtu_probe.py
systemctl --user start dtu-uplink
```

2026-12-24 21:25 实测输出（当时无信号）：

```
imei        <- config,imei,ok,866965080255190
iccid       <- config,iccid,ok,898604781024C0139493
csq         <- config,csq,ok,99
firmwarever <- config,firmwarever,ok,YED_DTU3_1.1.21
apn         <- config,apn,ok,0,,,,0
```

21:40 复测已恢复信号，并增加读取网络通道实际配置（定位"灯闪但云端没数据"的关键）：

```
csq          <- config,csq,ok,23
ssta         <- config,ssta,ok,4          # 4=网络正常且已连上服务器
netstatus    <- config,netstatus,ok,1     # 通道1 已连接
netchaninfo  <- config,netchaninfo,ok,tcp,uart,0,1,hello,60,8.219.255.21,9000,0,0,0,0,0,0,0,0
```

- **CSQ 99 = 无信号/信号不可测**（0~31 正常，99 异常），APN `0,,,,0` 表示自动获取。
- 此时 NET 灯 100 ms 快闪的含义就是：SIM 可读（能读到 ICCID），但**注册不上 4G 网络**。
  按 §6「NET LED 快速闪烁」逐项查天线/位置/供电/卡状态；修好后 CSQ 会变成 20~31，
  NET 灯转 500 ms 慢闪（已注册、待连服务器）→ 1 s 慢闪（已连上服务器）。
- `netchaninfo` 里第 1 段是协议（`tcp`/`http`…），tcp 时依次为
  `串口,心跳开关,心跳类型,心跳数据,间隔,服务器地址,端口`。
- 模块已连上云端时跑 `dtu_probe.py`，串口发的 `config,get,...` 命令也会被透传到服务器，
  云端 `bad` 计数 +1（只记到 JSONL 的 `raw`，不影响 `latest` 和网页）。

### 4.2 串口直配通道（平台参数没下发时兜底）

排查时发现：模块 NET 灯 1 s 慢闪（已连上"服务器"）、`ssta=4`、`netstatus=1`，
但云端 `count` 一直不动。`netchaninfo` 显示通道 1 实际连的是**出厂默认测试地址**
`http://test.yinerda.com:1000`（HTTP）——说明在 `dtu.yinerda.com` 保存的分组参数
没有下发到模块（`paramsrc` 仍是 web 且拉到的还是旧参数）。

不用等平台，可直接通过 USB-TTL 串口改（`scripts/pi/dtu_config_tcp.py`）：

```bash
systemctl --user stop dtu-uplink
python3 ~/usb-cam-link/scripts/pi/dtu_config_tcp.py
# 等 25 秒（模块保存后自动重启、重新注册 4G 并连服务器）
python3 ~/usb-cam-link/scripts/pi/dtu_probe.py   # 应看到 ssta=4、netstatus=1、tcp 8.219.255.21:9000
systemctl --user start dtu-uplink
```

脚本等价于依次发（`\r\n` 结尾）：

```
config,set,paramsrc,1                                        # 参数源=串口，重启后不被平台旧参数覆盖
config,set,tcp,1,uart,0,1,hello,60,8.219.255.21,9000,0,0,0,0,0,0,0,0
config,set,dcache,1                                          # 新连接清缓存，断线重连不重发旧帧
config,set,save                                              # 保存并自动重启
```

- `tcp` 参数顺序：通道 ID、绑定串口、心跳开关(0 关)、心跳类型、心跳数据、间隔秒、
  服务器地址、端口、前置/后置/注册包各两段（0=不发）、IPv6(0)、SSL(0)。
- **心跳建议关**：DTU 心跳是无换行的裸字节，会粘在 JSON 行前（`hello{...}`）导致坏帧；
  Pi 端 2 Hz 上行本身就能保活。接收端 `dtu_receiver.py` 也已兼容这种前缀（从 `{` 重新解析）。
- `paramsrc=1` 后设备只认串口参数、不再自动拉平台参数；以后想改回平台管理，
  在平台保存参数后串口发 `config,set,paramsrc,2\r\n` + `config,set,save\r\n`。

> 2026-12-24 21:41 直配后验证：模块重启 20 余秒后 `ssta=4 / netstatus=1`，
> 云主机立刻收到来自 4G 运营商地址（`111.55.204.229` / `223.104.83.39`）的每帧 2 Hz JSON：
> `valid=true, roll=-0.01, pitch=0.56, yaw=76.67, ir_valid=true, ir_obj=22.93, ir_amb=23.41`，
> `bad=0`，公网 `http://8.219.255.21:9001/` 状态页数据正常。

## 5. 已做的验证（2026-12-24）

| 项目 | 结果 |
|---|---|
| 云主机接收端本机收发 | 通过：`nc`/socket 发 `{"hello":...}`，`/latest.json` 与 JSONL 落盘均正确 |
| Pi 发送端 → pty 模拟 DTU → 云主机接收端 | **通过**（经 SSH 隧道绕过安全组）：Pi 发 4 行/1224 字节，云端收到 `valid=true, ir_valid=true, ir_obj=22.01, ir_amb=22.53, hz=97.6, roll=0.03, pitch=-0.04` |
| 外网直连 `8.219.255.21:9000/9001` | **通过**（用户放行安全组 9000/9001 后复测）：公网 `curl :9001/healthz` 返回 `ok`，TCP 9000 发送 `{"hello":"security-group-open"}` 云端收到并落盘 |
| USB-TTL 识别 | **通过**：Pi 出现 `/dev/ttyUSB0`（CH340 `1a86:7523`）；用户级服务加入 `dialout` 后仍因用户级 systemd 未继承附加组报 EACCES，已加 udev 规则 `0666` 修复，`dtu-uplink.service` active 并打开串口 |
| Pi 持续发送（dtu-uplink 服务，2 Hz） | **已运行**：日志 `[serial] 已打开 /dev/ttyUSB0 @ 115200`；每帧含 `valid/ir_valid/ir_obj/ir_amb` 等 |
| Y100E 串口链路（USB-TTL） | **通过**：`dtu_probe.py` 读到 IMEI `866965080255190`、ICCID `898604781024C0139493`、固件 `YED_DTU3_1.1.21`、APN `0,,,,0`；说明供电/开机/TX-RX 接线正确 |
| 4G 注册 | **已通**（21:28 复测）：`CSQ=24`（良好），SIM/天线/位置已解决 |
| Y100E 实机 → 云端遥测 | **已通**（21:41）：定位到模块原先连默认 `http://test.yinerda.com:1000`；串口直配为 `tcp 8.219.255.21:9000`（关心跳、开 dcache、paramsrc=1）并保存重启后，云主机收到 4G 来源（`223.104.83.39`）2 Hz JSON，`bad=0`，公网 `http://8.219.255.21:9001/` 实时显示 `valid=true, roll/pitch/yaw, ir_valid=true, ir_obj≈22.9, ir_amb≈23.5` |

## 6. 排障速查

| 现象 | 处理 |
|---|---|
| 浏览器/`nc` 连 9000、9001 超时 | 阿里云安全组未放行：按 §2.1 加 TCP `9000/9001` 入方向规则 |
| 云端一直收不到数据，但 DTU 平台显示在线 | 看 NET LED：1 s 慢闪才表示连上服务器；500 ms 慢闪说明平台里地址/端口没配对，改完要**断电重启**拉参数；1 s 慢闪却没数据 → 先跑 `dtu_probe.py` 看 `netchaninfo` 是不是还连着默认 `test.yinerda.com`，是就按 §4.2 串口直配 |
| NET LED 5 s 亮 5 s 灭 | SIM 不识别：断电重插、确认 4G 卡未欠费 |
| NET LED 100 ms 快闪 | 没注册上 4G：接好 4G 天线、换位置/换卡，确认频段（B1/B3/B5/B8/B34/B38/B39/B40/B41） |
| `/dev/ttyUSB0` 不存在 | USB-TTL 没插好/插错口；`dmesg \| tail` 看是否识别出 `ch341`；底板自带 USB 口的话确认是否插在 Pi 上 |
| 打开串口报 `Permission denied` | 先看 `id \| grep dialout`；用户级服务没继承附加组时按 §4 装 `scripts/pi/99-usb-ttl.rules`（CH340 0666）并 `sudo udevadm control --reload-rules && sudo udevadm trigger --action=change /sys/class/tty/ttyUSB0` |
| 云端一直收不到数据 | 先跑 §4.1 `dtu_probe.py` 看 CSQ/IMEI，再核对模块供电、天线、SIM、平台参数与设备在线状态；`journalctl --user -u dtu-uplink -n 20` 看串口是否已打开 |
| NET LED 100 ms 快速闪烁 / CSQ=99 | **SIM 能读到但注册不上 4G**（银尔达官方定义）：① 4G 天线必须接在 4G/LTE 口并拧紧/扣紧（别接到 GNSS 口），靠窗或室外再试；② 用独立 DC 5~12 V 供电（≥10 W，推荐 12 V/1 A；USB-TTL/电脑 USB 口功率不足会注册失败）；③ SIM 是否激活/有流量/欠费/过期/机卡绑定，银尔达物联网卡把 ICCID 给销售查，定向卡需把 `dtu.yinerda.com` 加白名单；④ 换一张确认能上网的 4G 手机卡对比；⑤ 长按 Reload 7 秒恢复出厂（原参数会丢，需重新配平台） |
| 串口有数据但云端没反应 | 核对模块 TX/RX 是否交叉、GND 是否共地、串口参数 115200 8N1、DTU 平台服务器 `8.219.255.21:9000` |
| 串口有返回但乱码 | 波特率不一致，或 TX/RX 接反 |
| 平台看不到设备 | IMEI 输错或未授权；分组产品型号与设备型号不一致 |
| GPS 灯不亮 | 室内收不到星，去室外/窗边、天线朝上，冷启动等 35 秒以上 |
