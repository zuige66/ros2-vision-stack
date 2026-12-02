#!/usr/bin/env bash
# 在 WSL2(或树莓派) 的 Ubuntu 22.04 里安装 ROS 2 Humble 与编译依赖。
# 只跑一次，可以重复执行（幂等）。全程需要 sudo。
#
#   bash scripts/wsl/00_install_ros_humble.sh              # 自动选源（推荐）
#   bash scripts/wsl/00_install_ros_humble.sh --mirror ustc  # 强制中科大
#   bash scripts/wsl/00_install_ros_humble.sh --mirror official
#
# 源可选：auto(默认) / ustc / aliyun / huawei / tencent / nju / official / tuna
# auto 的判据是"真实 .deb 能不能下下来"，不是索引能不能读——
# 索引 200 但 .deb 403 的镜像（清华就是）会被直接跳过。
# 系统源和 ROS 源一起换，不会出现"系统源换了、ROS 源还是坏的"这种半修状态。
set -euo pipefail

MIRROR="auto"
while [ $# -gt 0 ]; do
    case "$1" in
        --mirror) MIRROR="${2:-auto}"; shift 2 ;;
        -h|--help)
            sed -n '2,14p' "$0"; exit 0 ;;
        *) echo "未知参数：$1"; exit 1 ;;
    esac
done

CODENAME="$(. /etc/os-release && echo "${UBUNTU_CODENAME:-}")"
if [ "$CODENAME" != "jammy" ]; then
    echo "这个脚本是给 Ubuntu 22.04(jammy) 写的，当前是 ${CODENAME:-未知}。"
    echo "如果是 24.04，ROS 版本要换成 Jazzy，不能直接用。"
    exit 1
fi

# shellcheck source=/dev/null
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib_mirror.sh"

# ---------------------------------------------------------------- 选源
echo "==> 选源（判据：真实 .deb 能否下载）"

if [ "$MIRROR" = "auto" ]; then
    SYS_NAME="$(mirror_pick_sys)"
    if [ -z "$SYS_NAME" ]; then
        echo "    没有一个镜像能下 .deb。逐个实测结果："
        mirror_print_table
        cat <<'EOF'

    这不是源列表配错。索引全 200、.deb 全挂，通常是出口链路上有个透明的
    TUN/虚拟网卡在拦（它不是 HTTP 代理，DIRECT 规则管不着）。依次试：

      1) 关掉代理软件的 TUN 模式，重跑本脚本
      2) 手机开热点，临时切过去装（装完再切回）
      3) 先跑 bash scripts/wsl/07_pick_apt_mirror.sh 看详细诊断
EOF
        exit 1
    fi
    echo "    系统源：$SYS_NAME"
else
    code_all="$(mirror_sys_deb_code "$MIRROR")"
    if ! mirror_ok "$code_all"; then
        echo "    指定的 $MIRROR 下不了 .deb（状态码 $code_all），换成别的："
        mirror_print_table
        echo
        echo "    建议：bash $0            # auto 自动挑"
        echo "          bash $0 --mirror ustc"
        exit 1
    fi
    SYS_NAME="$MIRROR"
    echo "    系统源：$SYS_NAME（已实测可下载）"
fi

# ROS 源优先跟系统源同站，同站没有就按 ustc -> aliyun -> official 兜底
ROS_REPO="$(mirror_field "$SYS_NAME" 2 || true)"
if [ -z "$ROS_REPO" ] || ! mirror_ok "$(mirror_ros_code "$SYS_NAME")"; then
    ROS_REPO=""
    for cand in ustc aliyun official tuna; do
        b="$(mirror_field "$cand" 2 || true)"
        [ -z "$b" ] && continue
        if mirror_ok "$(mirror_ros_code "$cand")"; then
            ROS_REPO="$b"
            echo "    系统源站点没有可用的 ROS 2 源，改用 $cand"
            break
        fi
    done
fi
if [ -z "$ROS_REPO" ]; then
    echo "    找不到可用的 ROS 2 源（packages.ros.org 和国内镜像都不通）。"
    echo "    ROS 源必须单独连通，先解决网络再来。"
    exit 1
fi
echo "    ROS 源：$ROS_REPO"

