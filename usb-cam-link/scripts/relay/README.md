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
