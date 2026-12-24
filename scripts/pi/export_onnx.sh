#!/usr/bin/env bash
# 把 yolov8n.pt 导出成 ONNX（或 ncnn），Pi 上纯 CPU 推理通常快 2~3 倍。
#
#   bash scripts/pi/export_onnx.sh              # onnx, imgsz=416
#   bash scripts/pi/export_onnx.sh onnx 640
#   bash scripts/pi/export_onnx.sh ncnn 416     # 需要先 pip install ncnn
#
# 导出后把 viewer.yaml 的 model 指到新文件即可，节点代码一行都不用改：
# ultralytics 按后缀自己选后端（.onnx 走 onnxruntime，装没装它会自己提示）。
#
# 为什么值这一步：Pi 5 上 torch 跑 yolov8n（imgsz 640）只有 5~8 fps，
# 换 ONNX Runtime / ncnn 通常能到 15~20 fps（imgsz 416）。不用买加速卡。
set -euo pipefail

PY="${PY:-/usr/bin/python3}"
SRC="${SRC:-$HOME/yolov8n.pt}"
ENGINE="${1:-onnx}"
SIZE="${2:-416}"

[ -f "$SRC" ] || { echo "找不到权重：$SRC（先跑 scripts/fetch_model.sh）"; exit 1; }

"$PY" - <<EOF
from ultralytics import YOLO

m = YOLO("$SRC")
out = m.export(format="$ENGINE", imgsz=$SIZE, simplify=True, half=False)
print("导出完成：", out)
EOF

echo
echo "接下来：viewer.yaml 里 model: \"$HOME/yolov8n.$ENGINE\"（ncnn 是 _ncnn_model 目录），"
echo "或启动时 -p model:=\$HOME/yolov8n.$ENGINE"
