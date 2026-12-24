#!/usr/bin/env bash
# 打印"局域网里到底该用哪个地址访问"。
#
#   bash scripts/pi/net_info.sh
#
# 只做只读检查，不改任何配置。判断顺序和排障顺序一致：
#   网卡有没有 IP → 端口在哪个地址上监听 → 本机能不能通过这个 IP 打开 → 防火墙挡不挡
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT="${PROJECT:-$HOME/ros2-vision-stack}"
VIEWER_CFG="$PROJECT/ros2_ws/src/cam_viewer/config/viewer.yaml"

# 端口以配置为准，别在这里写死：改了 yaml 却看到旧端口，会白查半小时。
PORT="$(sed -n 's/^[[:space:]]*port:[[:space:]]*\([0-9]\+\).*/\1/p' "$VIEWER_CFG" 2> /dev/null | head -1)"
PORT="${PORT:-8000}"

echo "== 主机名 =="
printf '  %s\n' "$(hostname)"
if systemctl is-active --quiet avahi-daemon 2> /dev/null; then
    echo "  avahi 运行中 → $(hostname).local 理论上可用"
    echo "  （Windows 10 的 mDNS 解析时灵时不灵，别把它当唯一入口）"
else
    echo "  avahi 没运行 → 只能用 IP 访问"
fi

echo
echo "== 网卡地址 =="
# scope global 过滤掉 lo 与 IPv6 链路本地地址
ip -4 -o addr show scope global 2> /dev/null | awk '{print "  " $2 "  " $4}' | \
    sed 's#/[0-9]*$##'
IPS="$(ip -4 -o addr show scope global 2> /dev/null | awk '{print $4}' | cut -d/ -f1)"

echo
echo "== 端口 =="
BINDS="$(ss -ltnH 2> /dev/null | awk -v p=":$PORT" '$4 ~ p"$" {print $4}')"
if [ -z "$BINDS" ]; then
    echo "  $PORT 没有监听 —— cam-viewer 没起来，或 bind 被改成了别的地址"
else
    echo "  监听于：$(echo "$BINDS" | tr '\n' ' ')"
    case "$BINDS" in
        *"0.0.0.0:$PORT"*|*"[::]:$PORT"*) echo "  0.0.0.0 = 所有网卡，局域网可以访问" ;;
        *"127.0.0.1:$PORT"*) echo "  只听 127.0.0.1 = 只有本机能开，局域网访问不到" ;;
    esac
fi

echo
echo "== 自测（从本机用局域网 IP 打开页面）=="
if [ -z "$IPS" ]; then
    echo "  没有局域网 IP：网线/Wi-Fi 没连上"
else
    for ip in $IPS; do
        code="$(curl -s -o /dev/null -m 2 -w '%{http_code}' "http://$ip:$PORT/" 2> /dev/null)"
        printf '  %-16s HTTP %s\n' "$ip" "${code:-000}"
    done
fi

echo
echo "== 防火墙 =="
if systemctl is-active --quiet ufw 2> /dev/null; then
    # ufw status 要 root；-n 拿不到就只说结论，别把密码提示混进输出里
    UFW_OUT="$(sudo -n ufw status 2> /dev/null || true)"
    if [ -n "$UFW_OUT" ]; then
        if echo "$UFW_OUT" | grep -qE "^${PORT}(/tcp)?[[:space:]]+ALLOW"; then
            echo "  ufw 开着，$PORT 已放行"
        else
            echo "  ufw 开着，$PORT 没放行：sudo ufw allow $PORT/tcp"
        fi
    else
        echo "  ufw 开着（看规则要 sudo）。没放行就：sudo ufw allow $PORT/tcp"
    fi
else
    echo "  ufw 未启用（Ubuntu 默认如此），端口不会被挡"
fi
command -v nft > /dev/null 2>&1 && \
    echo "  nftables 有规则的话同样要放行 $PORT（sudo nft list ruleset | head）"

echo
echo "== 在 Win10 浏览器里输入 =="
if [ -n "$IPS" ]; then
    for ip in $IPS; do
        echo "  http://$ip:$PORT"
    done
else
    echo "  （还没有可用地址）"
fi
