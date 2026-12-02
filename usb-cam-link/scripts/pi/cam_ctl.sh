#!/usr/bin/env bash
# 树莓派上的采集服务控制：状态 / 启停 / 日志 / 设备体检。
#
#   bash scripts/pi/cam_ctl.sh status
#   bash scripts/pi/cam_ctl.sh start|stop|restart
#   bash scripts/pi/cam_ctl.sh log        # 跟日志（Ctrl-C 退出）
#   bash scripts/pi/cam_ctl.sh dev        # 看设备节点与体检结果
set -uo pipefail

PROJECT="${PROJECT:-$HOME/usb-cam-link}"
UNIT="usb-cam"
PROBE="$PROJECT/ros2_ws/install/usb_cam_link/lib/usb_cam_link/cam_probe"

case "${1:-status}" in
    status)
        echo "== 服务状态 =="
        systemctl --user is-active "$UNIT" 2> /dev/null | sed 's/^/  active: /'
        systemctl --user --no-pager status "$UNIT" 2> /dev/null | head -12 || true

        echo
        echo "== 设备节点 =="
        shopt -s nullglob
        nodes=(/dev/video*)
        shopt -u nullglob
        if [ ${#nodes[@]} -eq 0 ]; then
            echo "  没有 /dev/video*（摄像头没插好，或驱动没加载）"
        else
            ls -l "${nodes[@]}" | sed 's/^/  /'
        fi

        echo
        echo "== 话题 =="
        if command -v ros2 > /dev/null 2>&1; then
            # 只在当前 shell 有 ROS 环境时才有意义
            timeout 3 ros2 topic hz /image_raw/compressed 2> /dev/null | head -3 || \
                echo "  （当前 shell 没 source ROS，或节点还没出流）"
        else
            echo "  （当前 shell 没有 ros2 命令，先 source /opt/ros/humble/setup.bash）"
        fi
        ;;

    start)   systemctl --user start "$UNIT" && echo "已启动" ;;
    stop)    systemctl --user stop "$UNIT" && echo "已停止" ;;
    restart) systemctl --user restart "$UNIT" && echo "已重启" ;;
    log)     journalctl --user -u "$UNIT" -f ;;
    dev)
        ls -l /dev/video* 2> /dev/null || echo "没有 /dev/video*"
        if [ -x "$PROBE" ]; then
            echo
            "$PROBE" --brief
        else
            echo "还没编译 cam_probe：bash $PROJECT/scripts/pi/build.sh"
        fi
        ;;
    *)
        echo "用法：$0 [status|start|stop|restart|log|dev]"
        exit 1
        ;;
esac
