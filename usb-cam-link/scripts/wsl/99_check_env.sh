#!/usr/bin/env bash
# 环境自检：把"跑不起来"的常见原因一次性查完，省得一条条试。
#
#   bash scripts/wsl/99_check_env.sh
set -uo pipefail

WORK="${WORK:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
FAIL=0

ok()   { echo "  [OK]   $1"; }
bad()  { echo "  [FAIL] $1"; FAIL=$((FAIL + 1)); }
warn() { echo "  [WARN] $1"; }
head_() { echo; echo "== $1 =="; }

head_ "系统"
if [ -f /etc/os-release ]; then
    # shellcheck disable=SC1091
    . /etc/os-release
    echo "  ${PRETTY_NAME}"
    if [ "${UBUNTU_CODENAME:-}" = "jammy" ]; then
        ok "Ubuntu 22.04 对应 ROS 2 Humble"
    else
        warn "不是 22.04，本项目按 Humble 写的，其他版本要换发行版名"
    fi
else
    bad "读不到 /etc/os-release，确认真的在 Linux 里"
fi

head_ "ROS 2"
if [ -f /opt/ros/humble/setup.bash ]; then
    ok "/opt/ros/humble 已安装"
    if command -v ros2 > /dev/null 2>&1; then
        ok "ros2 命令可用"
    else
        warn "ros2 不在 PATH，记得 source /opt/ros/humble/setup.bash"
    fi
else
    bad "没装 ROS 2 Humble：bash scripts/wsl/00_install_ros_humble.sh"
fi

if [ -f "$WORK/ros2_ws/install/setup.bash" ]; then
    ok "工作空间已编译：$WORK/ros2_ws/install"
else
    bad "工作空间未编译：bash scripts/wsl/01_sync_build.sh"
fi

head_ "Python 依赖"
if python3 -c "import cv2, numpy; print('  opencv', cv2.__version__, '| numpy', numpy.__version__)" 2> /dev/null; then
    ok "cv2 + numpy 可导入"
else
    bad "cv2/numpy 导入失败：sudo apt install -y python3-opencv python3-numpy"
fi

if python3 -c "import aiohttp; print('  aiohttp', aiohttp.__version__)" 2> /dev/null; then
    ok "aiohttp 可导入"
else
    bad "缺 aiohttp：sudo apt install -y python3-aiohttp"
fi

if python3 -c "import ultralytics" 2> /dev/null; then
    ok "ultralytics 已装（可启用检测）"
else
    warn "没装 ultralytics：纯预览不受影响，要检测再说"
fi

head_ "摄像头设备"
shopt -s nullglob
VIDEOS=(/dev/video*)
shopt -u nullglob

if [ ${#VIDEOS[@]} -eq 0 ]; then
    bad "没有任何 /dev/video*"
    echo "         WSL 里通常是 USB 还没直通：Windows 侧跑 scripts\\pc\\attach_camera.ps1"
    echo "         直通后若仍没有，进 WSL 看 dmesg | tail -30 有没有 uvcvideo"
else
    ok "发现 ${#VIDEOS[@]} 个节点：${VIDEOS[*]}"
    for d in "${VIDEOS[@]}"; do
        if [ -r "$d" ] && [ -w "$d" ]; then
            ok "  $d 可读写"
        else
            bad "  $d 权限不足：sudo usermod -aG video \$USER，然后重进 WSL"
        fi
    done
    if command -v v4l2-ctl > /dev/null 2>&1; then
        echo "  当前格式：$(v4l2-ctl -d "${VIDEOS[0]}" --get-fmt-video 2>/dev/null | tr '\n' ' ')"
    fi
fi

head_ "USB 总线"
if command -v lsusb > /dev/null 2>&1; then
    if lsusb 2> /dev/null | grep -qiE "cam|video|webcam"; then
        lsusb | grep -iE "cam|video|webcam" | sed 's/^/  /'
        ok "总线里能看到摄像头"
    else
        warn "lsusb 里没有明显的摄像头条目（设备名可能不含 cam 字样）"
        lsusb | sed 's/^/  /'
    fi
else
    warn "没装 lsusb：sudo apt install -y usbutils"
fi

head_ "结论"
if [ "$FAIL" -eq 0 ]; then
    echo "  没有阻断性问题。建议先跑体检："
    echo "    $WORK/ros2_ws/install/usb_cam_link/lib/usb_cam_link/cam_probe"
else
    echo "  有 $FAIL 项需要先处理，按上面的 [FAIL] 逐条来。"
fi

exit 0
