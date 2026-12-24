"""网页端预览节点：订阅 CompressedImage -> HTTP + WebSocket -> 浏览器 canvas。

线程布局（预览与推理彻底解耦，画面不再等检测）：

    ROS 执行器线程   只订阅：覆盖最新一帧、拼帧头（带最近一次检测结果缓存）、
                     写输出槽并版本号+1，立刻返回；单帧耗时 < 1ms
    推理 worker      独立线程取最新帧做（可选）YOLO 推理，结果只写检测缓存
    aiohttp 线程     每个连接每 5ms 查一次版本号，变了就推

为什么这样改：旧实现是"取帧 -> 推理 -> 写输出槽"，推理 ~100ms 直接卡住
出帧，画面掉到 10fps 且每帧都要等推理结束才发，体感延迟 100ms 以上。
解耦后画面按采集帧率直通（可配 stream_fps 节流），检测框异步更新、最多
滞后一个推理周期；网页延迟大幅下降，检测帧率照样是模型的速度。

为什么检测是可选的：没有 ultralytics / 没有权重时，节点照样能当纯预览用，
只是不画框。这样"先把链路跑通"和"加检测"两件事解耦，出问题好定位。
"""

import asyncio
import hmac
import json
import os
import re
import socket
import struct
import subprocess
import threading
import time
import urllib.request

import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import CompressedImage

# 检测结果发回 ROS 图，别的节点才订阅得到。vision_msgs 是独立 apt 包，
# 没装就只丢这条能力（网页照常画框），不拖垮整个节点。
try:
    from vision_msgs.msg import Detection2D, Detection2DArray, ObjectHypothesisWithPose
except ImportError:
    Detection2DArray = None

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


