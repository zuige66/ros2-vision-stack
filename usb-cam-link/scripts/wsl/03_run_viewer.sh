#!/usr/bin/env bash
# 启动网页预览节点（前台，Ctrl-C 停）。
#
#   bash scripts/wsl/03_run_viewer.sh                 # 纯预览，不检测
#   bash scripts/wsl/03_run_viewer.sh --yolo          # 开检测（用 ~/yolov8n.pt）
#   bash scripts/wsl/03_run_viewer.sh --yolo -p imgsz:=416
#   bash scripts/wsl/03_run_viewer.sh -p port:=8080
#
# 起来之后浏览器打开 http://localhost:8000
set -euo pipefail

WORK="${WORK:-$HOME/usb-cam-link}"
PARAMS="$WORK/ros2_ws/install/cam_viewer/share/cam_viewer/config/viewer.yaml"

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

# --yolo：等价于 -p model:=$HOME/yolov8n.pt。加这个开关是因为漏掉 -p model:=
# 时，节点照常出画面、网页也照常能开，只有"点检测框没框"——太难自己发现。
EXTRA=()
if [ "${1:-}" = "--yolo" ]; then
    shift
    MODEL="${MODEL:-$HOME/yolov8n.pt}"
    if [ ! -f "$MODEL" ]; then
        echo "找不到权重：$MODEL"
        echo "先下载：bash $WORK/scripts/fetch_model.sh"
        exit 1
    fi
    EXTRA=(-p "model:=$MODEL")
    echo "检测已开：$MODEL"
fi

exec ros2 run cam_viewer viewer_node --ros-args \
    --params-file "$PARAMS" "${EXTRA[@]+"${EXTRA[@]}"}" "$@"
