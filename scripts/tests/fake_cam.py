#!/usr/bin/env python3
"""合成帧源：没有可用摄像头时，照样能把 ROS 2 → 网页这一段跑通。

为什么需要它（两个都很现实）：

1. **WSL 走 usbip 时画面是坏的**。等时传输丢字节、内核还不置
   V4L2_BUF_FLAG_ERROR，节点已经在挡坏帧，但剩下来的帧仍然有撕裂。
   这时候想知道"网页那条路到底通不通"，就必须有一个源头是干净的。
2. **树莓派演示要兜底**。真机临时掉链子（没插好、被别的进程占了、
   USB 线松了），30 秒内切到这个源，整条链路的演示还能继续。

它**故意不和采集节点同时跑**：同一个话题两个发布者，画面会来回跳。

画面是这么设计的，每一块都有明确用途：

    棋盘格       看撕裂/错位——相邻格 40px，错一个 MCU 就能看出来
    移动竖条     看卡顿——正常 30fps 时每帧右移 8px，一跳一大截就是丢帧
    FRAME 计数   看丢帧——数字不连续就是真丢了，不用猜
    渐变色条     看颜色通道——BGR 装反了，红蓝会互换，一眼可见
    时钟/耗时    看延迟——和终端里的时间对一下就知道端到端多久

用法（另开一个终端跑 cam_viewer，然后）：

    # 直接跑（默认 1280x720@30，发到 /image_raw/compressed）
    source /opt/ros/humble/setup.bash
    export ROS_LOCALHOST_ONLY=1
    python3 scripts/tests/fake_cam.py

    # 想看低分辨率是否更流畅
    python3 scripts/tests/fake_cam.py --size 640x480 --fps 15

    # 回放一张真图（比如 09_dump_frame.py 从摄像头抓下来的）
    python3 scripts/tests/fake_cam.py --image _frames/usbcam_frame_0.jpg

只用 CPU、只依赖 python3-opencv（apt 装的就有），不碰 torch。
"""

import argparse
import sys
import time

try:
    import cv2
    import numpy as np
except ImportError as exc:
    raise SystemExit(
        '缺少 OpenCV/numpy，先装：sudo apt install -y python3-opencv\n'
        f'（原始错误：{exc}）') from exc

try:
    import rclpy
    from rclpy.node import Node
    from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
    from sensor_msgs.msg import CompressedImage
except ImportError as exc:
    raise SystemExit(
        '缺少 rclpy，先 source ROS 环境：source /opt/ros/humble/setup.bash\n'
        f'（原始错误：{exc}）') from exc


FONT = cv2.FONT_HERSHEY_SIMPLEX