def transcode_jpeg(jpeg, maxw=640, quality=58):
    """低带宽连接用：缩小并重编码一帧 JPEG（只在公网/慢链路按需启用）。

    云服务器/家庭上行带宽往往只有 1 Mbps 左右，720p 原始 MJPG ~55KB/帧，
    20fps 就是 ~9 Mbps，会把 frp 隧道塞满、延迟涨到几秒。公网连接改发
    小图 + 低帧率。Pi 5 上 720p→640px 编码约 5~7ms/帧，失败返回 None，
    调用方回退原图（宁可画质高也别断流）。
    """
    try:
        import cv2
        import numpy as np
    except Exception:
        return None
    try:
        img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            return None
        h, w = img.shape[:2]
        if maxw and 0 < maxw < w:
            img = cv2.resize(
                img, (maxw, max(1, round(h * maxw / w))),
                interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(
            '.jpg', img, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
        return buf.tobytes() if ok else None
    except Exception:
        return None


# ---------- V4L2 控件读写（走 v4l2-ctl） ----------
# 为什么不自己写 ioctl：这几行要的就是"改一个值"，用 CLI 一行能跑、
# 终端里能原样复现，出错时把 stderr 直接甩给前端，比包一层 struct 好排查。

_CTRL_LINE = re.compile(r'^\s*(\S+)\s+(0x[0-9a-fA-F]+)\s+\((\w+)\)\s*:\s*(.+)$')


def list_controls(device):
    r = subprocess.run(
        ['v4l2-ctl', '-d', device, '--list-ctrls'],
        capture_output=True, text=True, timeout=5)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip() or 'v4l2-ctl 读控件失败')

    ctrls = []
    for line in r.stdout.splitlines():
        m = _CTRL_LINE.match(line)
        if not m:
            continue
        name, cid, ctype, rest = m.groups()
        item = {'name': name, 'id': cid, 'type': ctype}
        for kv in rest.split():
            k, v = kv.split('=', 1) if '=' in kv else (kv, '')
            try:
                item[k] = int(v)
            except ValueError:
                item[k] = v
        ctrls.append(item)
    return ctrls


def set_control(device, name, value):
    # 名字进 argv 前先收口：只允许 V4L2 的符号名形态
    if not re.fullmatch(r'[a-z0-9_]+', name):
        raise ValueError('控件名只允许小写字母、数字、下划线')
    r = subprocess.run(
        ['v4l2-ctl', '-d', device, '-c', f'{name}={int(value)}'],
        capture_output=True, text=True, timeout=5)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip() or 'v4l2-ctl 写控件失败')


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
        # 推理线程数（ONNX Runtime / torch 都用它）。树莓派给 2：4 核里留
        # 两个核给推流、JPEG 解码和 IMU，比 4 线程只慢 ~20ms，但 CPU 从
        # 340% 降到 ~200%，画面和延迟抖动明显更小。
        self.threads = self.declare_parameter('threads', 4).value
        # 检测刷新率上限（Hz，0 = 不限，追着采集帧跑）。推理比预览慢时
        # 限制它别一直占满 CPU；树莓派上 8fps 足够跟手，框滞后 ~100ms。
        self.det_fps = float(
            self.declare_parameter('det_fps', 0.0).value)
        self.port = self.declare_parameter('port', 8000).value
        self.bind = self.declare_parameter('bind', '0.0.0.0').value
        # 预览推流帧率上限（0 = 每个采集帧都推）。采集 30fps 时设 20 可省
        # 约 1/3 带宽；画面只发最新帧，不会因为节流而积压。
        self.stream_fps = float(
            self.declare_parameter('stream_fps', 20.0).value)
        # 访问令牌。留空 = 不校验（局域网用法和以前完全一样）；
        # 一旦要暴露到公网（内网穿透 / 端口映射），必须填一个，否则谁扫到
        # 端口谁就能看你家画面。
        self.token = str(self.declare_parameter('token', '').value or '')
        # 下面三样都是"可选能力"，缺东西就退化，不影响纯预览。
        # 采样设备：/api/controls 改曝光增益要用，和采集节点指向同一个。
        self.device = str(self.declare_parameter('device', '/dev/video0').value)
        # 检测结果发回 ROS 用的话题与 frame_id，和图像话题保持一致。
        self.dets_topic = str(
            self.declare_parameter('dets_topic', '/detections').value)
        self.frame_id = str(
            self.declare_parameter('frame_id', 'camera_optical_frame').value)
        # 事件告警：人形出现/离开时 POST 一次这个地址（ntfy / 企业微信机器人等）。
        # 留空 = 不发。看护那套"家属收推送"靠它，比上 MQTT 省事。
        self.webhook = str(self.declare_parameter('webhook', '').value or '')

        # ===== IMU（MPU6050，I2C）=====
        # imu_enabled=false 时完全不碰 I2C，行为和以前一模一样；
        # 打开后由独立线程读传感器，网页 /ws/imu 推送姿态，视频链路不受影响。
        # 硬件不在线（或没装 smbus2）也不会让节点起不来，只在网页显示不可用。
        self.imu_enabled = bool(
            self.declare_parameter('imu_enabled', True).value)
        self.imu_bus = int(self.declare_parameter('imu_bus', 1).value)
        # 0x68 = 104；AD0 接 3V3 则是 0x69 = 105
        self.imu_addr = int(self.declare_parameter('imu_addr', 104).value)
        self.imu_hz = float(self.declare_parameter('imu_hz', 100.0).value)
        # 姿态滤波：mahony（默认）/ madgwick 走 ahrs 库的四元数滤波；
        # kalman 用内置一维卡尔曼；没装 ahrs 时自动退回 kalman。
        self.imu_filter = str(
            self.declare_parameter('imu_filter', 'mahony').value or 'mahony')
        # MPU6050 数字低通：3=加速度 44Hz / 陀螺 42Hz（100Hz 采样下更干净）
        self.imu_dlpf = int(self.declare_parameter('imu_dlpf', 3).value)
        # 无硬件调试：true 时用带零漂的仿真数据，网页照常能看到姿态变化
        self.imu_mock = bool(
            self.declare_parameter('imu_mock', False).value)

        # ===== 红外测温（MLX90614，I2C1，与 MPU6050 共用 SDA/SCL）=====
        # 地址固定 0x5A（90），与 MPU6050 的 0x68 不冲突。失败只让红外
        # 读数显示不可用并自动重试，不影响姿态和视频。
        self.ir_enabled = bool(
            self.declare_parameter('ir_enabled', True).value)
        self.ir_bus = int(self.declare_parameter('ir_bus', 1).value)
        self.ir_addr = int(self.declare_parameter('ir_addr', 90).value)
        self.ir_hz = float(self.declare_parameter('ir_hz', 4.0).value)
        self.ir_mock = bool(
            self.declare_parameter('ir_mock', False).value)
        self.imu = None

        self._cond = threading.Condition()
        self._raw = None            # (jpeg, lat_ms, recv_wall, stamp)
        self._raw_seq = 0
        self._out = None            # (jpeg bytes, header bytes)
        self._version = 0
        self._stopping = False
        self._model = None
        self._model_kind = ''        # 'onnx' | 'torch'
        self._detector_error = ''
        self._frames_in = 0
        self._frames_out = 0
        self._infer_ms = 0.0
        self._push_times = []
        self._t0 = time.time()
        self._last_frame_wall = 0.0
        self._person = False        # 上一次的人形在场状态，只在跳变时告警
        # 检测缓存：推理线程只写这里，推流线程每帧拷贝引用到帧头。
        # 列表整体替换、从不原地修改，读方拿旧引用也是完整一帧的结果。
        self._dets = []
        self._det_at = 0.0          # 最近一次推理完成时刻（monotonic）
        self._det_stamp = None
        self._infer_times = []
        self._dims = (0, 0)         # 原图宽高（从首帧/推理结果拿一次）
        # 预览节流令牌桶：采集 30fps、上限设 20 时按 2/3 比例均匀丢帧，
        # 而不是"每两帧推一帧"掉到 15fps。
        self._stream_tokens = 1.0
        self._stream_token_t = 0.0

        # BEST_EFFORT + depth 1：和发布端保持一致，只留最新一帧。
        qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT)
        self.create_subscription(
            CompressedImage, self.topic, self._on_image, qos)

        # 检测结果也进 ROS 图，别只活在 WebSocket 的 JSON 头里。
        # 同样 BEST_EFFORT + depth 1：订阅方要的是最新结果，不是历史队列。
        self._det_pub = None
        if Detection2DArray is not None:
            self._det_pub = self.create_publisher(
                Detection2DArray, self.dets_topic, qos)
        else:
            self.get_logger().warn(
                '没装 vision_msgs，检测结果不会发到 ROS（网页照常画框）。'
                '要发就： sudo apt install -y ros-$ROS_DISTRO-vision-msgs')

        self.get_logger().info(
            f'订阅 {self.topic}（BEST_EFFORT, depth=1），网页端口 {self.port}')

        # 每 5 秒自检一次：一帧都没收到就把原因和下一步直接打到终端。
        # 没有这个的话，页面上只有"等待第一帧"，终端里一片安静，无从下手。
        self.create_timer(5.0, self._watch_first_frame)

    def _watch_first_frame(self):
        if self._frames_in > 0:
            return
        # 措辞注意：这里只是"订阅建立后一帧都没收到"，不代表对端已连上。
        # 写成"已连接"会让用户以为只有数据问题，反而查错方向。
        # 同机两个终端最常见的坑就是 ROS_LOCALHOST_ONLY 一个设了一个没设，
        # 双方谁也发现不了谁——把当前值和比对方法直接打出来。
        self.get_logger().warn(
            f'一帧 {self.topic} 都没收到。依次排查：\n'
            '      1) 采集节点在跑吗？新终端里 ros2 topic list 看有没有这个话题\n'
            '      2) 同机两个终端 DDS 设置必须一致，各敲一次：\n'
            '           printenv ROS_LOCALHOST_ONLY ROS_DOMAIN_ID\n'
            f'         本进程：ROS_LOCALHOST_ONLY='
            f'{os.environ.get("ROS_LOCALHOST_ONLY", "<未设置>")} '
            f'ROS_DOMAIN_ID={os.environ.get("ROS_DOMAIN_ID", "<未设置>")}\n'
            '      3) 混着设会互相看不见（一个只听 lo，一个走所有网卡）：\n'
            '         两个终端都用 DDS_LOCAL=1 启动，或都 export ROS_LOCALHOST_ONLY=1',
            throttle_duration_sec=10.0)

    # ---------- 订阅回调：只存帧，不做任何耗时操作 ----------

    def _on_image(self, msg):
        # msg.data 是 array('B')，转成 bytes 才能安全地跨线程持有
        jpeg = bytes(msg.data)
        if not jpeg:
            return

        first = self._frames_in == 0
        stamp_ns = msg.header.stamp
        stamp = stamp_ns.sec + stamp_ns.nanosec * 1e-9
        now_wall = time.time()
        now_mono = time.monotonic()
        # 跨机延迟要求两端时钟同步，否则这个数字没有意义（见 README）。
        # 时间戳缺失时给 -1 而不是 0：0 会被前端显示成"延迟 0.0ms"，
        # 看起来像测准了，其实根本没测。
        lat_ms = (now_wall - stamp) * 1000.0 if stamp > 0 else -1.0

        with self._cond:
            self._raw = (jpeg, lat_ms, now_wall, stamp)
            self._raw_seq += 1
            self._frames_in += 1
            self._last_frame_wall = now_wall

            if self._dims[0] == 0 or self._dims[1] == 0:
                w0, h0 = jpeg_size(jpeg)
                if w0 and h0:
                    self._dims = (w0, h0)

            # 只有预览真正发出去的帧才算 frames_out；被 stream_fps 节流
            # 跳过或被新帧覆盖的帧计入 dropped，/health 里一眼看得出来。
            emit = True
            if self.stream_fps > 0:
                if self._stream_token_t > 0:
                    dt = max(0.0, now_mono - self._stream_token_t)
                    # 容量放到 2：30fps 采集 + 20fps 上限时允许按 2/3 比例
                    # 均匀出帧（约 20fps）；只留 1 个令牌会被 33ms 帧间隔
                    # 量化成"每两帧发一帧"=15fps。
                    self._stream_tokens = min(
                        2.0, self._stream_tokens + dt * self.stream_fps)
                self._stream_token_t = now_mono
                if self._stream_tokens >= 1.0:
                    self._stream_tokens -= 1.0
                else:
                    emit = False

            if emit:
                w, h = self._dims
                dets = self._dets          # 引用整体替换，不用深拷贝
                det_age_ms = (
                    round((now_mono - self._det_at) * 1000.0, 1)
                    if self._det_at > 0 else -1.0)
                header = {
                    'w': w,
                    'h': h,
                    # 单帧字节数：前端用它算真实码率和 JPEG 体积。
                    # 同一个 720p 场景，37KB 和 200KB 的区别基本就是"糊"与"清楚"，
                    # 这是不看画面也能判断画面质量的一个硬指标。
                    'bytes': len(jpeg),
                    'det': self._model is not None,
                    'dets': dets,
                    'infer_ms': round(self._infer_ms, 2),
                    # 画面延迟：采集端时间戳 -> 本进程收到帧。真正卡顿的
                    # 推理等待已经不在这条路径上了（检测框异步滞后）。
                    'lat_ms': round(lat_ms, 2),
                    'n': len(dets),
                    # 检测结果缓存距今多久：画框比画面慢一个推理周期，
                    # 前端/排障可以据此判断框是不是旧的。
                    'det_age_ms': det_age_ms,
                    'fps': round(self.push_fps(), 1),
                }
                header_bytes = json.dumps(
                    header, separators=(',', ':')).encode()
                self._out = (jpeg, header_bytes)
                self._version += 1
                self._frames_out += 1
                self._push_times.append(now_mono)
                if len(self._push_times) > 60:
                    del self._push_times[0]

            self._cond.notify()

        if first:
            # 第一帧单独打一次：这是"订阅真的通了"的唯一直接证据。
            self.get_logger().info(f'收到第一帧：{len(jpeg)} 字节，开始推流')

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
            if path.lower().endswith('.onnx'):
                # .onnx 走轻量 onnxruntime 路径：线程数可控、无 ultralytics
                # 每帧开销。失败会往下落到 ultralytics 兜底。
                from .onnx_detector import OnnxYolo
                model = OnnxYolo(
                    path, imgsz=int(self.imgsz), conf=float(self.conf),
                    iou=float(self.iou), classes=self.classes,
                    threads=int(self.threads))
                import numpy as np
                warm = np.zeros(
                    (model.size[0], model.size[1], 3), dtype=np.uint8)
                model.infer(warm)
                self._model = model
                self._model_kind = 'onnx'
                self.get_logger().info(
                    f'检测已启用：{path}（ONNX Runtime, '
                    f'size={model.size[1]}x{model.size[0]}, '
                    f'threads={self.threads}, '
                    f'det_fps={self.det_fps if self.det_fps > 0 else "不限"}）')
                return
        except Exception as exc:  # noqa: BLE001 - ONNX 路径失败再试旧路径
            self.get_logger().warn(
                f'轻量 ONNX 推理不可用，回退 ultralytics：{exc}')

        try:
            import torch
            from ultralytics import YOLO

            torch.set_num_threads(max(1, int(self.threads)))
            self._model = YOLO(path)
            self._model_kind = 'torch'
            # 预热一次，把首帧的模型初始化开销挪到启动阶段
            import numpy as np
            warm = np.zeros((self.imgsz, self.imgsz, 3), dtype=np.uint8)
            self._model.predict(warm, imgsz=self.imgsz, verbose=False)
            self.get_logger().info(
                f'检测已启用：{path}（imgsz={self.imgsz}, threads={self.threads}）')
        except Exception as exc:  # noqa: BLE001 - 任何异常都退化为纯预览
            self._model = None
            self._model_kind = ''
            self._detector_error = str(exc)
            self.get_logger().warn(f'加载检测模型失败，退化为纯预览：{exc}')

    def _infer(self, jpeg):
        import cv2
        import numpy as np

        buf = np.frombuffer(jpeg, dtype=np.uint8)
        img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        if img is None:
            return [], 0, 0

        if self._model_kind == 'onnx':
            h, w = img.shape[:2]
            return self._model.infer(img), w, h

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
        """推理线程：只追最新帧，结果写检测缓存，绝不碰预览输出槽。

        推理比采集慢（Pi 上 ONNX416 ~100ms vs 采集 33ms）时，这里自然只
        处理到部分采集帧（约 9~10fps），中间帧被合并掉；预览线程完全
        不等它，所以画面帧率与推理速度无关。
        """
        if self._model is None:
            return
        min_interval = 1.0 / self.det_fps if self.det_fps > 0 else 0.0
        next_t = 0.0
        last_seq = 0
        while not self._stopping:
            wait = 0.0
            with self._cond:
                while self._raw_seq == last_seq and not self._stopping:
                    self._cond.wait(0.5)
                if self._stopping:
                    return
                if min_interval > 0:
                    wait = next_t - time.monotonic()
            # det_fps 限速：等下一轮推理时间窗。期间来了新帧不积压，
            # 醒来直接取最新帧——旧帧没有推理价值。
            if wait > 0:
                end = time.monotonic() + wait
                while not self._stopping:
                    left = end - time.monotonic()
                    if left <= 0:
                        break
                    time.sleep(min(0.02, left))
                if self._stopping:
                    return
            with self._cond:
                jpeg, _, _, stamp = self._raw
                last_seq = self._raw_seq
            next_t = time.monotonic() + min_interval

            t0 = time.perf_counter()
            dets, w, h = [], 0, 0
            err = ''
            try:
                dets, w, h = self._infer(jpeg)
            except Exception as exc:  # noqa: BLE001
                err = str(exc)
            infer_ms = (time.perf_counter() - t0) * 1000.0
            done_mono = time.monotonic()

            with self._cond:
                self._infer_ms = infer_ms
                if not err:
                    self._dets = dets
                    self._det_at = done_mono
                    self._det_stamp = stamp
                if w and h:
                    self._dims = (w, h)
                self._infer_times.append(done_mono)
                if len(self._infer_times) > 20:
                    del self._infer_times[0]

            if err:
                self.get_logger().warn(
                    f'推理失败（这一帧跳过）：{err}', throttle_duration_sec=5.0)
                continue

            self._publish_dets(dets, stamp)
            self._maybe_alert(dets)

    def infer_fps(self):
        if len(self._infer_times) < 2:
            return 0.0
        span = self._infer_times[-1] - self._infer_times[0]
        if span <= 0:
            return 0.0
        return (len(self._infer_times) - 1) / span

    def start_imu(self):
        """启动 IMU 采集线程（可选）。失败不致命，视频照常。"""
        if not self.imu_enabled:
            self.get_logger().info('传感器采集未启用（imu_enabled=false）')
            return
        try:
            from .imu import HAS_AHRS, ImuReader
            self.imu = ImuReader(
                bus=self.imu_bus, addr=self.imu_addr,
                rate=self.imu_hz, mock=self.imu_mock,
                filter_kind=self.imu_filter, dlpf=self.imu_dlpf,
                ir_enabled=self.ir_enabled, ir_bus=self.ir_bus,
                ir_addr=self.ir_addr, ir_hz=self.ir_hz,
                ir_mock=self.ir_mock)
            self.imu.start()
            note = ''
            if self.imu_filter in ('mahony', 'madgwick') and not HAS_AHRS:
                note = '（未装 ahrs/numpy，已退回内置卡尔曼）'
            ir_note = (
                f'MLX90614 i2c-{self.ir_bus} 0x{self.ir_addr:02x} '
                f'{self.ir_hz:g}Hz mock={self.ir_mock}'
                if self.ir_enabled else '红外测温未启用')
            self.get_logger().info(
                f'传感器采集线程已启动：MPU6050 i2c-{self.imu_bus} '
                f'0x{self.imu_addr:02x}，{self.imu_hz:.0f}Hz，'
                f'滤波={self.imu_filter}{note}（mock={self.imu_mock}）；'
                f'{ir_note}')
        except Exception as exc:  # noqa: BLE001 - IMU 是可选能力
            self.imu = None
            self.get_logger().warn(f'IMU 启动失败（视频不受影响）：{exc}')

    def push_fps(self):
        if len(self._push_times) < 2:
            return 0.0
        span = self._push_times[-1] - self._push_times[0]
        if span <= 0:
            return 0.0
        return (len(self._push_times) - 1) / span

    # ---------- 检测结果 -> ROS 话题 ----------

    def _publish_dets(self, dets, stamp):
        """一帧一条 Detection2DArray，header.stamp 直接用原帧的。

        用原帧时间戳而不是 now()：下游要做多传感器融合时，时间对不上的
        检测框等于没有。
        """
        if self._det_pub is None:
            return
        msg = Detection2DArray()
        msg.header.stamp = stamp
        msg.header.frame_id = self.frame_id
        for d in dets:
            det = Detection2D()
            # 注意：这里的坐标是**原图**像素，不是归一化值。
            # 和网页 canvas 用同一套坐标，两边对得上。
            det.bbox.center.position.x = (d['x1'] + d['x2']) / 2.0
            det.bbox.center.position.y = (d['y1'] + d['y2']) / 2.0
            det.bbox.size_x = d['x2'] - d['x1']
            det.bbox.size_y = d['y2'] - d['y1']
            hyp = ObjectHypothesisWithPose()
            hyp.hypothesis.class_id = d['name']
            hyp.hypothesis.score = d['conf']
            det.results.append(hyp)
            msg.detections.append(det)
        self._det_pub.publish(msg)

    # ---------- 事件告警 ----------

    def _maybe_alert(self, dets):
        """人形在场状态跳变时 POST 一次 webhook。

        只报跳变不报持续：看护场景要的是"有人进来了"，不是每帧一条推送。
        判据用 class 0（person），阈值沿用 conf 参数。
        """
        if not self.webhook:
            return
        people = [d for d in dets if d['cls'] == 0]
        now_in = bool(people)
        if now_in == self._person:
            return
        self._person = now_in
        event = {
            'event': 'person_in' if now_in else 'person_out',
            't': round(time.time(), 3),
            'n': len(people),
            'conf': round(max((d['conf'] for d in people), default=0.0), 3),
        }
        threading.Thread(
            target=self._post_alert, args=(event,), daemon=True).start()

    def _post_alert(self, event):
        body = json.dumps(event, ensure_ascii=False).encode()
        req = urllib.request.Request(
            self.webhook, data=body,
            headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=3) as r:
                r.read(256)
                self.get_logger().info(
                    f'告警已发送：{event["event"]}（HTTP {r.status}）')
        except Exception as exc:  # noqa: BLE001 - 告警失败不能影响推流
            self.get_logger().warn(
                f'告警发送失败：{exc}', throttle_duration_sec=30.0)

    # ---------- 截图：服务端自己存一张 ----------

    def annotate(self, jpeg, header):
        """按页面同一套坐标在图上画框，给 /snapshot.jpg?box=1 用。

        只在有人来要图时才算，不占推流路径。cv2 缺失就返回原图。
        """
        dets = (header or {}).get('dets') if isinstance(header, dict) else None
        if not dets:
            return jpeg
        try:
            import cv2
            import numpy as np
        except ImportError:
            return jpeg
        img = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            return jpeg
        for d in dets:
            x1, y1, x2, y2 = (int(d['x1']), int(d['y1']),
                              int(d['x2']), int(d['y2']))
            cv2.rectangle(img, (x1, y1), (x2, y2), (80, 220, 100), 2)
            label = f"{d['name']} {d['conf'] * 100:.0f}%"
            cv2.putText(img, label, (x1 + 2, max(y1 - 6, 14)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (80, 220, 100), 1,
                        cv2.LINE_AA)
        ok, buf = cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, 85])
        return buf.tobytes() if ok else jpeg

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
                'infer_fps': round(self.infer_fps(), 1),
                'detector': self._model is not None,
                'detector_error': self._detector_error,
                'stream_fps_limit': self.stream_fps,
                'det_fps_limit': self.det_fps,
                'det_threads': int(self.threads),
                'det_age_ms': self._det_age_ms(),
                'topic': self.topic,
                # 前端用它显示"服务端丢弃"：被 stream_fps 节流跳过、或
                # 还没推理就被新帧覆盖的帧都算，frames_in - frames_out。
                'dropped': max(0, self._frames_in - self._frames_out),
                'uptime_s': round(time.time() - self._t0, 1),
                # 最后一帧是多久以前：外部探活靠它区分"进程活着"和"画面活着"。
                # 从没收到过帧时给 -1，别用 0 冒充"刚收到"。
                'last_frame_age_s': (
                    round(time.time() - self._last_frame_wall, 2)
                    if self._last_frame_wall else -1),
                'bind': self.bind,
                'port': self.port,
                'imu': self._imu_health(),
            }

    def _det_age_ms(self):
        """检测缓存距今毫秒数；还没推理过返回 -1。"""
        if self._det_at <= 0:
            return -1.0
        return round((time.monotonic() - self._det_at) * 1000.0, 1)

    def _imu_health(self):
        """IMU 精简状态。没启用/没硬件时也返回结构，前端不用猜字段。"""
        if self.imu is None:
            return {'enabled': False, 'valid': False, 'error': ''}
        info = dict(self.imu.health())
        info['enabled'] = True
        return info

    def shutdown(self):
        with self._cond:
            self._stopping = True
            self._cond.notify_all()
        imu = getattr(self, 'imu', None)
        if imu is not None:
            imu.stop()


