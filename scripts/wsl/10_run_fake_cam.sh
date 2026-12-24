#!/usr/bin/env bash
# 合成帧源：没有摄像头、或 WSL 上 usbip 把画面弄坏时，用它验证 ROS 2 → 网页。
#
#   bash scripts/wsl/10_run_fake_cam.sh
#   bash scripts/wsl/10_run_fake_cam.sh --size 640x480 --fps 15
#   bash scripts/wsl/10_run_fake_cam.sh --image ~/ros2-vision-stack/_frames/usbcam_frame_0.jpg
#
# 它只依赖 /opt/ros/humble 和 python3-opencv，**不需要先编译工作空间**——
# 所以它是"ROS 装完就能验链路"的最短路径。
#
# 注意：不要和 02_run_cam.sh 同时跑。同一个话题两个发布者，画面会来回跳。
set -euo pipefail

WORK="${WORK:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
PY="${WORK}/scripts/tests/fake_cam.py"

if [ ! -f "$PY" ]; then
    echo "找不到 $PY —— 先把源码同步过去：bash scripts/wsl/01_sync_build.sh"
    exit 1
fi
if [ ! -f /opt/ros/humble/setup.bash ]; then
    echo "还没装 ROS 2 Humble：bash scripts/wsl/00_install_ros_humble.sh"
    exit 1
fi

# ROS 的 setup.bash 内部有未加保护的变量引用（AMENT_TRACE_SETUP_FILES 等），
# 在 set -u 下会报 "unbound variable" 并终止。临时关掉 nounset。
set +u
# shellcheck disable=SC1091
source /opt/ros/humble/setup.bash
set -u

# WSL 的 mirrored 网络模式下 lo 组播常不通，两端都设这个才互相发现。
# 只设一端会出现"单向发现"：订阅端看得见发布端，发布端看不见订阅端，
# 表面一切正常但一帧数据都不传。这是最坑的一种。
if [ -z "${ROS_LOCALHOST_ONLY:-}" ]; then
    echo "提示：已为本次运行设置 ROS_LOCALHOST_ONLY=1（WSL 下必须和 cam_viewer 一致）"
    export ROS_LOCALHOST_ONLY=1
fi

exec "${PYTHON:-/usr/bin/python3}" "$PY" "$@"
