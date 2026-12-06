# relay —— 云端中转配置

两条路线各一份配置，**按阶段选用，不要同时上**。

## 阶段 1：frp 反代（今天就能跑，0 行代码）

服务器：`frps.toml`　设备：`frpc.toml`

```bash
# 服务器
wget https://github.com/fatedier/frp/releases/latest/download/frp_<ver>_linux_amd64.tar.gz
tar xf frp_*.tar.gz && cd frp_*/
./frps -c /path/to/frps.toml

# 设备
./frpc -c /path/to/frpc.toml
```

家属手机打开 `http://<服务器IP>:18000/?token=xxx`。

- 保留现有 MJPG over WebSocket 链路，延迟 300~500 ms
- **前提**：服务器出网带宽 ≥ 2 Mbps，设备侧码率压到 640×480@15（约 1.7 Mbps）
- 缺点：MJPG 码率高、无自适应，弱网体验差

## 阶段 2：MediaMTX + WebRTC（实时视频的主方案）

服务器：`mediamtx.yml`　设备：ffmpeg 推 SRT

```bash
# 服务器（单二进制）
wget https://github.com/bluenviron/mediamtx/releases/latest/download/mediamtx_<ver>_linux_amd64.tar.gz
tar xf mediamtx_*.tar.gz && ./mediamtx mediamtx.yml

# 设备（树莓派 5 硬编；无硬编时改 libx264 -preset ultrafast）
ffmpeg -f v4l2 -input_format mjpeg -video_size 1280x720 -framerate 30 -i /dev/video0 \
  -c:v h264_v4l2m2m -b:v 1500k -g 30 -bf 0 \
  -f mpegts "srt://<服务器IP>:8890?streamid=publish:cam"
```

家属手机（WebView）打开 `http://<服务器IP>:8889/cam`。

- 延迟 200~500 ms，1.5 Mbps 出 720p，WebRTC 自带拥塞控制与抖动缓冲
- 服务器**只转发不转码**，常驻内存 30~50 MB
- 走 SRT（UDP）抗 4G 丢包，比 RTSP over TCP 稳
- 注意 `webrtcAdditionalHosts` 必须填真实公网 IP，否则手机拿不到候选地址

## 不要做的事

| 做法 | 后果 |
|---|---|
| 服务器上跑 ffmpeg 转码 | 2 GB 机器 CPU 打满，一两路就崩 |
| 服务器录像 | 磁盘小，几天就满，写满后服务直接挂 |
| 把 WebRTC 塞进 frp TCP 隧道 | 媒体走 UDP，隧道转发不了，只能走 TCP 候选，延迟明显变差 |
| 不做鉴权就暴露端口 | 等于把轮椅画面公开到公网 |

---

## 实际部署记录（2026-12-06，阶段 1 已跑通）

### 服务器（阿里云 8.219.255.21，Ubuntu 22.04）

| 项 | 值 |
|---|---|
| 版本 | frps **v0.72.0**，`/usr/local/bin/frps` |
| 配置 | `/etc/frp/frps.toml`（`bindPort=7000`，`allowPorts=18000-18010`，token 鉴权） |
| 服务 | `systemctl status frps` → active，`Restart=always`，常驻 **16.8 MB** |
| 安全组 | 入方向放行 **TCP 7000、18000**（源 0.0.0.0/0） |
| 兼容 | 机器上 80/443 被 quant-trading 容器占用，frp 不碰这两端口；可用内存仅约 250 MB，够用但**不要再叠转码** |

### 设备（zuige@192.168.1.104 / zuige-ubuntu / x86_64）

| 项 | 值 |
|---|---|
| 二进制 | `~/bin/frpc`（v0.72.0） |
| 配置 | `~/.config/frp/frpc.toml`（`8000 → 18000`） |
| 服务 | `systemctl --user status frpc` → active；`enabled` |
| 日志 | `journalctl --user -u frpc -n 50` |

> **`linger` 目前是 `no`**：用户级服务要开机自启，需执行一次
> `sudo loginctl enable-linger zuige`，否则重启后要等用户登录才会拉起。

### 验证结果

| 检查 | 结果 |
|---|---|
| 公网 `/health` | `200`，`fps 30`，`detector true` |
| 公网 `/?token=...` | `200`，页面 38 KB |
| 公网 `/`（不带 token） | `401` |
| 手机 WebView（经公网） | 出画面，15 fps / **5.7 Mbps** / 检测框正常 |
| 断网恢复 | 手机关掉 Wi-Fi 约 40 秒再打开，**无人工操作自动恢复画面** |

### 运维要点（踩过）

1. **改 `viewer.yaml` 后必须重建**：`install/` 下的配置是构建时从源码拷进 `build/` 的拷贝，
   只改源码不 `colcon build --packages-select cam_viewer` 不生效。
2. **重启 viewer 要等端口真正释放**：`pkill` 后立刻启动会撞「8000 已被占用」并退出，
   建议 `pkill` → `ss -ltn | grep 8000` 为空 → 再启动。
3. **viewer 与采集节点的 `ROS_LOCALHOST_ONLY` 必须一致**：本次两边都用 `DDS_LOCAL=0`。
4. **跨公网后 HUD 的「端到端」不可信**：两端未对时，显示的 0.7 ms 是假数，看「渲染 fps / 码率 / 服务端丢弃」更实在。
5. token 是生产凭据：只存在两台机器的配置文件里，**不要提交进仓库**，仓库模板保持 `CHANGE_ME`。

### 遗留项

- 采集/网页目前跑在 `systemd --user` 的**临时单元**（`camnode` / `camviewer`，`--collect`），
  重启后不会自动回来。要长期稳定，用 `scripts/pi/install_service.sh` 落成正式 unit，并开启 linger。
- 码率仍在 5~6 Mbps（MJPG 720p）：公网带宽够，但 4G 流量约 **2.3 GB/小时**。
  降码率：`bash scripts/pi/start_cam.sh -p width:=640 -p height:=480 -p fps:=15.0`（约 1.7 Mbps）。

