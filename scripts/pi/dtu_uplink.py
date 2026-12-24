#!/usr/bin/env python3
"""树莓派传感器数据 → Y100E（4G Cat.1 DTU）→ 公网云主机。

数据来源：本机 cam_viewer 的 ``/ws/imu``（姿态 MPU-6050 + 红外 MLX90614 快照）。
出口：USB-TTL（CH340）接 Y100E 的 UART，Y100E 把串口字节流原样透传到
云主机 ``dtu_receiver.py`` 监听的 TCP 端口（默认 9000）。

用法（Pi 上，cam_viewer 正在运行）：

    python3 scripts/pi/dtu_uplink.py                       # /dev/ttyUSB0, 2 Hz
    python3 scripts/pi/dtu_uplink.py --dry-run             # 不接硬件，只看要发什么
    python3 scripts/pi/dtu_uplink.py --hz 4 --port /dev/ttyUSB0
    python3 scripts/pi/dtu_uplink.py --ws ws://127.0.0.1:8000/ws/imu

令牌默认从 viewer.yaml 读取，不用手敲；也可以用 ``--token`` 或环境变量
``CAM_TOKEN`` 覆盖。没有硬件时配合 ``scripts/tools/dtu_sim.py`` 走 pty 测试。
"""

import argparse
import asyncio
import json
import os
import re
import signal
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))

try:
    import aiohttp
except ImportError:
    raise SystemExit('缺少 aiohttp：sudo apt install -y python3-aiohttp')

TOKEN_RE = re.compile(
    r'^\s*token\s*:\s*(?:"([^"]*)"|\'([^\']*)\'|([^#\s]*))', re.M)


def viewer_yaml_candidates():
    """优先用实际生效的 install 配置，其次仓库内源码配置。"""
    rel = os.path.join('ros2_ws', 'install', 'cam_viewer', 'share',
                       'cam_viewer', 'config', 'viewer.yaml')
    return [
        os.environ.get('DTU_VIEWER_YAML', ''),
        os.path.join(REPO, rel),
        os.path.expanduser('~/lrs/ros2-vision-stack/usb-cam-link/' + rel),
        os.path.expanduser('~/lrs/ros2-vision-stack/' + rel),
        os.path.expanduser('~/usb-cam-link/' + rel),
        os.path.expanduser('~/ros2-vision-stack/' + rel),
        os.path.join(REPO, 'ros2_ws', 'src', 'cam_viewer', 'config',
                     'viewer.yaml'),
    ]


def read_token(path=None):
    """从 viewer.yaml 读 token；文件/字段缺失返回空串（不报错）。"""
    paths = [path] if path else [p for p in viewer_yaml_candidates() if p]
    for p in paths:
        try:
            with open(p, encoding='utf-8') as f:
                m = TOKEN_RE.search(f.read())
        except OSError:
            continue
        if m:
            tok = next((g for g in m.groups() if g is not None), '')
            if tok:
                return tok.strip()
    return ''


def build_ws_url(base, token):
    base = base.strip()
    if base.startswith('http://'):
        base = 'ws://' + base[len('http://'):]
    elif base.startswith('https://'):
        base = 'wss://' + base[len('https://'):]
    if token:
        sep = '&' if '?' in base else '?'
        base = f'{base}{sep}token={token}'
    return base


class Sink:
    """串口 / 标准输出的统一写入口，串口掉线时自动重连。"""

    def __init__(self, port, baud, dry_run=False, quiet_errors=False):
        self.port = port
        self.baud = baud
        self.dry_run = dry_run
        self.quiet_errors = quiet_errors
        self.ser = None
        self._last_err = ''
        self._last_err_at = 0.0
        self.sent = 0
        if not dry_run:
            try:
                import serial  # noqa: F401
            except ImportError:
                raise SystemExit(
                    '缺少 pyserial：sudo apt install -y python3-serial\n'
                    '（先用 --dry-run 可跳过串口）')

    def _open(self):
        import serial
        self.ser = serial.Serial(self.port, self.baud, timeout=0.2,
                                 write_timeout=2.0)
        print(f'[serial] 已打开 {self.port} @ {self.baud}', file=sys.stderr,
              flush=True)

    def _note_err(self, msg):
        now = time.monotonic()
        if msg == self._last_err and now - self._last_err_at < 20.0:
            return
        self._last_err = msg
        self._last_err_at = now
        print(f'[serial] {msg}', file=sys.stderr, flush=True)

    def write(self, data):
        """写入一行；成功返回 True。失败会关句柄并留待下次重开。"""
        if self.dry_run:
            sys.stdout.write(data.decode('ascii', 'replace'))
            sys.stdout.flush()
            self.sent += 1
            return True
        try:
            if self.ser is None:
                self._open()
            self.ser.write(data)
            self.ser.flush()
            self.sent += 1
            return True
        except Exception as exc:  # noqa: BLE001 - 拔线/权限/驱动都按掉线处理
            self.close()
            hint = '' if os.path.exists(self.port) else f'（{self.port} 不存在，检查 USB-TTL 是否插好）'
            self._note_err(f'写入失败：{exc}{hint}；2 秒后重试')
            return False

    def close(self):
        if self.ser is not None:
            try:
                self.ser.close()
            except Exception:  # noqa: BLE001
                pass
            self.ser = None


