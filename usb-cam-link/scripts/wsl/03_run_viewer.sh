#!/usr/bin/env bash
# 启动网页预览节点（前台，Ctrl-C 停）。
#
#   bash scripts/wsl/03_run_viewer.sh
#   bash scripts/wsl/03_run_viewer.sh -p model:=$HOME/yolov8n.pt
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

exec ros2 run cam_viewer viewer_node --ros-args \
    --params-file "$PARAMS" "$@"
