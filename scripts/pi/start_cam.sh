#!/usr/bin/env bash
# 树莓派上手动前台启动采集节点（调试用）。
#
# 已经在跑 systemd 服务时，摄像头会被占用，必须先：
#   systemctl --user stop usb-cam
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
. "$HERE/env.sh"

if systemctl --user is-active --quiet usb-cam 2> /dev/null; then
    echo "usb-cam 服务正在运行，会占住摄像头。先停掉："
    echo "    systemctl --user stop usb-cam"
    exit 1
fi

# 先判编译产物，再 source。顺序反过来会先撞 ROS 的报错，看不到这句人话。
if [ ! -f "$WS_SETUP" ]; then
    echo "还没编译，先跑：bash $PROJECT/scripts/pi/build.sh"
    exit 1
fi

source_ros

# 必须和 arm 服务一致：vision-cam.service 里写的是 ROS_LOCALHOST_ONLY=1，
# 而 ROS 的 setup.bash 自己会把它设成 0，所以这里显式钉成 1。
# 否则"服务跑采集 + 手动跑网页"会互相看不见（网页一直等待第一帧）。
# 跨机订阅（模式 A）时两边都用 DDS_LOCAL=0 启动。
export ROS_LOCALHOST_ONLY="${DDS_LOCAL:-1}"

exec ros2 run usb_cam_link usb_cam_node --ros-args \
    --params-file "$CAM_PARAMS" "$@"
