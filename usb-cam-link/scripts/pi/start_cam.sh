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

exec ros2 run usb_cam_link usb_cam_node --ros-args \
    --params-file "$CAM_PARAMS" "$@"
