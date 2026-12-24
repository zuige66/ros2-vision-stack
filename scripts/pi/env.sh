#!/usr/bin/env bash
# 树莓派脚本的公共环境。只被 source，不单独执行。
#
# 为什么按实际装了的发行版探测，而不是写死 /opt/ros/humble：
#   Pi 4 走 Ubuntu 22.04 → ROS 2 Humble；
#   Pi 5 官方只支持 Ubuntu 24.04 → ROS 2 Jazzy（Humble 的 arm64 包在 jammy 之外不保证可用）。
#   同一套脚本要在两种机器上都能跑，路径就不能写死。
#
# 用法（在脚本里）：
#   . "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/env.sh"
#   source_ros        # 载入 ROS + 本工作空间，内部已处理 set -u 的坑

: "${PROJECT:=$HOME/ros2-vision-stack}"
export PROJECT

# 用户级 systemd 需要 XDG_RUNTIME_DIR；部分 ssh 会话不会自动带上，
# 缺了会报 "Failed to connect to bus: No medium found"，这里兜底补上。
if [ -z "${XDG_RUNTIME_DIR:-}" ] && [ -d "/run/user/$(id -u)" ]; then
    export XDG_RUNTIME_DIR="/run/user/$(id -u)"
fi

# sort -V 让多个发行版并存时挑版本号最大的那个；只有一个时结果不变。
ROS_SETUP="$(ls -d /opt/ros/*/setup.bash 2>/dev/null | sort -V | tail -1 || true)"
if [ -z "$ROS_SETUP" ]; then
    cat >&2 <<'EOF'
找不到 /opt/ros/*/setup.bash —— ROS 2 还没装。
  Ubuntu 22.04(Pi 4)：bash scripts/wsl/00_install_ros_humble.sh
  Ubuntu 24.04(Pi 5)：见 docs/树莓派部署.md 的 Jazzy 一节
EOF
    exit 1
fi
ROS_DISTRO_NAME="$(basename "$(dirname "$ROS_SETUP")")"

WS_SETUP="$PROJECT/ros2_ws/install/setup.bash"
CAM_PARAMS="$PROJECT/ros2_ws/install/usb_cam_link/share/usb_cam_link/config/cam.yaml"
VIEWER_PARAMS="$PROJECT/ros2_ws/install/cam_viewer/share/cam_viewer/config/viewer.yaml"

# ROS 的 setup.bash 内部有未加保护的变量引用（AMENT_TRACE_SETUP_FILES 等），
# 在开了 set -u 的脚本里直接 source 会报 "unbound variable" 并退出。
# 所以统一在这里包一层 set +u / set -u，调用方不用记这件事。
source_ros() {
    set +u
    # shellcheck disable=SC1090
    . "$ROS_SETUP"
    if [ -f "$WS_SETUP" ]; then
        # shellcheck disable=SC1090
        . "$WS_SETUP"
    fi
    set -u
}
