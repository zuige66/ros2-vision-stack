#!/usr/bin/env bash
# 下载 YOLOv8n 权重到 ~/yolov8n.pt（约 6MB）。
# 纯预览不需要权重，只有要检测框时才跑这个。
#
#   bash scripts/fetch_model.sh
#   bash scripts/fetch_model.sh /path/to/model.pt
set -o pipefail

DEST="${1:-$HOME/yolov8n.pt}"

if [ -f "$DEST" ]; then
    echo "已存在：$DEST（$(du -h "$DEST" | cut -f1)），跳过"
    exit 0
fi

# 仓库不放二进制。直连优先、镜像兜底：
# 反过来（镜像优先）在镜像挂掉时最难受——每个源都要干等 180 秒才换下一个，
# 实测 ghproxy.net 已经连不上，一个 --max-time 180 就把整条命令卡死。
URLS=(
    "https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt"
    "https://gh-proxy.com/https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt"
    "https://ghfast.top/https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt"
)

for u in "${URLS[@]}"; do
    echo "下载：$u"
    # --speed-limit/--speed-time：20 秒内平均不到 1KB/s 就主动断开换源，
    # 避免"连上了但几乎不动"的源把超时耗满。
    if curl -fL --connect-timeout 8 --max-time 90 \
        --speed-limit 1024 --speed-time 20 -o "$DEST.part" "$u"; then
        size=$(stat -c %s "$DEST.part" 2> /dev/null || echo 0)
        # .pt 是 zip 容器：开头必须是 PK，且大小不该明显偏小
        if [ "$size" -gt 5000000 ] && [ "$(head -c 2 "$DEST.part")" = "PK" ]; then
            mv "$DEST.part" "$DEST"
            echo "完成：$DEST（$(du -h "$DEST" | cut -f1)）"
            echo
            echo "启用检测：bash scripts/wsl/03_run_viewer.sh -p model:=$DEST"
            exit 0
        fi
        echo "  文件不完整（${size} 字节），换下一个源"
    else
        echo "  失败，换下一个源"
    fi
    rm -f "$DEST.part"
done

cat <<EOF
全部源都失败。可以手动下载后放到 $DEST：
    https://github.com/ultralytics/assets/releases

另外检测还依赖 ultralytics + torch，二选一：
    # 系统 Python 直接装（简单，但会把 numpy 一起升级，注意别顶到 2.x）
    pip3 install --user ultralytics
    # Ubuntu 24.04 起 pip 有 PEP 668 拦截，要加：
    pip3 install --user --break-system-packages "numpy<2" ultralytics
    # 或者装 apt 的推理栈（22.04 上更稳）
    sudo apt install -y python3-torch python3-torchvision
    pip3 install --user --no-deps ultralytics
EOF
exit 1
