#!/usr/bin/env bash
# 在树莓派上把「采集 + 网页」两个节点装成开机自启（用户级 systemd + linger）。
#
#   bash scripts/pi/install_service.sh                 # 两个都装：局域网浏览器直接看（模式 B）
#   bash scripts/pi/install_service.sh --no-viewer     # 只装采集：网页跑在上位机（模式 A）
#   bash scripts/pi/install_service.sh --dds-lan       # 允许上位机直连 ROS 订阅（调试用）
#
# 为什么用用户级 systemd 而不是 /etc/systemd/system：
# 不需要 sudo（树莓派的 sudo 要密码，脚本里没法免交互），
# 配合 loginctl enable-linger 也能做到"上电就起，不用登录"。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
. "$HERE/env.sh"

UNIT_DIR="$HOME/.config/systemd/user"
INSTALL_VIEWER=1
# 1 = DDS 只走 lo。采集与网页同机时这是最优解：Wi-Fi 上零组播。
LOCALHOST_ONLY=1

while [ $# -gt 0 ]; do
    case "$1" in
        --no-viewer) INSTALL_VIEWER=0; shift ;;
        --dds-lan)   LOCALHOST_ONLY=0; shift ;;
        -h|--help)   sed -n '2,10p' "$0"; exit 0 ;;
        *) echo "未知参数：$1"; exit 1 ;;
    esac
done

if [ ! -f "$HERE/vision-cam.service.in" ]; then
    echo "找不到服务模板，确认 PROJECT 指向项目根目录：$PROJECT"
    exit 1
fi

if [ ! -f "$WS_SETUP" ]; then
    echo "还没编译，先跑：bash $PROJECT/scripts/pi/build.sh"
    exit 1
fi

if [ ! -e /dev/video0 ]; then
    echo "警告：当前没有 /dev/video0。服务会一直重启，先确认摄像头插好、cam_probe 能识别。"
fi

# 模板里的占位符统一在这里替换，两个单元用同一套规则。
render_unit() {
    local src="$1" dst="$2"
    sed -e "s|@PROJECT@|$PROJECT|g" \
        -e "s|@HOME@|$HOME|g" \
        -e "s|@ROS_SETUP@|$ROS_SETUP|g" \
        -e "s|@ROS_LOCALHOST_ONLY@|$LOCALHOST_ONLY|g" \
        "$src" > "$dst"
}

mkdir -p "$UNIT_DIR"
render_unit "$HERE/vision-cam.service.in" "$UNIT_DIR/usb-cam.service"

UNITS=(usb-cam)
if [ "$INSTALL_VIEWER" -eq 1 ]; then
    render_unit "$HERE/vision-viewer.service.in" "$UNIT_DIR/cam-viewer.service"
    UNITS+=(cam-viewer)
fi

systemctl --user daemon-reload
systemctl --user enable "${UNITS[@]}"

# 首次启动允许失败（比如摄像头没插），只提示不中断脚本
for unit in "${UNITS[@]}"; do
    if ! systemctl --user restart "$unit"; then
        echo "$unit 启动失败，看日志：journalctl --user -u $unit -n 30 --no-pager"
    fi
done

# linger：让用户服务在没人登录时也活着，否则重启后要等登录才出流
if command -v loginctl > /dev/null 2>&1; then
    sudo loginctl enable-linger "$USER" 2> /dev/null || \
        loginctl enable-linger "$USER" 2> /dev/null || \
        echo "提示：enable-linger 失败，开机自启会等登录后才生效"
fi

sleep 2
for unit in "${UNITS[@]}"; do
    systemctl --user --no-pager status "$unit" | head -5 || true
    echo
done

if [ "$INSTALL_VIEWER" -eq 1 ]; then
    echo "== 局域网访问地址 =="
    bash "$HERE/net_info.sh" || true
fi

cat <<EOF

装好了（ROS：$ROS_DISTRO_NAME，DDS 仅本机：$LOCALHOST_ONLY）。常用命令：
  bash $PROJECT/scripts/pi/cam_ctl.sh status         两个服务的状态
  bash $PROJECT/scripts/pi/cam_ctl.sh restart        重启两个
  bash $PROJECT/scripts/pi/cam_ctl.sh log cam-viewer 看网页节点日志
EOF
