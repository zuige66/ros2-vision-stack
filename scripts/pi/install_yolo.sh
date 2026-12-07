#!/usr/bin/env bash
# 在树莓派上装 YOLOv8 推理依赖（torch + ultralytics）并下权重。
# 纯预览不需要这一步；要检测框才跑。
#
#   bash scripts/pi/install_yolo.sh
#   bash scripts/pi/install_yolo.sh --mirror aliyun      # 国内加速
#
# 为什么钉死 numpy<2：
#   Ubuntu 22.04 的 python3-opencv(4.5.4) 是照 numpy 1.x 的 ABI 编的。
#   pip 默认会把 numpy 拉到 2.x 装进 ~/.local，而用户目录的优先级高于
#   /usr/lib/python3/dist-packages，于是系统的 cv2 一 import 就报
#   "numpy.core.multiarray failed to import"，节点直接起不来。
#   ultralytics 自己只要求 numpy>=1.23，1.26 完全够用。
#
# 注意 tsinghua：部分 IP 段会被它的 WAF 拦（索引能过、.whl 一律 403），
# 和 apt 换源时遇到的是同一件事。脚本会在失败后自动换 aliyun 重试。
set -euo pipefail

MIRROR=""
while [ $# -gt 0 ]; do
    case "$1" in
        --mirror) MIRROR="${2:-aliyun}"; shift 2 ;;
        -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
        *) echo "未知参数：$1"; exit 1 ;;
    esac
done

PIP_INDEX=()
case "$MIRROR" in
    "") ;;
    tsinghua) PIP_INDEX=(-i https://pypi.tuna.tsinghua.edu.cn/simple) ;;
    aliyun)   PIP_INDEX=(-i https://mirrors.aliyun.com/pypi/simple) ;;
    *) echo "未知镜像：$MIRROR（可选 tsinghua / aliyun）"; exit 1 ;;
esac

ALIYUN=(-i https://mirrors.aliyun.com/pypi/simple)

ARCH="$(uname -m)"
if [ "$ARCH" != "aarch64" ] && [ "$ARCH" != "arm64" ]; then
    echo "提示：当前架构是 $ARCH，这个脚本是按树莓派 arm64 写的，x86 上同样可用但体积不同。"
fi

# torch 的 arm64 轮子装完接近 1GB，先看盘，别装到一半磁盘满
FREE_MB="$(df -Pm "$HOME" | awk 'NR==2 {print $4}')"
if [ "${FREE_MB:-0}" -lt 3000 ]; then
    echo "磁盘只剩 ${FREE_MB}MB，torch 装完大约要 1GB+，建议先清理："
    echo "    sudo apt clean; du -sh ~/.cache/pip"
    read -r -p "仍然继续？[y/N] " ans
    [ "$ans" = "y" ] || exit 1
fi

# Ubuntu 24.04 起 pip 受 PEP 668 保护，直接装会报
# "error: externally-managed-environment"。--user 本来就只写 ~/.local，
# 加 --break-system-packages 只是解除这个拦截，不会动 /usr 里的包。
PIP_FLAGS=(--user)
if /usr/bin/python3 -c 'import os, sysconfig; p = sysconfig.get_path("stdlib"); sys.exit(0 if os.path.exists(os.path.join(p, "EXTERNALLY-MANAGED")) else 1)'; then
    PIP_FLAGS+=(--break-system-packages)
    echo "检测到 PEP 668（Ubuntu 24.04+），pip 加 --break-system-packages（仍只装到 ~/.local）"
fi

echo "==> 检查系统 python3 有没有 pip"
# 桌面版 Ubuntu 默认不带 python3-pip，只有 pip3 也可能指向别的解释器
# （PATH 里 3.13 之类），装进去等于没装——所以必须确认是 /usr/bin/python3 的 pip。
if ! /usr/bin/python3 -m pip --version > /dev/null 2>&1; then
    echo "  /usr/bin/python3 没有 pip，装一个到 ~/.local（不用 sudo）"
    if command -v curl > /dev/null 2>&1; then
        curl -fsSL -o /tmp/get-pip.py https://bootstrap.pypa.io/get-pip.py &&
            /usr/bin/python3 /tmp/get-pip.py --user
    else
        echo "  没有 curl。请手动执行：sudo apt install -y python3-pip" >&2
        exit 1
    fi
fi

echo "==> 安装 numpy<2 + ultralytics（装到 ~/.local，不用 sudo）"
# 显式用 /usr/bin/python3：PATH 里可能有个别的 3.13，装错解释器等于没装
install_pkgs() {
    /usr/bin/python3 -m pip install "${PIP_FLAGS[@]}" --upgrade "$@" "numpy<2" ultralytics
}

# x86 上装 torch 有个坑：PyPI 的默认 wheel 带 CUDA，连带 nvidia-* 一共 2.5GB+，
# 没有可用 NVIDIA 驱动的机器上纯属浪费。先装 CPU 版把依赖占住，ultralytics
# 后面就不会再拉 CUDA 版了。
if [ "$ARCH" = "x86_64" ] || [ "$ARCH" = "amd64" ]; then
    if ! nvidia-smi -L > /dev/null 2>&1; then
        echo "==> x86 且没有可用的 NVIDIA 驱动：先装 CPU 版 torch（省掉 2.5GB CUDA 依赖）"
        /usr/bin/python3 -m pip install "${PIP_FLAGS[@]}" --upgrade \
            --index-url https://download.pytorch.org/whl/cpu torch torchvision ||
            echo "  CPU 版没装上，继续走默认源（会拉 CUDA 版，慢很多）"
    fi
fi

if ! install_pkgs "${PIP_INDEX[@]}"; then
    echo
    echo "==> 装失败，换阿里云源重试"
    if ! install_pkgs "${ALIYUN[@]}"; then
        echo "两个源都失败。常见原因是清华源在部分 IP 段被 WAF 拦（索引 200、.whl 403），" >&2
        echo "和 apt 换源时遇到的是同一件事，不是你的网络坏了。" >&2
        exit 1
    fi
fi

echo
echo "==> 校验导入"
/usr/bin/python3 - <<'PY'
import numpy, cv2
print(f"  numpy {numpy.__version__}  cv2 {cv2.__version__}")
import torch
from ultralytics import YOLO
print(f"  torch {torch.__version__}（CPU，{torch.get_num_threads()} 线程）")
PY

echo
echo "==> 下载权重"
bash "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/fetch_model.sh"

cat <<'EOF'

装好了。启用检测：改 viewer.yaml 里的 model，再重启网页服务
    model: "/home/pi/yolov8n.pt"        # 换成实际家目录
    bash scripts/pi/cam_ctl.sh restart cam-viewer

Pi 5 上 720p 输入、imgsz=640 大约 5~8 fps；想更流畅把 imgsz 降到 480。
EOF
