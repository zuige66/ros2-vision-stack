#!/usr/bin/env python3
"""抓几帧真数据下来，看 JPEG 到底哪里坏了。

为什么要这个：画面上出现撕裂光靠猜没用。一张 JPEG 坏，只有三种可能，
而它们的修法完全不同：

  1. 尾部被截断     —— 数据以 FFD8 开头但不以 FFD9 结尾（丢了尾巴）
  2. 中间丢字节     —— 头尾都对，但中间少了数据，解码器错位后产生色块
  3. 里面套着别人   —— 一帧里出现多个 FFD8（帧边界没对齐，粘了上一帧的尾巴）

用法（先起采集节点，另开终端）：

    source /opt/ros/humble/setup.bash
    export ROS_LOCALHOST_ONLY=1
    python3 scripts/wsl/09_dump_frame.py

帧会存到仓库里的 _frames/（已被 .gitignore 忽略），用 OUT_DIR= 可以改。
"""

import os
import sys
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import CompressedImage

TOPIC = '/image_raw/compressed'
N = int(sys.argv[1]) if len(sys.argv) > 1 else 5

# 默认存到仓库里的 _frames/；在旧 WSL 环境下优先 Windows 侧可见目录。
_REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
_WIN_DIR = '/mnt/d/Workplace/robot/_frames'
OUT_DIR = os.environ.get('OUT_DIR') or (
    _WIN_DIR if os.path.isdir('/mnt/d/Workplace/robot') else os.path.join(_REPO, '_frames'))


def sof_size(b):
    """从 SOF 段里读宽高。返回 (w, h)，找不到返回 (0, 0)。"""
    i = 2
    n = len(b)
    while i + 9 < n:
        if b[i] != 0xFF:
            i += 1
            continue
        m = b[i + 1]
        if m in (0xD8, 0xD9) or 0xD0 <= m <= 0xD7:
            i += 2
            continue
        seg = (b[i + 2] << 8) | b[i + 3]
        if m in (0xC0, 0xC1, 0xC2):
            return (b[i + 7] << 8) | b[i + 8], (b[i + 5] << 8) | b[i + 6]
        if seg < 2:
            break
        i += 2 + seg
    return 0, 0


def main():
    rclpy.init()
    node = Node('frame_dump')
    frames = []

    def cb(msg):
        if len(frames) < N:
            frames.append(bytes(msg.data))

    # 必须用 BEST_EFFORT：发布端是 BEST_EFFORT，RELIABLE 的订阅者跟它不兼容，
    # DDS 会直接拒绝匹配（日志里报 "incompatible QoS ... RELIABILITY"），
    # 一帧都收不到。rclpy 的默认 QoS 是 RELIABLE，所以这里必须显式指定。
    qos = QoSProfile(depth=10, reliability=ReliabilityPolicy.BEST_EFFORT)
    node.create_subscription(CompressedImage, TOPIC, cb, qos)
    node.get_logger().info(f'等最多 {N} 帧（10 秒超时）…')

    t0 = time.time()
    while len(frames) < N and time.time() - t0 < 10.0 and rclpy.ok():
        rclpy.spin_once(node, timeout_sec=0.3)

    if not frames:
        print('\n一帧都没收到。检查：采集节点在跑吗？ROS_LOCALHOST_ONLY 两端一致吗？')
        return 1

    print(f'\n收到 {len(frames)} 帧，逐帧分析：\n')
    os.makedirs(OUT_DIR, exist_ok=True)
    bad_tail = bad_head = multi_sof = 0

    for i, b in enumerate(frames):
        path = os.path.join(OUT_DIR, f'usbcam_frame_{i}.jpg')
        with open(path, 'wb') as f:
            f.write(b)

        head_ok = b[:2] == b'\xff\xd8'
        tail_ok = b[-2:] == b'\xff\xd9'
        n_sof8 = b.count(b'\xff\xd8')
        w, h = sof_size(b)

        if not head_ok:
            bad_head += 1
        if not tail_ok:
            bad_tail += 1
        if n_sof8 > 1:
            multi_sof += 1

        print(f'帧 {i}: {len(b):7d} 字节  SOF={w}x{h}')
        print(f'        头 FFD8={"OK" if head_ok else "坏"}  '
              f'尾 FFD9={"OK" if tail_ok else "缺！"}  '
              f'FFD8 出现 {n_sof8} 次  实际末尾={b[-2:].hex()}')
        print(f'        {path}')

        # 交给 OpenCV 解一次，看能不能解出完整图像
        try:
            import cv2
            import numpy as np  # noqa: F401
            img = cv2.imdecode(np.frombuffer(b, dtype='uint8'), cv2.IMREAD_COLOR)
            if img is None:
                print('        cv2 解码：失败（数据不可用）')
            else:
                print(f'        cv2 解码：OK，shape={img.shape}')
        except ImportError:
            print('        cv2 不可用，跳过解码测试')
        print()

    print('=' * 60)
    print(f'损坏统计：尾部截断 {bad_tail}/{len(frames)}，'
          f'头部坏 {bad_head}/{len(frames)}，一帧多个 FFD8 {multi_sof}/{len(frames)}')
    print()
    if bad_tail:
        print('判读：多数帧缺 FFD9 -> 传输把尾部丢了（链路/驱动丢最后几个包）')
        print('      对策：降分辨率、降帧率，或换到真实 USB 口（树莓派）')
    elif multi_sof:
        print('判读：一帧里多个 FFD8 -> 帧边界没对齐，缓冲里粘了上一帧的尾巴')
        print('      对策：查 bytesused 是否可信，或驱动把两帧塞进了同一个缓冲')
    elif bad_head:
        print('判读：头部就坏了 -> 数据根本没从正确位置开始，查 mmap 偏移')
    else:
        print(f'判读：头尾都完整。那撕裂不是"丢字节"，而是解码器看到的位流本身有问题。')
        print(f'      下一步：用 Windows 看图软件打开 {OUT_DIR} 里的 jpg 对比。')
        print('      如果看图软件显示正常 -> 问题在我们的推流/前端；')
        print('      如果也撕裂 -> 数据从驱动出来就是坏的，问题在 usbip 或摄像头。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
