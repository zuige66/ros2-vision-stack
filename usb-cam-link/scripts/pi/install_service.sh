#!/usr/bin/env bash
# 在树莓派上把采集节点装成开机自启（用户级 systemd + linger）。
#
#   bash scripts/pi/install_service.sh
#
# 为什么用用户级 systemd 而不是 /etc/systemd/system：
# 不需要 sudo（树莓派的 sudo 要密码，脚本里没法免交互），
# 配合 loginctl enable-linger 也能做到"上电就起，不用登录"。
set -euo pipefail

PROJECT="${PROJECT:-$HOME/usb-cam-link}"
UNIT_DIR="$HOME/.config/systemd/user"
UNIT_NAME="usb-cam"

if [ ! -f "$PROJECT/scripts/pi/vision-cam.service.in" ]; then
    echo "找不到服务模板，确认 PROJECT 指向项目根目录：$PROJECT"
    exit 1
fi

if [ ! -f "$PROJECT/ros2_ws/install/setup.bash" ]; then
    echo "还没编译，先跑："
    echo "    cd $PROJECT/ros2_ws && source /opt/ros/humble/setup.bash && colcon build --cmake-args -DCMAKE_BUILD_TYPE=Release"
    exit 1
fi

if [ ! -e /dev/video0 ]; then
    echo "警告：当前没有 /dev/video0。服务会一直重启，先确认摄像头插好、cam_probe 能识别。"
fi

mkdir -p "$UNIT_DIR"
sed -e "s|@PROJECT@|$PROJECT|g" -e "s|@HOME@|$HOME|g" \
    "$PROJECT/scripts/pi/vision-cam.service.in" \
    > "$UNIT_DIR/$UNIT_NAME.service"

systemctl --user daemon-reload
systemctl --user enable "$UNIT_NAME"

# 首次启动允许失败（比如摄像头没插），只提示不中断脚本
if ! systemctl --user start "$UNIT_NAME"; then
    echo "服务启动失败，看日志：journalctl --user -u $UNIT_NAME -n 30 --no-pager"
fi

# linger：让用户服务在没人登录时也活着，否则重启后要等登录才出流
if command -v loginctl > /dev/null 2>&1; then
    sudo loginctl enable-linger "$USER" || \
        loginctl enable-linger "$USER" || \
        echo "提示：enable-linger 失败，开机自启会等登录后才生效"
fi

sleep 1
systemctl --user --no-pager status "$UNIT_NAME" || true

cat <<EOF

装好了。常用命令：
  systemctl --user restart usb-cam        重启
  systemctl --user stop usb-cam           停止（手动跑节点前必须停）
  journalctl --user -u usb-cam -f         看实时日志
  bash $PROJECT/scripts/pi/cam_ctl.sh status   一句话看状态
EOF
