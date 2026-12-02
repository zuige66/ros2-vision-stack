#!/usr/bin/env bash
# 只编译 cam_probe（不装 ROS 也能用）。
#
# 第一次接触 USB 摄像头时最该做的事是先确认设备能力，
# 但那时 ROS 往往还没装好。这个脚本用裸 g++ 把体检工具编出来，
# 依赖只有 libopencv? 不需要——cam_probe 只调 ioctl，不碰图像处理。
#
#   bash scripts/wsl/04_build_probe_only.sh
#   ./cam_probe            # 扫描 /dev/video0..9
set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../ros2_ws/src/usb_cam_link" && pwd)"
OUT="${OUT:-$HOME/cam_probe}"

if ! command -v g++ > /dev/null 2>&1; then
    echo "没有 g++：sudo apt install -y build-essential"
    exit 1
fi

echo "==> 编译 cam_probe -> $OUT"
g++ -O2 -std=c++17 -Wall -Wextra \
    "$SRC_DIR/src/probe_main.cpp" \
    "$SRC_DIR/src/v4l2_camera.cpp" \
    "$SRC_DIR/src/v4l2_controls.cpp" \
    -I"$SRC_DIR/include" \
    -o "$OUT"

echo "完成。跑一下："
echo "    $OUT"
