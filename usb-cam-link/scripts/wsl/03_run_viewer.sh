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

WORK="${WORK:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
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

# 打印实际生效的 DDS 设置。两个终端必须一致，不一致会互相看不见
# （一个只听 lo、一个走所有网卡），症状是"网页一直等待第一帧"，而两边都不报错。
# 注意 ROS 的 setup.bash 自己会把 ROS_LOCALHOST_ONLY 设成 0，
# 所以这里不再用 ${VAR:-1} 那种"默认值"——它永远拿不到 1，只会让人误会。
# 想只走 lo（Wi-Fi 上零组播）：两个终端都用 DDS_LOCAL=1 启动。
if [ -n "${DDS_LOCAL:-}" ]; then
    export ROS_LOCALHOST_ONLY="$DDS_LOCAL"
fi
echo "DDS: ROS_LOCALHOST_ONLY=${ROS_LOCALHOST_ONLY:-<未设置>}" \
     "ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-<未设置>}（两个终端要一致）"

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
