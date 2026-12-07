#!/usr/bin/env bash
# 树莓派上编译工作空间（Release，解引用优化对 Pi 的 CPU 有明显收益）。
#
#   bash scripts/pi/build.sh
#   bash scripts/pi/build.sh --packages-select cam_viewer    # 只重编网页包，2 秒
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
. "$HERE/env.sh"

if [ ! -d "$PROJECT/ros2_ws/src" ]; then
    echo "找不到源码目录：$PROJECT/ros2_ws/src"
    echo "确认 PROJECT 指向项目根目录（当前：$PROJECT）"
    exit 1
fi

source_ros

echo "ROS 发行版：$ROS_DISTRO_NAME（$ROS_SETUP）"
echo "工作空间：  $PROJECT/ros2_ws"

cd "$PROJECT/ros2_ws"
colcon build --symlink-install --cmake-args -DCMAKE_BUILD_TYPE=Release "$@"

echo
echo "编译完成。前台试跑：bash $PROJECT/scripts/pi/start_cam.sh"
echo "装成自启：      bash $PROJECT/scripts/pi/install_service.sh"