def ws_thread(url, state, lock, stop, quiet=False):
    """后台线程：连 /ws/imu，把最新快照放进 state。断线自动重连。"""
    async def run():
        timeout = aiohttp.ClientTimeout(total=None, sock_connect=5)
        backoff = 1.0
        while not stop.is_set():
            try:
                async with aiohttp.ClientSession(timeout=timeout) as sess:
                    async with sess.ws_connect(url, heartbeat=30.0,
                                               max_msg_size=64 * 1024) as ws:
                        if not quiet:
                            print('[ws] 已连接 /ws/imu', file=sys.stderr,
                                  flush=True)
                        backoff = 1.0
                        async for msg in ws:
                            if stop.is_set():
                                break
                            if msg.type == aiohttp.WSMsgType.TEXT:
                                try:
                                    snap = json.loads(msg.data)
                                except ValueError:
                                    continue
                                with lock:
                                    state['snap'] = snap
                                    state['seq'] += 1
                                    state['rx_t'] = time.monotonic()
                            elif msg.type in (aiohttp.WSMsgType.CLOSE,
                                              aiohttp.WSMsgType.CLOSED,
                                              aiohttp.WSMsgType.ERROR):
                                break
            except Exception as exc:  # noqa: BLE001 - 重连兜底
                if not stop.is_set() and not quiet:
                    print(f'[ws] 连接失败/断开：{exc}；{backoff:.0f}s 后重连',
                          file=sys.stderr, flush=True)
            if stop.wait(backoff):
                break
            backoff = min(backoff * 2, 10.0)

    try:
        asyncio.run(run())
    except Exception as exc:  # noqa: BLE001
        print(f'[ws] 线程退出：{exc}', file=sys.stderr, flush=True)


def main():
    ap = argparse.ArgumentParser(description='Pi 传感器 → Y100E DTU 上行')
    ap.add_argument('--port', default='/dev/ttyUSB0', help='USB-TTL 串口')
    ap.add_argument('--baud', type=int, default=115200, help='波特率（Y100E 默认 115200）')
    ap.add_argument('--hz', type=float, default=2.0,
                    help='上报频率 Hz（默认 2，串口上限约 10）')
    ap.add_argument('--ws', default='ws://127.0.0.1:8000/ws/imu',
                    help='本机 cam_viewer 的姿态 WS 地址')
    ap.add_argument('--token', default=os.environ.get('CAM_TOKEN', ''),
                    help='网页令牌；默认自动从 viewer.yaml 读取')
    ap.add_argument('--viewer-yaml', default='', help='手动指定 viewer.yaml')
    ap.add_argument('--dry-run', action='store_true',
                    help='不打开串口，把每行 JSON 打到标准输出')
    ap.add_argument('--count', type=int, default=0,
                    help='成功发送 N 行后退出（0=一直发），测试用')
    ap.add_argument('--quiet', action='store_true', help='少打日志')
    args = ap.parse_args()

    if args.hz <= 0 or args.hz > 20:
        raise SystemExit('--hz 需在 (0, 20] 之间')
    token = args.token or read_token(args.viewer_yaml or None)
    url = build_ws_url(args.ws, token)
    safe_url = re.sub(r'(token=)[^&]+', r'\1***', url)
    if not args.quiet:
        print(f'[start] 上行 {safe_url} → '
              + ('标准输出 (dry-run)' if args.dry_run else f'{args.port} @ {args.baud}')
              + f'，{args.hz:g} Hz', file=sys.stderr, flush=True)

    stop = threading.Event()
    lock = threading.Lock()
    state = {'snap': None, 'seq': 0, 'rx_t': 0.0}

    def _sig(_signum, _frame):
        stop.set()

    signal.signal(signal.SIGTERM, _sig)
    signal.signal(signal.SIGINT, _sig)

    t = threading.Thread(target=ws_thread,
                         args=(url, state, lock, stop, args.quiet),
                         name='ws', daemon=True)
    t.start()

    sink = Sink(args.port, args.baud, dry_run=args.dry_run)
    period = 1.0 / args.hz
    next_t = time.monotonic()
    last_log = next_t
    idle_logged = False
    try:
        while not stop.is_set():
            now = time.monotonic()
            wait = next_t - now
            if wait > 0:
                stop.wait(wait)
                if stop.is_set():
                    break
            next_t = max(next_t + period, time.monotonic())
            with lock:
                fresh = (state['snap'] is not None
                         and time.monotonic() - state['rx_t'] <= 3.0)
                snap = dict(state['snap']) if fresh else None
                seq = state['seq']
            if snap is None:
                if not args.quiet and not idle_logged:
                    print('[wait] 没收到 /ws/imu 新数据（cam_viewer 在跑吗？）',
                          file=sys.stderr, flush=True)
                    idle_logged = True
                continue
            idle_logged = False
            snap['seq'] = seq
            line = (json.dumps(snap, ensure_ascii=False,
                               separators=(',', ':')) + '\r\n').encode('utf-8')
            ok = sink.write(line)
            if ok and args.count and sink.sent >= args.count:
                if not args.quiet:
                    print(f'[done] 已发送 {sink.sent} 行，退出', file=sys.stderr,
                          flush=True)
                stop.set()
                break
            if not args.quiet and time.monotonic() - last_log >= 30.0:
                last_log = time.monotonic()
                print(f'[stat] 已发 {sink.sent} 行，最近 {len(line)} 字节/行',
                      file=sys.stderr, flush=True)
    finally:
        stop.set()
        sink.close()
        t.join(timeout=2.0)


if __name__ == '__main__':
    main()
