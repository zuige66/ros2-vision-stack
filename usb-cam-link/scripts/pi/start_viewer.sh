#!/usr/bin/env bash
# 树莓派上手动前台启动网页节点（调试用）。
#
#   bash scripts/pi/start_viewer.sh
#   bash scripts/pi/start_viewer.sh -p model:=$HOME/yolov8n.pt
#   bash scripts/pi/start_viewer.sh -p port:=8080
#
# 装了自启服务（cam-viewer）时先停掉，否则 8000 端口被占：
#   systemctl --user stop cam-viewer
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
. "$HERE/env.sh"

if systemctl --user is-active --quiet cam-viewer 2> /dev/null; then
    echo "cam-viewer 服务正在运行，会占住端口。先停掉："
    echo "    systemctl --user stop cam-viewer"
    exit 1
fi

if [ ! -f "$WS_SETUP" ]; then
    echo "还没编译，先跑：bash $PROJECT/scripts/pi/build.sh"
    exit 1
fi

source_ros

# 采集与网页同机时 DDS 只走 lo：Wi-Fi 上零组播，延迟更稳。
# 要让上位机直连订阅（模式 A），这里 export ROS_LOCALHOST_ONLY=0。
export ROS_LOCALHOST_ONLY="${ROS_LOCALHOST_ONLY:-1}"

exec ros2 run cam_viewer viewer_node --ros-args \
    --params-file "$VIEWER_PARAMS" "$@"