echo
echo "==> 写入系统源与代理直连规则"
mirror_write_sys_sources "$SYS_NAME"
mirror_write_direct "$(echo "$ROS_REPO" | sed -E 's#^https?://##; s#/.*$##')"

export DEBIAN_FRONTEND=noninteractive
APT_OPTS=(-y -o Acquire::Retries=3 -o Dpkg::Options::=--force-confdef)

echo
echo "==> [1/6] 添加 ROS 2 软件源（必须在第一次 apt update 之前）"
sudo add-apt-repository universe -y > /dev/null 2>&1 || true

KEYRING=/usr/share/keyrings/ros-archive-keyring.gpg
if [ ! -s "$KEYRING" ]; then
    echo "    下载 ROS 签名密钥"
    ok=0
    # 主源是 GitHub raw，国内经常抽风，所以准备了三路
    for k in \
        "https://raw.githubusercontent.com/ros/rosdistro/master/ros.key" \
        "https://gh-proxy.com/https://raw.githubusercontent.com/ros/rosdistro/master/ros.key" \
        "https://ghfast.top/https://raw.githubusercontent.com/ros/rosdistro/master/ros.key" ; do
        if sudo curl -fsSL -m 30 -o "$KEYRING" "$k"; then
            echo "    成功：$k"
            ok=1
            break
        fi
        echo "    失败，换下一个：$k"
    done

    if [ "$ok" = "0" ]; then
        echo "    GitHub 全部不可用，改从 keyserver 取"
        # ROS 2 的签名密钥指纹（官方文档公布的那把）
        sudo gpg --no-default-keyring --keyring "$KEYRING" \
            --keyserver hkps://keyserver.ubuntu.com \
            --recv-keys C1CF6E31E6BADE8868B172B4F42ED6FBAB17C654 \
            || { echo "取密钥也失败，检查网络后重试"; exit 1; }
    fi
else
    echo "    密钥已存在，跳过"
fi

echo "deb [arch=$(dpkg --print-architecture) signed-by=${KEYRING}] ${ROS_REPO} ${CODENAME} main" \
    | sudo tee /etc/apt/sources.list.d/ros2.list > /dev/null
echo "    已写 /etc/apt/sources.list.d/ros2.list"

echo
echo "==> [2/6] 更新索引（系统源：$SYS_NAME；ROS 源：$ROS_REPO）"
# 到这一步两个源都已经换成实测可用的了，不该再出现 403
sudo -E apt-get update "${APT_OPTS[@]}"

echo
echo "==> [3/6] 基础工具、OpenCV、视频相关工具"
sudo -E apt-get install "${APT_OPTS[@]}" \
    build-essential cmake git curl gnupg lsb-release ca-certificates \
    libopencv-dev python3-opencv python3-numpy \
    v4l-utils rsync usbutils software-properties-common

echo
echo "==> [4/6] 安装 ROS 2 Humble 与 colcon"
sudo -E apt-get install "${APT_OPTS[@]}" \
    ros-humble-ros-base \
    ros-dev-tools \
    python3-colcon-common-extensions

echo
echo "==> [5/6] 网页端依赖（apt 版，别和 pip 版混装）"
sudo -E apt-get install "${APT_OPTS[@]}" python3-aiohttp

echo
echo "==> [6/6] 把当前用户加入 video 组（读摄像头必须）"
sudo usermod -aG video "$USER"

echo
echo "============================================================"
echo "安装完成。接下来按顺序："
echo
echo "1) 让 video 组生效（不用重启 WSL，newgrp 立刻生效）"
echo "       newgrp video"
echo "   验证：id -nG | grep -q video && echo 已在 video 组"
echo
echo "2) 把 ROS 环境写进 shell 配置"
echo "       echo 'source /opt/ros/humble/setup.bash' >> ~/.bashrc"
echo "       source ~/.bashrc"
echo
echo "3) 确认装好了"
echo "       ros2 --version"
echo "       python3 -c 'import cv2; print(cv2.__version__)'"
echo
echo "4) 编体检工具并看摄像头能力（这台机器上还没有工作空间也能跑）"
echo "       bash scripts/wsl/04_build_probe_only.sh"
echo "       ~/cam_probe"
echo "============================================================"