class WebServer(threading.Thread):
    """aiohttp 跑在独立线程，避免和 rclpy.spin 抢同一个事件循环。"""

    def __init__(self, node, page_provider, web_root=None):
        super().__init__(name='http-server', daemon=True)
        self.node = node
        self.page_provider = page_provider
        self.web_root = web_root

    def run(self):
        asyncio.run(self._serve())

    @web.middleware
    async def _auth(self, request, handler):
        """令牌校验。token 为空时直接放行，行为与未加此层时一致。

        /health 放行：它只输出计数和版本号、不含画面，留着方便外面 curl 探活。
        首次用 ?token=xxx 打开页面的，校验通过后种一个 7 天 Cookie，
        这样页面刷新、ws 重连（同源会自动带 Cookie）都不用反复拼参数。
        """
        token = self.node.token
        if not token or request.path == '/health':
            return await handler(request)

        supplied = request.query.get('token') or request.cookies.get('cam_token') or ''
        if not hmac.compare_digest(supplied, token):
            return web.Response(
                status=401, content_type='text/plain', charset='utf-8',
                text='需要访问令牌：在地址后面加 ?token=你的令牌\n')

        resp = await handler(request)
        # 条件里必须比"值相不相等"，不能只看 Cookie 在不在：
        # 换了令牌之后，旧 Cookie 一直存在，于是永远不重种，页面刷新就 401，
        # WebSocket 那条路更是连改的机会都没有。
        if request.path == '/' and request.query.get('token') \
                and request.cookies.get('cam_token') != token:
            resp.set_cookie(
                'cam_token', token, max_age=7 * 86400, httponly=True, samesite='Lax')
        return resp

    async def _serve(self):
        app = web.Application(middlewares=[self._auth])
        app.router.add_get('/', self._index)
        # 页面用 Material Web 组件，是单独的 vendor/*.js；没有这条路由时浏览器拿 404，
        # 自定义元素不会升级，页面只剩裸文本。
        if self.web_root and os.path.isdir(os.path.join(self.web_root, 'vendor')):
            app.router.add_static('/vendor', os.path.join(self.web_root, 'vendor'))
        app.router.add_get('/ws', self._ws)
        app.router.add_get('/ws/imu', self._ws_imu)
        app.router.add_get('/health', self._health)
        app.router.add_get('/snapshot.jpg', self._snapshot)
        app.router.add_get('/api/controls', self._controls_get)
        app.router.add_put('/api/controls', self._controls_put)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        site = web.TCPSite(runner, self.node.bind, self.node.port)
        try:
            await site.start()
        except OSError as exc:
            # main() 里已经预检过，走到这里说明端口是在这两步之间被别人抢走的。
            # 兜底：说清楚并让整个进程退出，不留下"HTTP 死了但节点还在跑"的僵尸。
            self.node.get_logger().error(
                f'网页端口 {self.node.port} 绑定失败（{exc}）。'
                f'查看占用者： ss -ltnp | grep \':{self.node.port}\'')
            self.node.shutdown()
            try:
                rclpy.shutdown()
            except Exception:  # noqa: BLE001 - 已在关闭流程里，不能再抛
                pass
            return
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

    async def _snapshot(self, request):
        """最新一帧，服务端自己出图。

        网页上的「截图」画的是浏览器 canvas，没人开页面就什么也没有。
        告警推图、定时存证、别的地方要图，都走这里。
        """
        jpeg, header, _ = self.node.snapshot()
        if jpeg is None:
            return web.Response(
                status=503, text='还没有画面\n', charset='utf-8')
        if request.query.get('box'):
            loop = asyncio.get_running_loop()
            jpeg = await loop.run_in_executor(
                None, self.node.annotate, jpeg, json.loads(header))
        return web.Response(
            body=jpeg, content_type='image/jpeg',
            headers={'Cache-Control': 'no-store'})

    # ---------- 摄像头控件（曝光 / 增益 / 对焦…） ----------

    async def _controls_get(self, request):
        loop = asyncio.get_running_loop()
        try:
            ctrls = await loop.run_in_executor(
                None, list_controls, self.node.device)
        except Exception as exc:  # noqa: BLE001 - 设备不在/没装 v4l-utils
            return web.json_response({'error': str(exc)}, status=503)
        return web.json_response({'device': self.node.device, 'controls': ctrls})

    async def _controls_put(self, request):
        try:
            body = await request.json()
            name, value = str(body['name']), int(body['value'])
        except Exception:
            return web.json_response(
                {'error': '请求体要 {"name": "exposure_time_absolute", "value": 300}'},
                status=400)

        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(
                None, set_control, self.node.device, name, value)
            ctrls = await loop.run_in_executor(
                None, list_controls, self.node.device)
        except Exception as exc:  # noqa: BLE001
            return web.json_response({'error': str(exc)}, status=400)
        # 回读整张表：写进去多少、驱动实际认多少，前端和终端看到的是同一份
        return web.json_response({'device': self.node.device, 'controls': ctrls})

    async def _ws(self, request):
        ws = web.WebSocketResponse(heartbeat=30.0, max_msg_size=0)
        await ws.prepare(request)

        # 每条连接独立的码率/帧率上限：
        # - 局域网连接照旧 20fps 原始 720p（浏览器直连，带宽不是问题）
        # - 公网经 frp 转发的连接默认降到 8fps + 640px JPEG（约 0.5~0.7Mbps），
        #   否则云服务器 1Mbps 被占满后 /health 都要排队好几秒，画面更卡
        # - 可通过 ?mode=low&fps=..&maxw=..&q=.. 覆盖，便于按链路调
        # 前端私网页面带 ?lan=1；公网页面带 ?mode=low；旧页面漏参数时，
        # 来自回环（frp 把公网连接转到 127.0.0.1）的连接也按 low 处理。
        q = request.query
        remote = request.remote or ''
        from_loop = remote in ('127.0.0.1', '::1')
        explicit = any(k in q for k in ('fps', 'maxw', 'q', 'mode', 'lan'))
        low = (q.get('mode') == 'low') or (from_loop and not explicit)
        max_cap = self.node.stream_fps if self.node.stream_fps > 0 else 30.0
        fps_cap = min(max_cap, 8.0) if low else max_cap
        maxw = 640 if low else 0
        quality = 58
        try:
            if 'fps' in q:
                # 显式 fps 可覆盖 low 预设，但仍不超过全局 stream_fps 上限
                fps_cap = max(1.0, min(float(q['fps']), max_cap))
            if 'maxw' in q:
                maxw = max(0, min(int(q['maxw']), 1920))
            if 'q' in q:
                quality = max(25, min(int(q['q']), 90))
        except (TypeError, ValueError):
            pass
        loop = asyncio.get_running_loop()
        tokens = 1.0
        token_t = time.monotonic()
        scaled_cache = (None, None)   # (version, transcoded jpeg)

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
                now = time.monotonic()
                tokens = min(2.0, tokens + (now - token_t) * fps_cap)
                token_t = now
                if tokens < 1.0:
                    await asyncio.sleep(0.005)
                    continue
                tokens -= 1.0
                last = version

                out_jpeg = jpeg
                out_header = header
                if maxw > 0:
                    if scaled_cache[0] != version:
                        scaled = await loop.run_in_executor(
                            None, transcode_jpeg, jpeg, maxw, quality)
                        scaled_cache = (version, scaled)
                    scaled = scaled_cache[1]
                    if scaled is not None:
                        out_jpeg = scaled
                        try:
                            hdr = json.loads(header)
                            # 前端按 header.bytes 算实时码率，必须跟着实际发送字节走
                            hdr['bytes'] = len(scaled)
                            hdr['scaled'] = maxw
                            out_header = json.dumps(
                                hdr, separators=(',', ':')).encode()
                        except Exception:
                            out_header = header
                await ws.send_bytes(
                    struct.pack('<I', len(out_header)) + out_header + out_jpeg)
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            reader.cancel()
            await ws.close()
        return ws

    async def _ws_imu(self, request):
        """IMU 姿态流：JSON 文本帧，按快照 seq 变化推送（100Hz 左右）。

        和画面 WS 同一条鉴权中间件；页面通过 ?token= 或 7 天 Cookie 放行。
        帧很小（约 300 字节），100Hz 也就 30KB/s，手机 4G 都无压力。
        """
        ws = web.WebSocketResponse(heartbeat=30.0)
        await ws.prepare(request)

        imu = getattr(self.node, 'imu', None)
        if imu is None:
            await ws.send_str(json.dumps({
                'valid': False, 'error': 'imu_disabled', 'enabled': False}))
            await ws.close()
            return ws

        async def drain():
            try:
                async for _ in ws:
                    pass
            except (ConnectionResetError, asyncio.CancelledError):
                pass

        reader = asyncio.create_task(drain())
        last = -1
        try:
            while not ws.closed:
                snap, seq = imu.snapshot()
                if seq == last:
                    await asyncio.sleep(0.005)
                    continue
                last = seq
                await ws.send_str(json.dumps(snap, separators=(',', ':')))
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            reader.cancel()
            await ws.close()
        return ws


