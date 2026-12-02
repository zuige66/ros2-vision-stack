#!/usr/bin/env python3
"""实时对焦评分：边拧镜头边看数字，比眯着眼睛猜"清楚了一点没有"靠谱。

为什么需要它 —— 人对"稍微清楚一点"极不敏感，尤其戴着模糊基线一路拧过去时，
会觉得"好像一直差不多"。但把清晰度量化成 Laplacian 方差之后，峰值位置
一眼就能看出来：模糊画面方差个位数，合焦瞬间会跳到几百。

判据（同一颗摄像头、同一场景下的相对值，不是绝对值）：

    < 20      基本没焦，别怀疑链路了，先拧镜头/撕膜
    20 ~ 80   有点焦但还软，继续微调
    80 ~ 200  可用，能看清轮廓和文字
    > 200     合焦

用法（采集节点在跑，另开一个终端）：

    python3 scripts/wsl/11_focus_check.py
    python3 scripts/wsl/11_focus_check.py --roi 0.25        # 只看中心一小块，更敏感
    python3 scripts/wsl/11_focus_check.py --save ~/best.jpg # 分数创新高时自动存图

它不发布任何东西、不占用设备，可以和服务端同时开着。
"""

import argparse
import os
import signal
import sys
import time

import cv2
import numpy as np

try:
    import rclpy
    from rclpy.node import Node
    from rclpy.qos import QoSProfile, ReliabilityPolicy, HistoryPolicy
    from rclpy.executors import ExternalShutdownException
    from sensor_msgs.msg import CompressedImage
except ImportError as exc:  # noqa: BLE001
    raise SystemExit(
        '缺 ROS 2 的 Python 环境，先 source /opt/ros/humble/setup.bash\n'
        f'（原始错误：{exc}）') from exc


def bar(score, scale):
    """把分数画成 40 格的条，方便肉眼看峰值。"""
    n = int(max(0.0, min(1.0, score / scale)) * 40)
    return '█' * n + '·' * (40 - n)


def verdict(score):
    if score < 20:
        return '没焦'
    if score < 80:
        return '偏软'
    if score < 200:
        return '可用'
    return '合焦'


class FocusChecker(Node):
    def __init__(self, args):
        super().__init__('focus_check')
        self.args = args
        self.best = 0.0
        self.count = 0
        self.t0 = time.time()
        self.fps = 0.0
        # 必须和采集端一致：RELIABLE 会积压旧帧，看到的永远是延迟的画面，
        # 拧镜头时反馈会慢好几秒，根本没法调。
        qos = QoSProfile(
            reliability=ReliabilityPolicy.BEST_EFFORT,
            history=HistoryPolicy.KEEP_LAST,
            depth=1)
        self.create_subscription(
            CompressedImage, args.topic, self.on_frame, qos)
        print(f'订阅 {args.topic}，中心 ROI {args.roi:.0%}；'
              f'现在开始拧镜头，看分数往上走。')

    def on_frame(self, msg):
        buf = np.frombuffer(bytes(msg.data), dtype=np.uint8)
        img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        if img is None:
            return

        h, w = img.shape[:2]
        # 只算中心一块：对焦时人眼也是盯中心，边缘的暗角和畸变会拉低分数、
        # 让峰值变得不明显。
        ch, cw = int(h * self.args.roi), int(w * self.args.roi)
        y0, x0 = (h - ch) // 2, (w - cw) // 2
        roi = img[y0:y0 + ch, x0:x0 + cw]
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)

        # 各向同性 3x3 拉普拉斯：对焦糊掉的正是高频，方差掉得最直观。
        score = float(cv2.Laplacian(gray, cv2.CV_64F).var())

        self.count += 1
        elapsed = time.time() - self.t0
        if elapsed >= 1.0:
            self.fps = self.count / elapsed
            self.count = 0
            self.t0 = time.time()

        mark = ''
        if score > self.best * 1.10 and score > 30:
            self.best = score
            mark = '  ← 新高'
            if self.args.save:
                cv2.imwrite(os.path.expanduser(self.args.save), img)

        line = (f'{score:8.1f}  {bar(score, self.args.scale)}  {verdict(score):4s}'
                f'  {self.fps:4.1f}fps  最好 {self.best:6.1f}{mark}')
        print('\r' + line + '   ', end='', flush=True)


def main():
    p = argparse.ArgumentParser(description='实时对焦评分（Laplacian 方差）')
    p.add_argument('--topic', default='/image_raw/compressed')
    p.add_argument('--roi', type=float, default=0.5,
                   help='中心取样比例，0.25 更敏感，1.0 用整幅（默认 0.5）')
    p.add_argument('--scale', type=float, default=300.0,
                   help='进度条满格对应的分数（默认 300，按场景对比度调）')
    p.add_argument('--save', default='',
                   help='分数创新高时把该帧存到这个路径')
    args = p.parse_args()

    rclpy.init()
    node = FocusChecker(args)
    # rclpy 只接管了 SIGINT；超时命令/关闭终端来的是 SIGTERM，
    # 不处理的话会甩一整屏 ExternalShutdownException 回溯，把分数盖掉。
    signal.signal(signal.SIGTERM,
                  lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        print(f'\n峰值 {node.best:.1f}（{verdict(node.best)}）')
    finally:
        node.destroy_node()
        try:
            rclpy.shutdown()
        except Exception:  # noqa: BLE001
            pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
