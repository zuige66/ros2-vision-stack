"""轻量 YOLOv8 ONNX 检测器（onnxruntime CPU）。

为什么不用 ultralytics.YOLO(path)：
- 它跑 ONNX 时固定用全部 CPU 核，树莓派上 viewer 进程常驻 340%+ CPU，
  预览推流、JPEG 解码、IMU 都会被挤得抖动，检测框年龄也忽高忽低；
- 每帧还要走一遍 ultralytics 的预处理/后处理与依赖检查，多花 ~10ms。
这里直接调 onnxruntime：线程数可控、推理间隙不自旋，预处理固定为
letterbox（114 灰边），后处理做置信度过滤 + NMS，输出格式和旧实现一致。
"""

import ast

import cv2
import numpy as np


def _class_aware_nms(boxes, scores, classes, iou_thr):
    """按类别做 NMS（和 ultralytics / torchvision 行为一致）。

    不能用 cv2.dnn.NMSBoxes：它是跨类别统一抑制，画面里人和手里的手机
    框大面积重叠时会互相压掉，和旧实现结果不一致。
    """
    order = np.argsort(-scores)
    x1, y1, x2, y2 = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
    areas = (x2 - x1) * (y2 - y1)
    keep = []
    while order.size:
        i = order[0]
        keep.append(int(i))
        if order.size == 1:
            break
        rest = order[1:]
        xx1 = np.maximum(x1[i], x1[rest])
        yy1 = np.maximum(y1[i], y1[rest])
        xx2 = np.minimum(x2[i], x2[rest])
        yy2 = np.minimum(y2[i], y2[rest])
        w = np.maximum(0.0, xx2 - xx1)
        h = np.maximum(0.0, yy2 - yy1)
        inter = w * h
        union = areas[i] + areas[rest] - inter
        iou = np.where(union > 0, inter / union, 0.0)
        same = classes[rest] == classes[i]
        order = rest[~(same & (iou > iou_thr))]
    return keep


class OnnxYolo:
    """固定输入形状的 YOLOv8 detect 模型（输出 [1, 84, N]）。"""

    def __init__(self, path, imgsz=640, conf=0.4, iou=0.7,
                 classes=None, threads=0):
        import onnxruntime as ort

        so = ort.SessionOptions()
        if threads and int(threads) > 0:
            so.intra_op_num_threads = int(threads)
        so.inter_op_num_threads = 1
        so.graph_optimization_level = (
            ort.GraphOptimizationLevel.ORT_ENABLE_ALL)
        # 线程池空等时不要自旋占核：2 线程下实测反而略快且省 CPU
        try:
            so.add_session_config_entry('session.intra_op.allow_spinning', '0')
        except Exception:
            pass

        self.session = ort.InferenceSession(
            path, sess_options=so, providers=['CPUExecutionProvider'])
        inp = self.session.get_inputs()[0]
        self.input_name = inp.name
        shape = list(inp.shape)
        if (len(shape) == 4 and isinstance(shape[2], int)
                and isinstance(shape[3], int)
                and shape[2] > 0 and shape[3] > 0):
            self.size = (int(shape[2]), int(shape[3]))   # (h, w)
        else:
            self.size = (int(imgsz), int(imgsz))
        self.output_names = [o.name for o in self.session.get_outputs()]

        self.conf = float(conf)
        self.iou = float(iou)
        self.classes = sorted({int(c) for c in (classes or [])})
        self.names = self._load_names()
        self.nclasses = len(self.names) if self.names else 80

    def _load_names(self):
        try:
            md = self.session.get_modelmeta().custom_metadata_map
            raw = md.get('names')
            if raw:
                d = ast.literal_eval(raw)
                return {int(k): str(v) for k, v in d.items()}
        except Exception:
            pass
        return {}

    def infer(self, img):
        """img: BGR ndarray -> list[dict]（坐标为原图像素，和画框端一致）。"""
        h0, w0 = img.shape[:2]
        th, tw = self.size
        r = min(tw / w0, th / h0)
        nw, nh = int(round(w0 * r)), int(round(h0 * r))
        resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
        canvas = np.full((th, tw, 3), 114, dtype=np.uint8)
        dx, dy = (tw - nw) // 2, (th - nh) // 2
        canvas[dy:dy + nh, dx:dx + nw] = resized

        blob = canvas[:, :, ::-1].transpose(2, 0, 1)[None].astype(np.float32)
        blob *= 1.0 / 255.0
        blob = np.ascontiguousarray(blob)

        out = self.session.run(
            self.output_names, {self.input_name: blob})[0]
        return self._decode(out, w0, h0, r, dx, dy)

    def _decode(self, out, w0, h0, r, dx, dy):
        pred = np.squeeze(out, 0)
        if pred.ndim != 2:
            return []
        # YOLOv8 默认 [84, N]（4 框 + 80 类）；兼容转置过的 [N, 84]
        if pred.shape[0] != 4 + self.nclasses and pred.shape[1] == 4 + self.nclasses:
            pred = pred.T
        if pred.shape[0] < 5:
            return []

        scores_all = pred[4:]
        cls = scores_all.argmax(axis=0)
        scores = scores_all[cls, np.arange(scores_all.shape[1])]
        mask = scores >= self.conf
        if self.classes:
            mask &= np.isin(cls, self.classes)
        if not np.any(mask):
            return []

        pred_f = pred[:, mask]
        cls = cls[mask]
        scores = scores[mask]
        cx, cy, bw, bh = pred_f[0], pred_f[1], pred_f[2], pred_f[3]
        x1 = np.clip((cx - bw / 2 - dx) / r, 0, w0)
        y1 = np.clip((cy - bh / 2 - dy) / r, 0, h0)
        x2 = np.clip((cx + bw / 2 - dx) / r, 0, w0)
        y2 = np.clip((cy + bh / 2 - dy) / r, 0, h0)
        valid = (x2 - x1 > 0.5) & (y2 - y1 > 0.5)
        if not np.any(valid):
            return []
        x1, y1, x2, y2 = x1[valid], y1[valid], x2[valid], y2[valid]
        cls, scores = cls[valid], scores[valid]

        boxes = np.stack([x1, y1, x2, y2], axis=1)
        idxs = _class_aware_nms(boxes, scores, cls, self.iou)

        dets = []
        for i in idxs:
            c = int(cls[i])
            dets.append({
                'x1': round(float(x1[i]), 1),
                'y1': round(float(y1[i]), 1),
                'x2': round(float(x2[i]), 1),
                'y2': round(float(y2[i]), 1),
                'cls': c,
                'name': self.names.get(c, str(c)),
                'conf': round(float(scores[i]), 3),
            })
        return dets