def _port_free(host, port):
    """能不能绑上这个地址。绑一次、立刻放掉，比解析 ss/lsof 更可靠。

    SO_REUSEADDR 保证 TIME_WAIT 的旧连接不算冲突；而 Linux 上它不允许绑到
    仍在 LISTEN 的端口，所以"别人正占着"一定能测出来。
    """
    family = socket.AF_INET6 if ':' in host else socket.AF_INET
    probe = socket.socket(family, socket.SOCK_STREAM)
    try:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        probe.close()


def main(args=None):
    rclpy.init(args=args)
    node = ViewerNode()

    # 端口占用要在建 HTTP 线程之前查。原来是在 aiohttp 线程里 bind，
    # 失败时抛的是线程内异常：终端只看到一串 Traceback，节点本身还在空转，
    # 一直警告"没收到消息"，而浏览器连的其实是上一个进程——极难判断。
    if not _port_free(node.bind, node.port):
        node.get_logger().error(
            f'网页端口 {node.port} 已被占用，本进程不启动（否则浏览器看到的还是旧进程）。\n'
            f'      查看占用者： ss -ltnp | grep \':{node.port}\'\n'
            f'      九成是上一个 viewer 没退干净： pkill -f \'cam_viewer/viewer_node\'\n'
            f'      或者换个端口启动： -p port:=8080')
        node.destroy_node()
        rclpy.shutdown()
        return 2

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
    node.start_imu()
    WebServer(node, page_provider, web_root=os.path.dirname(page_path)).start()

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
