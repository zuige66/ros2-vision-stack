#!/usr/bin/env bash
# 树莓派上的运行时依赖（apt 部分）。需要 sudo，会问一次密码。
#
#   bash scripts/pi/install_deps.sh
#
# 装的是"跑起来必需"的东西，不含 ROS 本身：
#   python3-aiohttp   cam_viewer 的 HTTP/WebSocket 服务
#   python3-opencv    JPEG 解码（只在开检测时用到）
#   v4l-utils         v4l2-ctl，和 cam_probe 互相印证设备能力
set -euo pipefail

PKGS=(python3-aiohttp python3-opencv v4l-utils curl iproute2)

echo "==> 安装：${PKGS[*]}"
sudo apt-get update
sudo apt-get install -y "${PKGS[@]}"

echo
echo "==> 版本确认"
/usr/bin/python3 - <<'PY'
import sys
print(f"  python  {sys.version.split()[0]}")
for mod in ('aiohttp', 'cv2', 'numpy'):
    try:
        m = __import__(mod)
        print(f"  {mod:8s}{getattr(m, '__version__', '?')}")
    except Exception as exc:
        print(f"  {mod:8s}导入失败：{exc}")
PY

cat <<'EOF'

依赖装好了。接下来：
  bash scripts/pi/build.sh
开检测还需要 YOLO：bash scripts/pi/install_yolo.sh
EOF
