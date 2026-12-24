#!/usr/bin/env bash
# 设备端：摄像头 -> H.264/MPEG-TS -> SRT 推到 MediaMTX。
# 和 cam_viewer 那条 MJPG over WebSocket 是**两条平行的路**，别同时用来抢摄像头。
#
#   bash push_h264.sh 'srt://1.2.3.4:8890?streamid=publish:cam'
#   SIZE=640x480 FPS=15 BITRATE=800k bash push_h264.sh 'srt://...'
#
# 有 h264_v4l2m2m（树莓派 5 / 大部分 ARM 板）自动走硬编，省电省 CPU；
# 没有就退到 libx264，x86 上也能跑，只是功耗高。
set -euo pipefail

url="${1:-}"
if [ -z "$url" ]; then
    echo "用法：bash push_h264.sh 'srt://<服务器IP>:8890?streamid=publish:cam'"
    exit 1
fi

DEV="${DEV:-/dev/video0}"
SIZE="${SIZE:-1280x720}"
FPS="${FPS:-30}"
BITRATE="${BITRATE:-1500k}"

command -v ffmpeg >/dev/null || { echo "没有 ffmpeg：sudo apt install -y ffmpeg"; exit 1; }

if ffmpeg -hide_banner -encoders 2>/dev/null | grep -q h264_v4l2m2m; then
    ENC=h264_v4l2m2m
    echo "==> 硬件编码 h264_v4l2m2m"
else
    ENC=libx264
    echo "==> 没有硬编，退到 libx264（风扇会响，功耗上去了）"
fi

# -g 设成 1 秒一个 I 帧：WebRTC 观众进场最多等 1 秒就有画面。
# -bf 0 关掉 B 帧：硬件编码器普遍不支持，且会增加延迟。
exec ffmpeg -hide_banner -loglevel warning \
    -f v4l2 -input_format mjpeg -video_size "$SIZE" -framerate "$FPS" -i "$DEV" \
    -c:v "$ENC" -b:v "$BITRATE" -g "$FPS" -bf 0 -pix_fmt yuv420p \
    -f mpegts "$url"
