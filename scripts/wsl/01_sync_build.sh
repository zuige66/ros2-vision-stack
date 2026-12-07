#!/usr/bin/env bash
# 把 Windows 侧的源码同步到 WSL 家目录并编译。
#
# 为什么不直接在 /mnt/d 下编译：跨文件系统的 9p 挂载对 inode 与权限支持不全，
# colcon 建软链接、CMake 探测文件类型都可能出怪问题，而且慢一个数量级。
# 所以源码留在 Windows 侧方便编辑，编译在 WSL 原生文件系统里做。
#
#   bash scripts/wsl/01_sync_build.sh            # 同步 + 编译
#   bash scripts/wsl/01_sync_build.sh --no-sync  # 只编译
set -euo pipefail

PROJECT_SRC="${PROJECT_SRC:-/mnt/d/Workplace/robot}"
WORK="${WORK:-$HOME/ros2-vision-stack}"
SYNC=1

for a in "$@"; do
    case "$a" in
        --no-sync) SYNC=0 ;;
        *) echo "未知参数：$a"; exit 1 ;;
    esac
done

if [ "$SYNC" = "1" ]; then
    if [ ! -d "$PROJECT_SRC/ros2_ws/src" ]; then
        echo "找不到源码：$PROJECT_SRC/ros2_ws/src"
        echo "如果项目不在 D 盘那个位置，用 PROJECT_SRC=/mnt/x/... 指定"
        exit 1
    fi
    mkdir -p "$WORK"
    echo "==> 同步源码 $PROJECT_SRC -> $WORK"
    # 排除构建产物、本地工作区数据与参考仓库；--delete 保证 Windows 侧删掉的文件这边也跟着删。
    # 注意不要用 --delete-excluded：设备上的 .git 是它自己的 clone，不能同步删除。
    rsync -a --delete \
        --exclude 'build/' --exclude 'install/' --exclude 'log/' \
        --exclude '.gradle/' --exclude '.kotlin/' \
        --exclude '__pycache__/' --exclude '*.pyc' \
        --exclude '.git/' --exclude '.workbuddy/' \
        --exclude '_ref_ros2_yolo/' --exclude 'usb-cam-link/' \
        --exclude '*.lnk' --exclude '*.apk' --exclude '*.aab' \
        "$PROJECT_SRC/" "$WORK/"
fi

echo "==> 编译"
cd "$WORK/ros2_ws"
# ROS 的 setup.bash 内部有未加保护的变量引用（AMENT_TRACE_SETUP_FILES 等），
# 在本脚本的 set -u 下会直接报 "unbound variable" 并终止。
# 临时关掉 nounset 再开回来，是官方 issue 里给的标准做法。
set +u
# shellcheck disable=SC1091
source /opt/ros/humble/setup.bash
set -u

colcon build --symlink-install \
    --cmake-args -DCMAKE_BUILD_TYPE=Release

cat <<EOF

编译完成。每个新终端先执行：
  source /opt/ros/humble/setup.bash
  source $WORK/ros2_ws/install/setup.bash

或者直接用封装好的脚本：
  bash $WORK/scripts/wsl/02_run_cam.sh
  bash $WORK/scripts/wsl/03_run_viewer.sh
EOF
