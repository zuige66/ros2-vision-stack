#!/usr/bin/env bash
# 安装/更新并启动用户级 systemd 服务 dtu-uplink（Pi 传感器 → Y100E → 4G → 公网）。
#
#   bash scripts/pi/install_dtu_uplink.sh
#   systemctl --user status dtu-uplink
#   journalctl --user -u dtu-uplink -f
#   systemctl --user stop dtu-uplink        # 手动前台测试前先停，避免抢串口
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOME_DIR="${HOME:?HOME 未设置}"
PY="$(command -v python3)"
if [ -z "${PY:-}" ]; then
    echo "找不到 python3" >&2
    exit 1
fi

if [ -d "$HOME_DIR/usb-cam-link/ros2_ws" ]; then
    PROJECT="$HOME_DIR/usb-cam-link"
else
    PROJECT="$HOME_DIR/ros2-vision-stack"
fi

if [ ! -f "$PROJECT/ros2_ws/install/cam_viewer/share/cam_viewer/config/viewer.yaml" ]; then
    echo "警告：$PROJECT/ros2_ws/install/.../viewer.yaml 不存在，uplink 将读不到 token" >&2
fi

# USB-TTL 读写权限：用户级 systemd 可能没继承后加的 dialout 组，用 udev 规则给 0666
if [ -f "$HERE/99-usb-ttl.rules" ] && sudo -n true 2> /dev/null; then
    sudo -n install -m 644 "$HERE/99-usb-ttl.rules" /etc/udev/rules.d/99-usb-ttl.rules
    sudo -n udevadm control --reload-rules
    sudo -n udevadm trigger --action=change /sys/class/tty/ttyUSB0 2> /dev/null || true
fi

UNIT_DIR="${XDG_CONFIG_HOME:-$HOME_DIR/.config}/systemd/user"
mkdir -p "$UNIT_DIR"
sed -e "s|@HOME@|$HOME_DIR|g" \
    -e "s|@PYTHON@|$PY|g" \
    -e "s|@PROJECT@|$PROJECT|g" \
    "$HERE/dtu-uplink.service.in" > "$UNIT_DIR/dtu-uplink.service"

if [ -z "${XDG_RUNTIME_DIR:-}" ] && [ -d "/run/user/$(id -u)" ]; then
    export XDG_RUNTIME_DIR="/run/user/$(id -u)"
fi
systemctl --user daemon-reload
systemctl --user enable --now dtu-uplink.service
echo "已安装并启动 dtu-uplink.service："
systemctl --user --no-pager --lines=0 status dtu-uplink.service || true
echo "查看日志：journalctl --user -u dtu-uplink -f"
