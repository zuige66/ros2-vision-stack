#!/usr/bin/env bash
# 树莓派上编译工作空间（Release，解引用优化对 Pi 的 CPU 有明显收益）。
#
#   bash scripts/pi/build.sh
set -euo pipefail

PROJECT="${PROJECT:-$HOME/usb-cam-link}"

# ROS 的 setup.bash 内部有未加保护的变量引用（AMENT_TRACE_SETUP_FILES 等），
# 在 set -u 下会报 "unbound variable" 并终止。临时关掉 nounset。
set +u
# shellcheck disable=SC1091
source /opt/ros/humble/setup.bash
set -u

cd "$PROJECT/ros2_ws"
colcon build --symlink-install --cmake-args -DCMAKE_BUILD_TYPE=Release

echo
echo "编译完成。启动：bash $PROJECT/scripts/pi/start_cam.sh"
echo "装成自启：bash $PROJECT/scripts/pi/install_service.sh"
