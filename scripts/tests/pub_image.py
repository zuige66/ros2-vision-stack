#!/usr/bin/env python3
"""把一张本地图片按固定帧率发到 /image_raw/compressed。

用途：摄像头不在手上（或者只想验检测/推流）时，用一张已知内容的照片代替摄像头。
比 fake_cam.py 更贴近真实场景——合成棋盘格检不出任何东西，这张照片能。

    # 终端 A：发图
    python3 scripts/tests/pub_image.py docs/images/lan-view.jpg 5

    # 终端 B：网页节点开检测
    bash scripts/wsl/03_run_viewer.sh -p model:=$HOME/yolov8n.pt

    # 终端 C：不打开浏览器也能看检测结果
    python3 -c "
    import asyncio, json, struct, aiohttp
    async def m():
        async with aiohttp.ClientSession() as s:
            async with s.ws_connect('ws://127.0.0.1:8000/ws') as ws:
                for _ in range(3):
                    d = (await ws.receive()).data
                    n = struct.unpack('<I', d[:4])[0]
                    h = json.loads(d[4:4+n])
                    print(h['n'], [(x['name'], x['conf']) for x in h['dets']], h['infer_ms'])
    asyncio.run(m())"

注意：它和真摄像头**不能同时发**——同一个话题两个发布者，画面会来回跳。
要先停掉采集节点（或把采集节点换到别的话题）。
"""

import sys
import time

import cv2
import rclpy
from rclpy.node import Node
from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import CompressedImage


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2

    path = sys.argv[1]
    fps = float(sys.argv[2]) if len(sys.argv) > 2 else 5.0

    img = cv2.imread(path)
    if img is None:
        print(f"读不了 {path}", file=sys.stderr)
        return 1
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
    if not ok:
        print("JPEG 编码失败", file=sys.stderr)
        return 1

    rclpy.init()
    node = Node("image_republisher")
    # 必须和采集节点同口径：BEST_EFFORT + KEEP_LAST(1)，
    # 否则 viewer 那边订阅的是 best_effort，两边 QoS 不兼容就收不到。
    qos = QoSProfile(
        history=HistoryPolicy.KEEP_LAST,
        depth=1,
        reliability=ReliabilityPolicy.BEST_EFFORT,
    )
    pub = node.create_publisher(CompressedImage, "/image_raw/compressed", qos)

    msg = CompressedImage()
    msg.format = "jpeg"
    msg.data = buf.tobytes()
    msg.header.frame_id = "camera_optical_frame"

    h, w = img.shape[:2]
    print(f"{path}  {w}x{h}  {len(msg.data)} 字节  {fps:g} fps  -> /image_raw/compressed")
    print("Ctrl-C 停。注意：不要和真摄像头同时发。")

    period = 1.0 / fps
    try:
        while rclpy.ok():
            msg.header.stamp = node.get_clock().now().to_msg()
            pub.publish(msg)
            time.sleep(period)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
