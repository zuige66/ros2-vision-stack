"""网页端预览节点：订阅 CompressedImage -> HTTP + WebSocket -> 浏览器 canvas。

线程布局（和参考项目一致，理由见 docs/设计说明.md）：

    ROS 执行器线程   只订阅、只把最新一帧塞进槽位，立刻返回
    推理 worker      取帧 -> （可选）YOLO 推理 -> 写输出槽 + 版本号+1
    aiohttp 线程     每个连接每 5ms 查一次版本号，变了就推

为什么不在回调里推理：回调跑在 executor 上，推理一次十几毫秒，
期间消息只能排队，延迟会越堆越高。回调里只做一件事——覆盖最新帧。

为什么检测是可选的：没有 ultralytics / 没有权重时，节点照样能当纯预览用，
只是不画框。这样"先把链路跑通"和"加检测"两件事解耦，出问题好定位。
"""

import asyncio
import json
import os
import struct
import threading
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import CompressedImage

try:
    from aiohttp import web
except ImportError as exc:  # pragma: no cover - 环境没装依赖时给出可执行的提示
    raise SystemExit(
        '缺少 aiohttp，先装：sudo apt install -y python3-aiohttp\n'
        '（或 pip install aiohttp）') from exc


def jpeg_size(buf):
    """从 JPEG 的 SOF 段里读宽高，避免为了拿尺寸去完整解码一帧。"""
    n = len(buf)
    if n < 4 or buf[0] != 0xFF or buf[1] != 0xD8:
        return 0, 0
    i = 2
    while i + 9 < n:
        if buf[i] != 0xFF:
            i += 1
            continue
        marker = buf[i + 1]
        # 无载荷的标记
        if marker == 0xD8 or marker == 0xD9 or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        seg_len = (buf[i + 2] << 8) | buf[i + 3]
        # SOF0/1/2/3/5/6/7/9/10/11/13/14/15 都带图像尺寸
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6,
                      0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            h = (buf[i + 5] << 8) | buf[i + 6]
            w = (buf[i + 7] << 8) | buf[i + 8]
            return w, h
        if seg_len < 2:
            break
        i += 2 + seg_len
    return 0, 0


