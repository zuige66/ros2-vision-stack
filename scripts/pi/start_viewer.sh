#!/usr/bin/env bash
# 树莓派上手动前台启动网页节点（调试用）。
#
#   bash scripts/pi/start_viewer.sh                 # 纯预览，不检测
#   bash scripts/pi/start_viewer.sh --yolo          # 开检测（用 ~/yolov8n.pt）
#   bash scripts/pi/start_viewer.sh --yolo -p imgsz:=416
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
# 和 vision-viewer.service 保持一致（服务里是 1），也才能看见由
# vision-cam.service 发布的画面——ROS 的 setup.bash 会把该变量设成 0，
# 不显式写就会和自启服务用的 DDS 口径不一致，表现是网页一直等待第一帧。
# 要让上位机直连订阅（模式 A），两边都用 DDS_LOCAL=0 启动。
export ROS_LOCALHOST_ONLY="${DDS_LOCAL:-1}"

# --yolo：等价于 -p model:=$HOME/yolov8n.pt。漏掉 -p model:= 时节点照常出画面、
# 网页照常能开，只有"点检测框没框"——这个坑太难自己发现，所以给个显式开关。
EXTRA=()
if [ "${1:-}" = "--yolo" ]; then
    shift
    MODEL="${MODEL:-$HOME/yolov8n.pt}"
    if [ ! -f "$MODEL" ]; then
        echo "找不到权重：$MODEL"
        echo "先下载：bash $PROJECT/scripts/fetch_model.sh"
        exit 1
    fi
    EXTRA=(-p "model:=$MODEL")
    echo "检测已开：$MODEL"
fi

exec ros2 run cam_viewer viewer_node --ros-args \
    --params-file "$VIEWER_PARAMS" "${EXTRA[@]+"${EXTRA[@]}"}" "$@"
