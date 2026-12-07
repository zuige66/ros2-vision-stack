#!/usr/bin/env bash
# 【已废弃】原来是把系统源换成清华镜像。现在改为转交 07_pick_apt_mirror.sh。
#
# 为什么废弃：2026-11 实测，清华镜像对本机出口 IP 段做了 WAF 风控——
# dists/jammy/Release 返 200，但 pool/ 下的 .deb 一律 403，拦截页写的是
# "您所在的网段近期向本站发送过异常请求"。也就是说这个脚本越跑越坏：
# 换过去之后 apt update 一切正常，装包时每个 .deb 都 403，非常难查。
#
# 保留文件只是为了不破坏旧文档里的命令。真正干活的是 07。
#
#   bash scripts/wsl/05_switch_apt_mirror.sh
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

cat <<'EOF'
------------------------------------------------------------------
05_switch_apt_mirror.sh 已废弃：它只会把源换成清华，而清华在本机
被 WAF 风控（索引 200、.deb 403）。

改跑 07_pick_apt_mirror.sh —— 它实测七个镜像的真实 .deb 下载，
挑一个真能用的写进去，并复验。现在替你转过去。
------------------------------------------------------------------
EOF

exec bash "$HERE/07_pick_apt_mirror.sh" "$@"
