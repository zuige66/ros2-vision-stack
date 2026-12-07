#!/usr/bin/env bash
# 诊断 + 修复 apt 装包 403。把每个镜像的"真实 .deb 能不能下"实测一遍，
# 用第一个能下的源改写 /etc/apt/sources.list，然后复验。
#
#   bash scripts/wsl/07_pick_apt_mirror.sh
#   bash scripts/wsl/07_pick_apt_mirror.sh --dry-run   # 只探测，不动系统文件
#
# 注意：索引能过、.deb 过不去时，问题基本不在源列表，而在镜像站的 WAF 或
# 出口链路。本脚本把两者区分开：如果所有镜像 .deb 都挂，就是链路问题。
set -uo pipefail

DRY_RUN=0
[ "${1:-}" = "--dry-run" ] && DRY_RUN=1

CODENAME="$(. /etc/os-release && echo "${UBUNTU_CODENAME:-jammy}")"
# shellcheck source=/dev/null
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib_mirror.sh"

echo "== 逐个实测（判据是 .deb，不是索引）=="
mirror_print_table

echo
echo "== ROS 2 源（系统源修好不代表 ROS 源也通，单独看）=="
for row in "${MIRROR_TABLE[@]}"; do
    IFS='|' read -r n s r <<< "$row"
    [ -z "$r" ] && continue
    printf '  %-8s %-40s %s\n' "$n" "$r" "$(mirror_ros_code "$n")"
done

BEST="$(mirror_pick_sys)"

echo
if [ -z "$BEST" ]; then
    cat <<'EOF'
==================================================================
没有任何镜像能通过 .deb 下载测试。

这说明问题不在镜像站，而在这台机器的出口链路上。最常见的是代理软件的
TUN / 透明代理模式在拦（它不是 HTTP 代理，apt 的 DIRECT 规则管不着它）。

依次试：

1) 关掉代理软件的 TUN 模式
   Clash: 关闭 "TUN Mode" / "虚拟网卡"
   V2RayN: 关闭"系统代理"里的路由 + TUN
   然后重跑本脚本。

2) 或给 WSL 留一条直连白名单：Clash 规则里让 *.ustc.edu.cn、
   *.aliyun.com、*.huaweicloud.com 走 DIRECT。

3) 临时用手机热点，拔网线/关 WiFi 代理再装一次（装完切回来）。

4) 最后手段：在能上网的机器上 `apt-get download` 拷包离线装，很麻烦，
   优先解决 1/2/3。
==================================================================
EOF
    exit 1
fi

echo "选中：$BEST  ->  $(mirror_field "$BEST" 1)"
if mirror_ok "$(mirror_ros_code "$BEST")"; then
    ROS_HINT="$(mirror_field "$BEST" 2)"
else
    ROS_HINT=""
fi

if [ "$DRY_RUN" = "1" ]; then
    echo
    echo "（--dry-run，未改动任何系统文件）"
    echo "确认可用后执行：bash scripts/wsl/07_pick_apt_mirror.sh"
    exit 0
fi

echo
echo "== 写入代理直连规则 =="
mirror_write_direct "$(mirror_field "$BEST" 1 | sed -E 's#^https?://##; s#/.*$##')"

echo
echo "== 写入系统源 =="
mirror_write_sys_sources "$BEST"

echo
echo "== 刷新索引 =="
sudo -E apt-get update -o Acquire::Retries=2 || true

echo
echo "== 复验：真下一个 .deb =="
TMPD="$(mktemp -d)"
OK=0
if ( cd "$TMPD" && apt-get download libjsoncpp25 > /dev/null 2>&1 ) \
    && ls "$TMPD"/*.deb > /dev/null 2>&1; then
    echo "  成功：$(ls -lh "$TMPD"/*.deb | awk '{print $9, $5}')"
    OK=1
else
    echo "  仍然失败。把上面 apt 的输出整段贴出来，说明是出口链路被拦（不是源的问题）。"
fi
rm -rf "$TMPD"

echo
if [ "$OK" = "1" ]; then
    cat <<EOF
------------------------------------------------------------
系统源已修好。接着装 ROS 2 Humble：

    bash scripts/wsl/00_install_ros_humble.sh --mirror $BEST

（不加 --mirror 也行，auto 会自己挑，但会多等几轮探测）

顺手的另一件事 —— 让当前用户能读摄像头（和 apt 无关，现在就能做）：

    sudo usermod -aG video \$USER && newgrp video
    id -nG | grep -q video && echo 已在 video 组
------------------------------------------------------------
EOF
    [ -n "$ROS_HINT" ] && echo "ROS 源会走：$ROS_HINT"
fi