class ViewerNode(Node):

    def __init__(self):
        super().__init__('cam_viewer')

        self.topic = self.declare_parameter(
            'topic', '/image_raw/compressed').value
        self.model_path = self.declare_parameter('model', '').value
        self.imgsz = self.declare_parameter('imgsz', 640).value
        self.conf = self.declare_parameter('conf', 0.4).value
        self.iou = self.declare_parameter('iou', 0.7).value
        # 用逗号分隔的字符串而不是整型数组：YAML 里的空数组 "[]" 在 ROS 2
        # 里是"元素类型未知的空数组"，declare_parameter 会因类型无法推断而报错。
        classes_csv = self.declare_parameter('classes_csv', '').value
        self.classes = [
            int(x) for x in str(classes_csv).replace(' ', '').split(',') if x
        ]
        self.threads = self.declare_parameter('threads', 4).value
        self.port = self.declare_parameter('port', 8000).value
        self.bind = self.declare_parameter('bind', '0.0.0.0').value

        self._cond = threading.Condition()
        self._raw = None            # (jpeg bytes, lat_ms, recv_wall)
        self._raw_seq = 0
        self._out = None            # (jpeg bytes, header bytes)
        self._version = 0
        self._stopping = False
        self._model = None
        self._detector_error = ''
        self._frames_in = 0
        self._frames_out = 0
        self._infer_ms = 0.0
        self._push_times = []
        self._t0 = time.time()

        # BEST_EFFORT + depth 1：和发布端保持一致，只留最新一帧。
        qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT)
        self.create_subscription(
            CompressedImage, self.topic, self._on_image, qos)

        self.get_logger().info(
            f'订阅 {self.topic}（BEST_EFFORT, depth=1），网页端口 {self.port}')

        # 每 5 秒自检一次：一帧都没收到就把原因和下一步直接打到终端。
        # 没有这个的话，页面上只有"等待第一帧"，终端里一片安静，无从下手。
        self.create_timer(5.0, self._watch_first_frame)

    def _watch_first_frame(self):
        if self._frames_in > 0:
            return
        self.get_logger().warn(
            f'已连接但还没收到任何 {self.topic} 的消息。依次排查：\n'
            '      1) 采集节点在跑吗？新终端里 ros2 topic list 看有没有这个话题\n'
            '      2) 两端 ROS_DOMAIN_ID 是否一致（默认都是 0）\n'
            '      3) WSL 的 mirrored 网络模式下 lo 组播常常不通：\n'
            '         两个终端都 export ROS_LOCALHOST_ONLY=1 再重启节点',
            throttle_duration_sec=10.0)

    # ---------- 订阅回调：只存帧，不做任何耗时操作 ----------

    def _on_image(self, msg):
        # msg.data 是 array('B')，转成 bytes 才能安全地跨线程持有
        jpeg = bytes(msg.data)
        if not jpeg:
            return

        # 第一帧单独打一次：这是"订阅真的通了"的唯一直接证据。
        # 没有它的话，页面没画面时无法区分"没收到"和"收到了没渲染"。
        if self._frames_in == 0:
            self.get_logger().info(f'收到第一帧：{len(jpeg)} 字节，开始推流')

        stamp = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
        now_wall = time.time()
        # 跨机延迟要求两端时钟同步，否则这个数字没有意义（见 README）。
        # 时间戳缺失时给 -1 而不是 0：0 会被前端显示成"延迟 0.0ms"，
        # 看起来像测准了，其实根本没测。
        lat_ms = (now_wall - stamp) * 1000.0 if stamp > 0 else -1.0

        with self._cond:
            self._raw = (jpeg, lat_ms, now_wall)
            self._raw_seq += 1
            self._frames_in += 1
            self._cond.notify()

    # ---------- 检测模型（可选） ----------

    def load_detector(self):
        """尝试加载 YOLO；失败不致命，退化成纯预览。"""
        if not self.model_path:
            self.get_logger().info('model 为空，纯预览模式（不画框）')
            return

        path = os.path.expanduser(self.model_path)
        if not os.path.exists(path):
            self.get_logger().warn(
                f'权重不存在：{path}，退化为纯预览。'
                '需要检测就先跑 scripts/fetch_model.sh')
            return

        try:
            import torch
            from ultralytics import YOLO

            torch.set_num_threads(max(1, int(self.threads)))
            self._model = YOLO(path)
            # 预热一次，把首帧的模型初始化开销挪到启动阶段
            import numpy as np
            warm = np.zeros((self.imgsz, self.imgsz, 3), dtype=np.uint8)
            self._model.predict(warm, imgsz=self.imgsz, verbose=False)
            self.get_logger().info(
                f'检测已启用：{path}（imgsz={self.imgsz}, threads={self.threads}）')
        except Exception as exc:  # noqa: BLE001 - 任何异常都退化为纯预览
            self._model = None
            self._detector_error = str(exc)
            self.get_logger().warn(f'加载检测模型失败，退化为纯预览：{exc}')

    def _infer(self, jpeg):
        import cv2
        import numpy as np

        buf = np.frombuffer(jpeg, dtype=np.uint8)
        img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        if img is None:
            return [], 0, 0

        results = self._model.predict(
            img,
            imgsz=self.imgsz,
            conf=self.conf,
            iou=self.iou,
            classes=self.classes or None,
            verbose=False,
        )
        h, w = img.shape[:2]
        dets = []
        if results:
            boxes = results[0].boxes
            names = results[0].names
            if boxes is not None and len(boxes) > 0:
                xyxy = boxes.xyxy.cpu().numpy()
                clss = boxes.cls.cpu().numpy()
                confs = boxes.conf.cpu().numpy()
                for (x1, y1, x2, y2), c, p in zip(xyxy, clss, confs):
                    dets.append({
                        'x1': round(float(x1), 1),
                        'y1': round(float(y1), 1),
                        'x2': round(float(x2), 1),
                        'y2': round(float(y2), 1),
                        'cls': int(c),
                        'name': names.get(int(c), str(int(c))),
                        'conf': round(float(p), 3),
                    })
        return dets, w, h

    # ---------- worker：把输入槽加工成输出槽 ----------

    def start_worker(self):
        self._worker_thread = threading.Thread(
            target=self._worker, name='infer-worker', daemon=True)
        self._worker_thread.start()

    def _worker(self):
        last_seq = 0
        while not self._stopping:
            with self._cond:
                while self._raw_seq == last_seq and not self._stopping:
                    self._cond.wait(0.5)
                if self._stopping:
                    return
                jpeg, lat_ms, _ = self._raw
                last_seq = self._raw_seq

            dets, w, h, infer_ms = [], 0, 0, 0.0
            if self._model is not None:
                t0 = time.perf_counter()
                try:
                    dets, w, h = self._infer(jpeg)
                except Exception as exc:  # noqa: BLE001
                    self.get_logger().warn(
                        f'推理失败（这一帧跳过）：{exc}', throttle_duration_sec=5.0)
                infer_ms = (time.perf_counter() - t0) * 1000.0
                self._infer_ms = infer_ms

            if w == 0 or h == 0:
                w, h = jpeg_size(jpeg)

            header = {
                'w': w,
                'h': h,
                # 单帧字节数：前端用它算真实码率和 JPEG 体积。
                # 同一个 720p 场景，37KB 和 200KB 的区别基本就是"糊"与"清楚"，
                # 这是不看画面也能判断画面质量的一个硬指标。
                'bytes': len(jpeg),
                'det': self._model is not None,
                'dets': dets,
                'infer_ms': round(infer_ms, 2),
                'lat_ms': round(lat_ms, 2),
                'n': len(dets),
                'fps': round(self.push_fps(), 1),
            }
            header_bytes = json.dumps(header, separators=(',', ':')).encode()

            with self._cond:
                self._out = (jpeg, header_bytes)
                self._version += 1
                self._frames_out += 1
                now = time.monotonic()
                self._push_times.append(now)
                if len(self._push_times) > 40:
                    del self._push_times[0]

    def push_fps(self):
        if len(self._push_times) < 2:
            return 0.0
        span = self._push_times[-1] - self._push_times[0]
        if span <= 0:
            return 0.0
        return (len(self._push_times) - 1) / span

    # ---------- 供 HTTP 线程读取 ----------

    def snapshot(self):
        with self._cond:
            if self._out is None:
                return None, None, -1
            return self._out[0], self._out[1], self._version

    def health(self):
        with self._cond:
            return {
                'frames_in': self._frames_in,
                'frames_out': self._frames_out,
                'version': self._version,
                'fps': round(self.push_fps(), 1),
                'infer_ms': round(self._infer_ms, 2),
                'detector': self._model is not None,
                'detector_error': self._detector_error,
                'topic': self.topic,
                # 前端用它显示"服务端丢弃"：worker 只取最新一帧，
                # frames_in - frames_out 就是被合并掉的帧数。
                'dropped': max(0, self._frames_in - self._frames_out),
                'uptime_s': round(time.time() - self._t0, 1),
                'bind': self.bind,
                'port': self.port,
            }

    def shutdown(self):
        with self._cond:
            self._stopping = True
            self._cond.notify_all()


