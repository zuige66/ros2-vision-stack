#!/usr/bin/env bash
# 树莓派上的服务控制：状态 / 启停 / 日志 / 设备体检 / 局域网地址。
#
#   bash scripts/pi/cam_ctl.sh status              # 两个服务 + 设备 + 话题 + 端口
#   bash scripts/pi/cam_ctl.sh start|stop|restart  # 两个服务一起
#   bash scripts/pi/cam_ctl.sh stopall|startall    # 连公网转发的 frpc 一起停/起（停机降温用 stopall）
#   bash scripts/pi/cam_ctl.sh restart cam-viewer  # 只动一个（usb-cam / cam-viewer）
#   bash scripts/pi/cam_ctl.sh log [cam-viewer]    # 跟日志（Ctrl-C 退出）
#   bash scripts/pi/cam_ctl.sh dev                 # 设备节点 + cam_probe 体检
#   bash scripts/pi/cam_ctl.sh url                 # 局域网能用的访问地址
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# 用户级 systemd 需要 XDG_RUNTIME_DIR；部分 ssh 会话不会自动带上，兜底补上。
# 刚开机偶尔 user@UID.service 还没拉起（/run/user/UID 不存在），这里顺手启动。
UID_NOW="$(id -u)"
if [ -z "${XDG_RUNTIME_DIR:-}" ]; then
    if [ ! -d "/run/user/$UID_NOW" ]; then
        sudo -n systemctl start "user@${UID_NOW}.service" > /dev/null 2>&1 || true
    fi
    if [ -d "/run/user/$UID_NOW" ]; then
        export XDG_RUNTIME_DIR="/run/user/$UID_NOW"
    fi
fi
# 兼容两种部署目录：Pi 上的 usb-cam-link 软链（当前部署），或拍平后的 ros2-vision-stack
if [ -z "${PROJECT:-}" ]; then
    if [ -d "$HOME/usb-cam-link/ros2_ws" ]; then
        PROJECT="$HOME/usb-cam-link"
    else
        PROJECT="$HOME/ros2-vision-stack"
    fi
fi
PROBE="$PROJECT/ros2_ws/install/usb_cam_link/lib/usb_cam_link/cam_probe"
UNITS=(usb-cam cam-viewer)

# 只对指定单元执行，没指定就两个都动
each_unit() {
    local action="$1" only="${2:-}"
    local list=("${UNITS[@]}")
    if [ -n "$only" ]; then
        list=("$only")
    fi
    local unit
    for unit in "${list[@]}"; do
        if systemctl --user "$action" "$unit"; then
            echo "  $unit: $action 完成"
        else
            echo "  $unit: $action 失败（journalctl --user -u $unit -n 30）"
        fi
    done
}

case "${1:-status}" in
    status)
        echo "== 服务状态 =="
        for unit in "${UNITS[@]}"; do
            state="$(systemctl --user is-active "$unit" 2> /dev/null || true)"
            printf '  %-12s %s\n' "$unit" "${state:-未安装}"
        done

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
        echo "== 网页端口 =="
        if ss -ltn 2> /dev/null | grep -q ':8000 '; then
            echo "  8000 在监听"
            curl -s --max-time 2 http://127.0.0.1:8000/health || echo "  （/health 无响应）"
            echo
        else
            echo "  8000 没有监听（cam-viewer 没起来，或改过端口）"
        fi

        echo
        echo "== 话题 =="
        if command -v ros2 > /dev/null 2>&1; then
            # 只在当前 shell 有 ROS 环境时才有意义
            timeout 3 ros2 topic hz /image_raw/compressed 2> /dev/null | head -3 || \
                echo "  （当前 shell 没 source ROS，或节点还没出流）"
        else
            echo "  （当前 shell 没有 ros2 命令，先 source /opt/ros/*/setup.bash）"
        fi
        ;;

    start)   each_unit start "${2:-}" ;;
    stop)    each_unit stop "${2:-}" ;;
    restart) each_unit restart "${2:-}" ;;

    # 全停/全起：额外带上公网转发 frpc，彻底停机降温用
    stopall)
        each_unit stop usb-cam
        each_unit stop cam-viewer
        each_unit stop frpc
        ;;
    startall)
        each_unit start frpc
        each_unit start usb-cam
        each_unit start cam-viewer
        ;;

    log)     journalctl --user -u "${2:-usb-cam}" -f ;;

    dev)
        ls -l /dev/video* 2> /dev/null || echo "没有 /dev/video*"
        if [ -x "$PROBE" ]; then
            echo
            "$PROBE" --brief
        else
            echo "还没编译 cam_probe：bash $PROJECT/scripts/pi/build.sh"
        fi
        ;;

    url)     exec bash "$HERE/net_info.sh" ;;

    *)
        echo "用法：$0 [status|start|stop|restart|startall|stopall|log|dev|url] [单元名]"
        echo "  单元名：usb-cam（采集）/ cam-viewer（网页），省略则两个都动"
        echo "  stopall / startall：连公网转发 frpc 一起停/起（停机降温用）"
        exit 1
        ;;
esac
