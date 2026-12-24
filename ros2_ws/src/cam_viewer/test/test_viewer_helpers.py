"""纯函数部分的单元测试：两条最容易悄悄坏、又最难靠肉眼发现的逻辑。

    source /opt/ros/humble/setup.bash
    python3 -m pytest -q ros2_ws/src/cam_viewer/test

只测不需要设备、不需要 ROS 图的东西。真链路（V4L2 / 推流）靠
scripts/tests/ws_check.py 和合成源验，那是另一层。
"""

import subprocess
import time

import pytest

from cam_viewer.viewer_node import ViewerNode, jpeg_size, set_control


def make_jpeg(width, height, marker=0xC0):
    """拼一个只有 SOI + SOF + EOI 的最小 JPEG。

    jpeg_size 的目的就是"不解码也拿到尺寸"，所以喂它构造出来的字节才测得准。
    """
    sof = bytes([
        0xFF, marker,
        0x00, 0x11,           # 段长 17
        0x08,                 # 精度
        height >> 8, height & 0xFF,
        width >> 8, width & 0xFF,
        0x01, 0x01, 0x11, 0x00,  # 1 个分量 + 采样因子，占位
    ])
    return b'\xff\xd8' + sof + b'\xff\xd9'


def test_reads_size_from_sof0():
    assert jpeg_size(make_jpeg(1280, 720)) == (1280, 720)


def test_reads_progressive_sof2():
    # 渐进式 JPEG 用 SOF2，原来只认 SOF0 的话这里会返回 (0, 0)
    assert jpeg_size(make_jpeg(640, 480, marker=0xC2)) == (640, 480)


def test_non_jpeg_returns_zero():
    assert jpeg_size(b'not a jpeg at all') == (0, 0)
    assert jpeg_size(b'') == (0, 0)


def test_truncated_jpeg_returns_zero():
    # 只有 SOI：坏帧的典型形态，不能崩，也不能瞎报尺寸
    assert jpeg_size(b'\xff\xd8') == (0, 0)


def test_set_control_rejects_bad_name():
    # 控件名会进 argv，先在这里挡住奇怪字符（虽然没用 shell，也不该放行）
    with pytest.raises(ValueError):
        set_control('/dev/video0', 'exposure; rm -rf /', 1)


def test_set_control_missing_device_reports_error():
    # 没有设备时应该是可读的异常，而不是 AttributeError 之类
    with pytest.raises((RuntimeError, FileNotFoundError, subprocess.SubprocessError)):
        set_control('/dev/video99', 'brightness', 0)


def _bare_node(webhook='http://example.invalid/hook'):
    """不走 __init__（它会建 ROS 节点），只把告警需要的几个字段摆上。"""
    node = object.__new__(ViewerNode)
    node.webhook = webhook
    node._person = False
    return node


def test_alert_only_on_person_state_change():
    node = _bare_node()
    sent = []
    node._post_alert = sent.append

    node._maybe_alert([])                              # 一直没人 → 不报
    node._maybe_alert([{'cls': 1, 'conf': 0.8}])       # 只有非人类目标 → 不报
    assert sent == []

    node._maybe_alert([{'cls': 0, 'conf': 0.91}])      # 人出现 → 报一次
    node._maybe_alert([{'cls': 0, 'conf': 0.88}])      # 还是那个人 → 不重复报
    time.sleep(0.1)                                    # 告警在独立线程里发
    assert len(sent) == 1
    assert sent[0]['event'] == 'person_in'
    assert sent[0]['n'] == 1

    node._maybe_alert([])                              # 人走了 → 报一次
    time.sleep(0.1)
    assert len(sent) == 2
    assert sent[1]['event'] == 'person_out'


def test_alert_disabled_without_webhook():
    node = _bare_node(webhook='')
    sent = []
    node._post_alert = sent.append
    node._maybe_alert([{'cls': 0, 'conf': 0.9}])
    time.sleep(0.1)
    assert sent == []