class WebServer(threading.Thread):
    """aiohttp 跑在独立线程，避免和 rclpy.spin 抢同一个事件循环。"""

    def __init__(self, node, page_provider):
        super().__init__(name='http-server', daemon=True)
        self.node = node
        self.page_provider = page_provider

    def run(self):
        asyncio.run(self._serve())

    async def _serve(self):
        app = web.Application()
        app.router.add_get('/', self._index)
        app.router.add_get('/ws', self._ws)
        app.router.add_get('/health', self._health)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        site = web.TCPSite(runner, self.node.bind, self.node.port)
        await site.start()
        # 0.0.0.0 是"监听所有网卡"，不能直接粘进浏览器。
        host = 'localhost' if self.node.bind in ('0.0.0.0', '::', '') \
            else self.node.bind
        self.node.get_logger().info(
            f'网页已就绪，在浏览器打开：http://{host}:{self.node.port}'
            '（不会自动弹窗，需要手动输入）')
        while not self.node._stopping:  # noqa: SLF001 - 同一进程内的简单标志位
            await asyncio.sleep(0.5)
        await runner.cleanup()

    async def _index(self, request):
        # 前端是单文件，改完重启节点就该生效。不加 no-store 时浏览器会按
        # 启发式缓存旧页面，改完看不出变化，会误以为节点没重启。
        return web.Response(
            text=self.page_provider(), content_type='text/html', charset='utf-8',
            headers={'Cache-Control': 'no-store'})

    async def _health(self, request):
        return web.json_response(self.node.health())

    async def _ws(self, request):
        ws = web.WebSocketResponse(heartbeat=30.0, max_msg_size=0)
        await ws.prepare(request)

        # 只发不收的服务端收不到客户端的 CLOSE 帧：关掉标签页之后，这个
        # handler 会一直往一条已经断掉的连接里 sender，直到某次写失败才发现，
        # 期间 ws.closed 一直是 False。开一个 reader 任务把帧读空（客户端本来
        # 就不发数据），aiohttp 才能感知关闭、也才能自动回 pong。
        async def drain():
            try:
                async for _ in ws:
                    pass
            except (ConnectionResetError, asyncio.CancelledError):
                pass

        reader = asyncio.create_task(drain())

        # 二进制协议：[4B 小端头长度][JSON 头][JPEG 原图]
        # 前端拿同一帧的图与矢量框，框不可能和画面错位。
        last = -1
        try:
            while not ws.closed:
                jpeg, header, version = self.node.snapshot()
                if jpeg is None or version == last:
                    await asyncio.sleep(0.005)
                    continue
                last = version
                await ws.send_bytes(
                    struct.pack('<I', len(header)) + header + jpeg)
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            reader.cancel()
            await ws.close()
        return ws


def main(args=None):
    rclpy.init(args=args)
    node = ViewerNode()

    from ament_index_python.packages import get_package_share_directory
    page_path = os.path.join(
        get_package_share_directory('cam_viewer'), 'web', 'index.html')

    def page_provider():
        try:
            with open(page_path, 'r', encoding='utf-8') as f:
                return f.read()
        except OSError:
            return '<h1>找不到前端页面</h1><p>路径：%s</p>' % page_path

    node.load_detector()
    node.start_worker()
    WebServer(node, page_provider).start()

    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.shutdown()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
