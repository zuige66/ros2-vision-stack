#!/usr/bin/env bash
# 公共镜像探测库。被 00_install_ros_humble.sh 与 07_pick_apt_mirror.sh source。
# 不要直接执行它。
#
# 为什么需要这个东西：
#   apt 装包报 403 时，光探 dists/<codename>/Release 会误判——索引是小文件，
#   基本都能过；被拦的往往是 pool/ 下的大 .deb。2026-11 实测清华：
#   Release 200，同一个 .deb 403（WAF 风控页，提示"网段近期发送过异常请求"）。
#   所以这里一律拿一个真实 .deb 去试，不看索引。
#
# 依赖调用方已设置 CODENAME（jammy 等）。

MIRROR_UA="Debian APT-HTTP/1.3 (2.4.14)"
# 任选一个所有 Ubuntu 镜像都收录、路径多年不变的小包
MIRROR_DEB_PATH="/pool/main/libj/libjsoncpp/libjsoncpp25_1.9.5-3_amd64.deb"

# 名字|系统源|ROS 2 源
# 顺序就是尝试优先级。tuna 故意放最后：它的索引 200 但 .deb 会 403，
# 放前面只会白等一轮。ustc 排第一是因为实测最稳。
MIRROR_TABLE=(
    "ustc|https://mirrors.ustc.edu.cn/ubuntu|https://mirrors.ustc.edu.cn/ros2/ubuntu"
    "aliyun|https://mirrors.aliyun.com/ubuntu|https://mirrors.aliyun.com/ros2/ubuntu"
    "huawei|https://repo.huaweicloud.com/ubuntu|"
    "tencent|https://mirrors.cloud.tencent.com/ubuntu|"
    "nju|https://mirror.nju.edu.cn/ubuntu|"
    "official|http://archive.ubuntu.com/ubuntu|http://packages.ros.org/ros2/ubuntu"
    "tuna|https://mirrors.tuna.tsinghua.edu.cn/ubuntu|https://mirrors.tuna.tsinghua.edu.cn/ros2/ubuntu"
)

# 取 HTTP 状态码。注意 curl 失败时 -w 也会吐一个 000，
# 直接 `|| echo 000` 会拼成 "000\n000"，后面所有 == 判断全部失配。
mirror_code() {
    local c
    c=$(curl -sS -o /dev/null -m "${2:-15}" -A "$MIRROR_UA" -w '%{http_code}' "$1" 2>/dev/null) || true
    case "$c" in
        2*|3*|4*|5*) echo "$c" ;;
        *) echo 000 ;;
    esac
}

# $1=镜像名 $2=1(系统源)|2(ROS 源)
mirror_field() {
    local row n s r
    for row in "${MIRROR_TABLE[@]}"; do
        IFS='|' read -r n s r <<< "$row"
        if [ "$n" = "$1" ]; then
            case "${2:-1}" in
                1) echo "$s" ;;
                2) echo "$r" ;;
            esac
            return 0
        fi
    done
    return 1
}

# 系统源能不能真下 .deb（这才是唯一可靠的判据）
mirror_sys_deb_code() {
    local base
    base=$(mirror_field "$1" 1) || { echo 000; return 0; }
    mirror_code "${base}${MIRROR_DEB_PATH}" 20
}

# ROS 源索引状态。ROS 源的包路径不固定，只能先看 Release；
# 但配上 --sys 的实测结果一起判断就够了。
mirror_ros_code() {
    local base
    base=$(mirror_field "$1" 2) || { echo none; return 0; }
    [ -z "$base" ] && { echo none; return 0; }
    mirror_code "${base}/dists/${CODENAME:-jammy}/Release" 12
}

mirror_ok() { [ "$1" = "200" ] || [ "$1" = "206" ] || [ "$1" = "304" ]; }

# 按优先级返回第一个"真能下 .deb"的镜像名；全挂则返回空
mirror_pick_sys() {
    local row n s r
    for row in "${MIRROR_TABLE[@]}"; do
        IFS='|' read -r n s r <<< "$row"
        if mirror_ok "$(mirror_sys_deb_code "$n")"; then
            echo "$n"
            return 0
        fi
    done
    echo ""
}

# 打印探测表（07 用；00 在 auto 时也打一份，出错好对照）
mirror_print_table() {
    local row n s r idx deb mark
    printf '%-10s %-8s %-8s %s\n' "镜像" "索引" ".deb" "系统源地址"
    for row in "${MIRROR_TABLE[@]}"; do
        IFS='|' read -r n s r <<< "$row"
        idx=$(mirror_code "$s/dists/${CODENAME:-jammy}/Release" 12)
        deb=$(mirror_sys_deb_code "$n")
        if mirror_ok "$deb"; then mark="可用"; else mark="不可用"; fi
        printf '%-10s %-8s %-8s %s  [%s]\n' "$n" "$idx" "$deb" "$s" "$mark"
    done
}

# 把某个镜像写进 /etc/apt/sources.list（自动备份原文件）
mirror_write_sys_sources() {
    local name="$1" base backup
    base=$(mirror_field "$name" 1) || return 1
    backup="/etc/apt/sources.list.bak.$(date +%Y%m%d%H%M%S)"
    sudo cp /etc/apt/sources.list "$backup" 2>/dev/null || true
    echo "    原 sources.list 备份：$backup"
    sudo tee /etc/apt/sources.list > /dev/null <<EOF
# 由 usb-cam-link/scripts/wsl 下的脚本生成（实测能下载 .deb 的源）
# 原文件备份：$backup
deb ${base}/ ${CODENAME} main restricted universe multiverse
deb ${base}/ ${CODENAME}-updates main restricted universe multiverse
deb ${base}/ ${CODENAME}-backports main restricted universe multiverse
deb ${base}/ ${CODENAME}-security main restricted universe multiverse
EOF
    echo "    已写入：$base"
}

# 让 apt 对这批主机走直连。
# WSL 的 mirrored 网络模式会把 Windows 的系统代理映射进来，
# 不显式 DIRECT 的话，apt 的请求会先被本地代理接走。
# 用 99- 前缀保证排序最靠后、优先级最高。
mirror_write_direct() {
    local extra_host="${1:-}" hosts f
    f=/etc/apt/apt.conf.d/99-mirror-direct
    {
        echo '// 由 usb-cam-link/scripts/wsl 生成'
        echo '// 目的：apt 对这些镜像走直连，绕开 WSL 从 Windows 继承的系统代理'
        echo 'Acquire::http::Pipeline-Depth "0";'
    } | sudo tee "$f" > /dev/null

    # 候选 = 选中的那个 + 表里所有主机 + ROS 源主机，一次写全，免得换源又要改
    hosts="$extra_host"
    for row in "${MIRROR_TABLE[@]}"; do
        IFS='|' read -r n s r <<< "$row"
        hosts="$hosts $(echo "$s" | sed -E 's#^https?://##; s#/.*$##')"
        [ -n "$r" ] && hosts="$hosts $(echo "$r" | sed -E 's#^https?://##; s#/.*$##')"
    done
    hosts="$hosts raw.githubusercontent.com gh-proxy.com ghfast.top"

    for h in $hosts; do
        [ -z "$h" ] && continue
        printf 'Acquire::http::Proxy::%s "DIRECT";\nAcquire::https::Proxy::%s "DIRECT";\n' "$h" "$h" \
            | sudo tee -a "$f" > /dev/null
    done
    echo "    已写 $f"
}
