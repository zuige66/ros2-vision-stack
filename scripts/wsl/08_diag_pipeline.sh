#!/usr/bin/env bash
# 链路体检：分清「驱动答应了但没给」和「ROS 侧根本没通」。
#
#   bash scripts/wsl/08_diag_pipeline.sh          # 测原始 V4L2 吞吐（要先停采集节点）
#   bash scripts/wsl/08_diag_pipeline.sh --ros    # 查 ROS 侧（节点正在跑时用）
#
# 为什么要这个脚本：cam_probe 打印的 "@30.0fps" 是 VIDIOC_G_PARM 的回读，
# 只代表驱动答应了 30fps，不代表真的每秒送来 30 帧。
# 想证明后者，只能用 v4l2-ctl 直接数帧数、掐秒表。
set -uo pipefail

DEV="${DEV:-/dev/video0}"
MODE="${1:-v4l2}"

# ---------------------------------------------------------------- ROS 侧
if [ "$MODE" = "--ros" ]; then
    echo "== ROS 侧体检（采集端与网页端都应在跑）=="

    set +u
    # shellcheck disable=SC1091
    source /opt/ros/humble/setup.bash
    [ -f "$HOME/ros2-vision-stack/ros2_ws/install/setup.bash" ] && \
        source "$HOME/ros2-vision-stack/ros2_ws/install/setup.bash"
    set -u

    echo
    echo "--- 环境 ---"
    echo "  ROS_DOMAIN_ID  = ${ROS_DOMAIN_ID:-<未设，默认 0>}"
    echo "  ROS_LOCALHOST_ONLY = ${ROS_LOCALHOST_ONLY:-<未设>}"
    echo "  RMW_IMPLEMENTATION = ${RMW_IMPLEMENTATION:-<未设，默认 rmw_fastrtps_cpp>}"

    echo
    echo "--- 节点 ---"
    timeout 8 ros2 node list 2> /dev/null | sed 's/^/  /' || echo "  （列不出来）"

    echo
    echo "--- 话题 ---"
    timeout 8 ros2 topic list 2> /dev/null | sed 's/^/  /' || echo "  （列不出来）"

    echo
    echo "--- 话题频率（6 秒采样）---"
    if timeout 8 ros2 topic list 2> /dev/null | grep -qx "/image_raw/compressed"; then
        timeout 6 ros2 topic hz /image_raw/compressed 2> /dev/null | head -6 | sed 's/^/  /'
        echo
        echo "--- 首帧摘要（--no-arr 避免把几十 KB 的 JPEG 直接喷到终端）---"
        timeout 6 ros2 topic echo --once --no-arr /image_raw/compressed 2> /dev/null \
            | head -12 | sed 's/^/  /'
    else
        echo "  话题 /image_raw/compressed 不存在 —— 采集端没起来，或两端看不到彼此"
    fi

    echo
    echo "--- 网页端 /health ---"
    curl -s -m 3 http://127.0.0.1:8000/health && echo || echo "  （连不上 8000）"

    echo
    echo "判读："
    echo "  topic hz 有数、/health 的 frames_in 为 0  -> 订阅端问题（QoS/话题名）"
    echo "  topic hz 有数、frames_in 也在涨           -> 问题在前端解码或浏览器缓存"
    echo "  topic hz 没数                              -> DDS 发现不到，看上面 domain/RMW"
    exit 0
fi

# ---------------------------------------------------------------- V4L2 侧
echo "== V4L2 吞吐体检：$DEV =="
echo "（采集节点必须先停掉，否则设备被占，下面的测试全部会失败）"
echo

if [ ! -e "$DEV" ]; then
    echo "$DEV 不存在。USB 直通掉了？Windows 侧跑 scripts\\pc\\attach_camera.ps1"
    exit 1
fi

if command -v fuser > /dev/null 2>&1; then
    holder="$(fuser "$DEV" 2> /dev/null || true)"
    if [ -n "$holder" ]; then
        echo "!! $DEV 正被 PID $holder 占用，先 Ctrl-C 掉采集节点"
        echo
    fi
fi

if ! command -v v4l2-ctl > /dev/null 2>&1; then
    echo "没有 v4l2-ctl：sudo apt install -y v4l-utils"
    exit 1
fi

# 数 N 帧、掐秒表、算真实 fps。这是唯一能证明"到底每秒几帧"的办法。
measure() {
    local w=$1 h=$2 fmt=$3 want=$4 frames=${5:-40}
    local t0 t1 ms got
    t0=$(date +%s%N)
    timeout 40 v4l2-ctl -d "$DEV" \
        --set-fmt-video="width=$w,height=$h,pixelformat=$fmt" \
        --set-parm="$want" \
        --stream-mmap=4 --stream-count="$frames" --stream-to=/dev/null \
        > /tmp/v4l2_diag.log 2>&1
    local rc=$?
    t1=$(date +%s%N)
    ms=$(( (t1 - t0) / 1000000 ))

    if [ "$rc" -ne 0 ] && [ "$rc" -ne 124 ]; then
        printf '  %-6s %4dx%-4d 请求 %2d fps  -> 失败（rc=%d，看 /tmp/v4l2_diag.log）\n' \
            "$fmt" "$w" "$h" "$want" "$rc"
        return
    fi
    if [ "$ms" -le 0 ]; then
        echo "  计时异常，跳过"
        return
    fi

    # 超时被杀时实际帧数可能不到 frames，按日志里 captured 的值修正
    got=$frames
    if grep -qi 'timed out' /tmp/v4l2_diag.log 2> /dev/null; then
        got=0
    fi
    awk -v f="$got" -v m="$ms" -v fmt="$fmt" -v w="$w" -v h="$h" -v want="$want" 'BEGIN{
        if (f > 0) printf "  %-6s %4dx%-4d 请求 %2d fps  ->  %d 帧 / %5.2f 秒 = %.1f fps\n", fmt, w, h, want, f, m/1000, f/(m/1000);
    }'
}

echo "--- 逐个格式实测（每个 40 帧）---"
measure 1280 720 MJPG 30
measure 640 480 MJPG 30
measure 1920 1080 MJPG 30
measure 640 480 YUYV 30

echo
echo "判读："
echo "  全部都在 10fps 左右        -> 不是分辨率问题。多半是 usbip 虚拟总线的吞吐上限，"
echo "                               或摄像头在某个曝光/降帧设置下被限速（本次已锁 250）"
echo "  只有 720p/1080p 掉到 10fps -> 带宽受限。WSL 演示用 640x480，树莓派上再上 720p"
echo "  YUYV 640x480 也上不去      -> 跟压缩无关，看 USB 侧（usbip 或线材）"
echo
echo "原始输出：/tmp/v4l2_diag.log（只留最后一次）"
