#!/usr/bin/env bash
# 在 VPS 上起中转。两条路线各一个进程，按阶段选一个，别同时上。
#
#   bash start_relay.sh frps                     # 阶段 1：frp 反代（MJPG 原样）
#   bash start_relay.sh mediamtx                 # 阶段 2：MediaMTX + WebRTC（H.264）
#   FRPS=/opt/frp/frps bash start_relay.sh frps   # 二进制不在 PATH 时
#
# 配置就用本目录的 frps.toml / mediamtx.yml，改完重启即可。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
kind="${1:-mediamtx}"

case "$kind" in
    frps)
        bin="${FRPS:-frps}"
        [ -x "$(command -v "$bin" 2>/dev/null || echo /nonexistent)" ] || {
            echo "找不到 frps。先下 frp 发行包，或 FRPS=/path/to/frps 指定。"; exit 1; }
        echo "==> frps -c $HERE/frps.toml"
        exec "$bin" -c "$HERE/frps.toml"
        ;;
    mediamtx)
        bin="${MEDIAMTX:-mediamtx}"
        [ -x "$(command -v "$bin" 2>/dev/null || echo /nonexistent)" ] || {
            echo "找不到 mediamtx。先下单二进制，或 MEDIAMTX=/path/to/mediamtx 指定。"; exit 1; }
        echo "==> mediamtx $HERE/mediamtx.yml"
        exec "$bin" "$HERE/mediamtx.yml"
        ;;
    *)
        echo "未知类型：$kind（可选 frps / mediamtx）"; exit 1
        ;;
esac
