#!/usr/bin/env bash
# 启动采集节点（前台，Ctrl-C 停）。
#
#   bash scripts/wsl/02_run_cam.sh
#   bash scripts/wsl/02_run_cam.sh -p device:=/dev/video2
#   bash scripts/wsl/02_run_cam.sh -p fourcc:=YUYV -p width:=640 -p height:=480
set -euo pipefail

WORK="${WORK:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
PARAMS="$WORK/ros2_ws/install/usb_cam_link/share/usb_cam_link/config/cam.yaml"

# 先判编译产物，再 source。顺序反过来会先撞 ROS 的报错，看不到这句人话。
if [ ! -f "$WORK/ros2_ws/install/setup.bash" ]; then
    echo "还没编译。先跑：bash $WORK/scripts/wsl/01_sync_build.sh"
    exit 1
fi

# ROS 的 setup.bash 内部有未加保护的变量引用（AMENT_TRACE_SETUP_FILES 等），
# 在 set -u 下会报 "unbound variable" 并终止。临时关掉 nounset。
set +u
# shellcheck disable=SC1091
source /opt/ros/humble/setup.bash
# shellcheck disable=SC1091
source "$WORK/ros2_ws/install/setup.bash"
set -u

if [ ! -e /dev/video0 ]; then
    echo "警告：/dev/video0 不存在。"
    echo "  WSL 里要先把 USB 直通进来：Windows 侧跑 scripts\\pc\\attach_camera.ps1"
    echo "  然后确认：ls -l /dev/video* && lsusb"
fi

# 打印实际生效的 DDS 设置。采集和网页两个终端必须一致，不一致会互相看不见，
# 症状是"网页一直等待第一帧"，而两边都不报错。
# 想只走 lo（Wi-Fi 上零组播）：两个终端都用 DDS_LOCAL=1 启动。
if [ -n "${DDS_LOCAL:-}" ]; then
    export ROS_LOCALHOST_ONLY="$DDS_LOCAL"
fi
echo "DDS: ROS_LOCALHOST_ONLY=${ROS_LOCALHOST_ONLY:-<未设置>}" \
     "ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-<未设置>}（两个终端要一致）"

# 启动前确认设备没被别的采集进程占着。UVC 同一时刻只能有一个采集者：
# 上一次没退干净（终端直接关掉、Ctrl-C 没传到 exec 出去的进程、ssh 断线）时，
# 新进程会以 "Device or resource busy"（S_FMT/S_INPUT 都可能）进等待循环，
# 日志长得像"摄像头没插"，等 60 秒也只有一行 metadata 节点的报错，很难看出真相。
DEVICE_PATH=/dev/video0
for a in "$@"; do
    case "$a" in
        device:=*) DEVICE_PATH="${a#device:=}" ;;
    esac
done
if command -v fuser >/dev/null 2>&1 && [ -e "$DEVICE_PATH" ] \
   && fuser "$DEVICE_PATH" >/dev/null 2>&1; then
    echo "警告：$DEVICE_PATH 已被别的进程占用，现在启动必然失败："
    fuser -v "$DEVICE_PATH" 2>&1 | sed 's/^/  /'
    echo "  先停掉上面的采集进程：pkill -f usb_cam_node"
    echo "  确认已释放：fuser -v $DEVICE_PATH   # 输出为空才算干净"
    exit 1
fi

exec ros2 run usb_cam_link usb_cam_node --ros-args \
    --params-file "$PARAMS" "$@"