def make_pattern(w, h, idx, elapsed, fps_target):
    """画一帧测试图。纯函数，不碰 ROS，方便单独验。"""
    # 底色用深灰而不是纯黑：真摄像头的黑电平不会这么干净，
    # 纯黑会让"画面上有没有内容"难以判断。
    img = np.full((h, w, 3), 18, dtype=np.uint8)

    # 棋盘格：40px 一格，错开一个块就是明显的错位证据
    cell = 40
    light = np.array((46, 46, 46), dtype=np.uint8)
    for y in range(0, h, cell):
        for x in range(0, w, cell):
            if ((x // cell) + (y // cell)) % 2 == 0:
                img[y:y + cell, x:x + cell] = light

    # 移动竖条：位置由帧号直接决定，所以"帧号连续"和"竖条连续"是一致的
    bar_w = max(6, w // 80)
    bar_x = (idx * 8) % max(1, w - bar_w)
    img[:, bar_x:bar_x + bar_w] = (60, 200, 240)

    # 底部渐变色条：BGR 通道装反时红蓝互换
    strip_h = max(18, h // 18)
    for x in range(w):
        t = x / max(1, w - 1)
        img[h - strip_h:, x] = (255 * t, 255 * (1 - abs(t - 0.5) * 2), 255 * (1 - t))

    # 中央准星：画面缩放/裁切出问题时位置会偏
    cx, cy = w // 2, h // 2
    arm = max(10, min(w, h) // 14)
    cv2.line(img, (cx - arm, cy), (cx + arm, cy), (255, 255, 255), 2)
    cv2.line(img, (cx, cy - arm), (cx, cy + arm), (255, 255, 255), 2)
    cv2.circle(img, (cx, cy), arm, (255, 255, 255), 2)

    # 文字统一放在左上，深色底块压一层，避免棋盘格吃掉笔画
    pad = max(8, h // 60)
    fs = max(0.5, min(w, h) / 900.0)
    th = max(1, int(round(fs * 2)))
    lines = [
        f'FRAME {idx:07d}',
        f'{w}x{h}  {fps_target:.0f}fps target',
        f'elapsed {elapsed:8.2f}s',
    ]
    box_h = int(len(lines) * (fs * 34 + pad))
    box_w = int(max(len(s) for s in lines) * fs * 17 + pad * 2)
    cv2.rectangle(img, (pad, pad), (pad + box_w, pad + box_h), (10, 10, 10), -1)
    for i, s in enumerate(lines):
        y = pad + int((i + 0.82) * (fs * 34))
        cv2.putText(img, s, (pad * 2, y), FONT, fs, (240, 240, 240), th, cv2.LINE_AA)

    return img


def load_still(path, w, h):
    """把一张静态图铺成和 --size 一致的尺寸；读不到就返回 None。"""
    img = cv2.imread(path, cv2.IMREAD_COLOR)
    if img is None:
        return None
    if (img.shape[1], img.shape[0]) != (w, h):
        img = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA)
    return img


class FakeCam(Node):

    def __init__(self, args):
        super().__init__('fake_cam')
        self.args = args
        self.pub = self.create_publisher(
            CompressedImage, args.topic, self._qos())
        self.still = load_still(args.image, *args.size) if args.image else None
        if args.image and self.still is None:
            self.get_logger().warn(f'读不到 {args.image}，改用测试图')
        self.params = [int(cv2.IMWRITE_JPEG_QUALITY), args.quality]
        self.get_logger().info(
            f'合成帧源 -> {args.topic}  {args.size[0]}x{args.size[1]} '
            f'@{args.fps:.0f}fps  quality={args.quality}'
            f'{"  回放 " + args.image if self.still is not None else ""}')

    @staticmethod
    def _qos():
        # 必须 BEST_EFFORT + KEEP_LAST(1)，和真采集节点一字不差。
        # 用默认的 RELIABLE 深队列，cam_viewer 那种 BEST_EFFORT 订阅者是能
        # 收，但一卡就积压，看到的全是几秒前的旧帧——测出来的"通"是假的。
        return QoSProfile(
            depth=1, history=HistoryPolicy.KEEP_LAST,
            reliability=ReliabilityPolicy.BEST_EFFORT)

    def run(self):
        w, h = self.args.size
        period = 1.0 / self.args.fps
        n_sent = 0
        n_bytes = 0
        t_start = time.monotonic()
        next_tick = t_start
        stat_t = t_start

        while rclpy.ok() and (self.args.frames <= 0 or n_sent < self.args.frames):
            elapsed = time.monotonic() - t_start
            if self.still is not None:
                img = self.still.copy()
            else:
                img = make_pattern(w, h, n_sent, elapsed, self.args.fps)

            ok, buf = cv2.imencode('.jpg', img, self.params)
            if not ok:
                self.get_logger().error('JPEG 编码失败')
                break

            msg = CompressedImage()
            msg.header.stamp = self.get_clock().now().to_msg()
            msg.header.frame_id = 'fake_camera'
            msg.format = 'jpeg'
            msg.data = buf.tobytes()
            self.pub.publish(msg)

            n_sent += 1
            n_bytes += len(msg.data)

            # 按绝对时刻排程，不用"发完再 sleep(1/fps)"：后者每帧都把
            # 编码耗时的误差累加进去，10 秒后能偏出好几帧。
            next_tick += period
            slack = next_tick - time.monotonic()
            if slack > 0:
                time.sleep(slack)
            elif slack < -1.0:
                # 已经落后 1 秒以上（比如刚被调度器挂起），重新对齐。
                # 不这么做会连续快发补帧，把下游冲积压，反而更难判读。
                next_tick = time.monotonic()

            now = time.monotonic()
            if now - stat_t >= 5.0:
                dt = now - stat_t
                self.get_logger().info(
                    f'{n_sent / (now - t_start):.1f} fps 累计 | '
                    f'{n_bytes / 1024.0 / dt:.0f} KB/s | 已发 {n_sent} 帧')
                n_bytes = 0
                stat_t = now

        self.get_logger().info(f'结束，共发出 {n_sent} 帧')


def parse_size(text):
    try:
        w, h = text.lower().split('x')
        w, h = int(w), int(h)
    except ValueError:
        raise argparse.ArgumentTypeError('尺寸要写成 1280x720 这种形式')
    if w < 16 or h < 16 or w % 2 or h % 2:
        raise argparse.ArgumentTypeError('宽高要 >= 16 且为偶数（JPEG 要求）')
    return w, h


def main():
    ap = argparse.ArgumentParser(
        description='合成帧源：往 /image_raw/compressed 发测试图，不碰摄像头')
    ap.add_argument('--topic', default='/image_raw/compressed')
    ap.add_argument('--size', type=parse_size, default=(1280, 720),
                    help='WxH，默认 1280x720')
    ap.add_argument('--fps', type=float, default=30.0)
    ap.add_argument('--quality', type=int, default=80, help='JPEG 质量，默认 80')
    ap.add_argument('--image', default='', help='回放这张图（不存在则用测试图）')
    ap.add_argument('--frames', type=int, default=0, help='发这么多帧就退出，0=不限')
    args = ap.parse_args()

    rclpy.init()
    node = FakeCam(args)
    try:
        node.run()
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
