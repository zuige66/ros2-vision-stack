#!/usr/bin/env python3
"""校验「网页节点 → 浏览器」这一段，不依赖摄像头、不依赖浏览器。

为什么需要它：页面没画面时，"哪儿断了"有四种可能，外观完全一样——

  1. cam_viewer 没起来       / 连不上 8000
  2. WebSocket 握手失败      / 路由或代理问题
  3. 二进制帧协议对不上      / 4B 头长度、JSON、JPEG 的分界错位
  4. JPEG 本身是坏的         / 采集端在发半截帧，浏览器只能渲出撕裂彩条

浏览器只会给你一句"等待第一帧"，上面四种它分不清。这个脚本把每一层
单独验一遍，并且**只看协议，不解码**——所以它同时是前端的"契约测试"：
前端只要按这里校验的格式解析，就不会错。

用法（cam_viewer 正在跑的时候，另开一个终端）：

    python3 scripts/tests/ws_check.py
    python3 scripts/tests/ws_check.py --frames 120
    python3 scripts/tests/ws_check.py --url ws://192.168.1.20:8000/ws

退出码：0 全部通过；1 有硬错误（连不上 / 协议错 / 坏帧）。
"""

import argparse
import asyncio
import json
import struct
import sys
import time

try:
    import aiohttp
except ImportError:
    raise SystemExit(
        '缺少 aiohttp，先装：sudo apt install -y python3-aiohttp\n'
        '（cam_viewer 本身也依赖它，能跑起网页节点就说明装好了）')


def jpeg_info(buf):
    """从 SOI/SOF 段读宽高，不解码。返回 (w, h)；不是 JPEG 返回 (0, 0)。"""
    n = len(buf)
    if n < 4 or buf[0] != 0xFF or buf[1] != 0xD8:
        return 0, 0
    i = 2
    while i + 9 < n:
        if buf[i] != 0xFF:
            i += 1
            continue
        marker = buf[i + 1]
        if marker == 0xD8 or marker == 0xD9 or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        seg_len = (buf[i + 2] << 8) | buf[i + 3]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6,
                      0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            h = (buf[i + 5] << 8) | buf[i + 6]
            w = (buf[i + 7] << 8) | buf[i + 8]
            return w, h
        if seg_len < 2:
            break
        i += 2 + seg_len
    return 0, 0


def tail_is_eoi(buf):
    """尾部是否是 FFD9。允许 1~3 字节填充，和 cam_node 的判据保持一致。"""
    for k in range(4):
        if len(buf) - 1 - k < 1:
            break
        if buf[-1 - k] == 0xD9 and buf[-2 - k] == 0xFF:
            return True
    return False


class Result:
    def __init__(self):
        self.errors = []
        self.warns = []

    def err(self, msg):
        self.errors.append(msg)

    def warn(self, msg):
        self.warns.append(msg)


def ws_timeout(seconds):
    """aiohttp 3.11 起 ws_connect 的 timeout 要 ClientWSTimeout，3.8 只收 float。

    Ubuntu 22.04 自带的是 3.8，不能只写新写法（老环境直接 TypeError），
    也不能只写 float（新环境报 DeprecationWarning 刷屏）。按有没有这个类分派。
    """
    cls = getattr(aiohttp, 'ClientWSTimeout', None)
    return cls(ws_close=seconds) if cls is not None else seconds


async def check_http(session, base, res):
    """第 1 层：HTTP 服务活着，首页和 /health 都正常。"""
    print('[1/4] HTTP 服务')
    try:
        async with session.get(base + '/', timeout=aiohttp.ClientTimeout(total=5)) as r:
            body = await r.text()
            print(f'      GET /        {r.status}  {len(body)} 字节  '
                  f'content-type={r.headers.get("Content-Type")}')
            if r.status != 200:
                res.err(f'首页返回 {r.status}')
            if '<canvas' not in body:
                res.err('首页里没有 <canvas>，不是本项目的页面')
    except Exception as exc:  # noqa: BLE001
        res.err(f'连不上 {base}/ ：{exc}')
        print('      -> 失败，后面几层没法验了')
        return False

    try:
        async with session.get(
                base + '/health', timeout=aiohttp.ClientTimeout(total=5)) as r:
            h = await r.json()
            print(f'      GET /health  {r.status}  {json.dumps(h, ensure_ascii=False)}')
            for key in ('frames_in', 'frames_out', 'detector', 'topic'):
                if key not in h:
                    res.err(f'/health 缺字段 {key}')
            if h.get('frames_in', 0) == 0:
                res.err('frames_in=0：订阅端一帧都没收到，问题在 ROS 侧不是网页侧')
    except Exception as exc:  # noqa: BLE001
        res.err(f'/health 异常：{exc}')
    return True


async def check_ws(session, url, frames, timeout, res, verbose_header):
    """第 2~4 层：握手、二进制帧格式、JPEG 完整性、节奏。"""
    print(f'\n[2/4] WebSocket 握手  {url}')
    try:
        ws = await session.ws_connect(url, heartbeat=30, timeout=ws_timeout(5))
    except Exception as exc:  # noqa: BLE001
        res.err(f'握手失败：{exc}')
        print('      -> 失败')
        return None
    print(f'      已连接，等 {frames} 帧（最多 {timeout}s）')

    stamps = []
    sizes = []
    bad_json = bad_len = bad_soi = bad_eoi = bad_wh = 0
    total = 0                       # 收到的二进制消息总数，含解析失败的
    first_header = None
    t_end = time.time() + timeout

    while len(stamps) < frames and time.time() < t_end:
        try:
            msg = await ws.receive(timeout=max(0.1, t_end - time.time()))
        except asyncio.TimeoutError:
            break
        if msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED,
                        aiohttp.WSMsgType.ERROR):
            res.err(f'连接提前关闭（type={msg.type.name}）')
            break
        if msg.type != aiohttp.WSMsgType.BINARY:
            res.warn(f'收到非二进制消息：{msg.type.name}')
            continue

        data = msg.data
        total += 1
        # 协议：[4B 小端头长度][JSON 头][JPEG 原图]
        if len(data) < 5:
            bad_len += 1
            continue
        hlen = struct.unpack('<I', data[:4])[0]
        if hlen == 0 or 4 + hlen >= len(data):
            bad_len += 1
            continue
        try:
            header = json.loads(data[4:4 + hlen].decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError):
            bad_json += 1
            continue

        jpeg = data[4 + hlen:]
        if first_header is None:
            first_header = header
            if verbose_header:
                print(f'      首帧头：{json.dumps(header, ensure_ascii=False)}')

        if jpeg[:2] != b'\xff\xd8':
            bad_soi += 1
        if not tail_is_eoi(jpeg):
            bad_eoi += 1

        w, h = jpeg_info(jpeg)
        if w and h and (w, h) != (header.get('w'), header.get('h')):
            bad_wh += 1
            if bad_wh <= 3:
                res.warn(f'帧 {len(stamps)}：JSON 里 {header.get("w")}x{header.get("h")}，'
                         f'JPEG 实际 {w}x{h}')

        stamps.append(time.time())
        sizes.append(len(jpeg))

    # 收尾不能裸 await ws.close()：本项目的服务端只发不收（cam_viewer 的 _ws
    # 里没有 receive），它根本读不到我们发的 CLOSE 帧，也就不会回。close() 会
    # 一直等这个回执，脚本就挂死——什么都不打印，看着像"卡住了"。
    # 给 2 秒，超时就当它已经断，连接交给 session 收尾。
    try:
        await asyncio.wait_for(ws.close(), 2.0)
    except (asyncio.TimeoutError, aiohttp.ClientError):
        pass

    n = len(stamps)
    print(f'\n[3/4] 二进制帧格式（收到 {total} 条消息，能解析 {n} 帧）')
    # 解析失败的帧不能只报"一帧都没收到"——那会把真正的原因藏起来。
    # total>0 而 n==0 只可能是协议对不上，这时候要指名道姓。
    if total == 0:
        res.err('一条消息都没收到（连接通但没出流）')
        print('      -> cam_viewer 没出流：看 /health 的 frames_in 是否在涨')
        return stamps
    if n == 0:
        res.err(f'{total} 条消息全部解析失败（头长度非法 {bad_len}，'
                f'JSON 解不开 {bad_json}）-> 前后端协议不一致')
        print('      -> 4B 头长度 / JSON / JPEG 的分界对不上，重编 cam_viewer 再看')
        return stamps
    if bad_len:
        res.err(f'{bad_len} 帧头长度非法（4B 小端头长度错位 -> 前后端协议不一致）')
    if bad_json:
        res.err(f'{bad_json} 帧 JSON 解不开')
    print(f'      头长度非法 {bad_len}/{total}，JSON 解析失败 {bad_json}/{total}')
    print(f'      JPEG 平均 {sum(sizes) // n / 1024:.1f} KB（最小 {min(sizes) // 1024} KB，'
          f'最大 {max(sizes) // 1024} KB）')

    print('\n[4/4] JPEG 完整性与节奏')
    print(f'      开头不是 FFD8：{bad_soi}/{n}')
    print(f'      结尾不是 FFD9：{bad_eoi}/{n}')
    if bad_soi:
        res.err(f'{bad_soi} 帧不是从 SOI 开始（数据错位）')
    if bad_eoi:
        res.err(f'{bad_eoi} 帧缺 EOI（尾部被截断）')
    if bad_wh:
        res.warn(f'{bad_wh} 帧 JSON 宽高与 JPEG 实际不符（前端会用 JSON 的框坐标，可能错位）')

    if n >= 2:
        span = stamps[-1] - stamps[0]
        fps = (n - 1) / span if span > 0 else 0.0
        gaps = [b - a for a, b in zip(stamps, stamps[1:])]
        worst = max(gaps)            # 单位：秒，和 median 保持一致再比
        median = sorted(gaps)[len(gaps) // 2]
        print(f'      实测 {fps:.1f} fps，间隔 中位 {median * 1000:.1f} ms，'
              f'最大 {worst * 1000:.1f} ms')
        if fps < 5:
            res.err(f'只有 {fps:.1f} fps：低于 5 属于不可用')
        elif fps < 12:
            res.warn(f'{fps:.1f} fps 偏低（WSL 走 usbip 时正常会掉到 ~13fps）')
        # 最大间隔超过中位数 4 倍 = 有明显的卡顿台阶
        if median > 0 and worst > median * 4:
            res.warn(f'最大间隔是最常见间隔的 {worst / median:.1f} 倍，链路有卡顿')

    if first_header is not None:
        print(f'\n      首帧头关键字段：w={first_header.get("w")} h={first_header.get("h")} '
              f'det={first_header.get("det")} n={first_header.get("n")} '
              f'lat_ms={first_header.get("lat_ms")} fps={first_header.get("fps")}')
        if first_header.get('lat_ms', -1) <= 0:
            res.warn('lat_ms<=0：采集端没给时间戳，端到端延迟无法测量')
    return stamps


async def main_async(args):
    res = Result()
    base = f'http://{args.host}:{args.port}'
    ws_url = args.url or f'ws://{args.host}:{args.port}/ws'

    # /health 也走这个 session；WebSocket 同源，不需要额外配置
    async with aiohttp.ClientSession() as session:
        if not await check_http(session, base, res):
            return report(res, args.port)
        await check_ws(session, ws_url, args.frames, args.timeout, res,
                       args.verbose)
    return report(res, args.port)


def report(res, port):
    print('\n' + '=' * 60)
    for w in res.warns:
        print(f'警告  {w}')
    for e in res.errors:
        print(f'失败  {e}')
    if not res.errors:
        print('通过' + (f'（{len(res.warns)} 条警告）' if res.warns else ''))
        return 0
    print(f'\n共 {len(res.errors)} 项失败。判读：')
    print(f'  连不上 {port}          -> cam_viewer 没起，或端口被占（看终端日志）')
    print('  握手 404               -> 访问的不是本项目，检查 URL 路径 /ws')
    print('  frames_in=0            -> 采集端没出流 / DDS 发现不到（run 08_diag_pipeline.sh --ros）')
    print('  头长度或 JSON 非法      -> 前后端协议版本不一致，重编 cam_viewer')
    print('  缺 EOI / 不是 FFD8     -> 采集端在发坏帧（usbip 丢字节），不是网页的问题')
    print('  fps 低于 5             -> 链路卡死，先看 topic hz 是否也低')
    return 1


def main():
    # 输出重定向到文件时 Python 会全缓冲，脚本一旦卡住或被 kill，前面所有
    # 打印都会丢，只剩一个空文件——排查时最要命的一点。改成按行刷新。
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except AttributeError:      # 3.6 及以前没有，无所谓
        pass

    ap = argparse.ArgumentParser(
        description='校验 cam_viewer 的 HTTP + WebSocket 推流协议（不需要浏览器）')
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=8000)
    ap.add_argument('--url', default='', help='直接给 ws:// 地址，覆盖 host/port')
    ap.add_argument('--frames', type=int, default=60, help='收够这么多帧就停（默认 60）')
    ap.add_argument('--timeout', type=float, default=15.0, help='总超时秒数（默认 15）')
    ap.add_argument('-v', '--verbose', action='store_true', help='打印首帧完整 JSON 头')
    args = ap.parse_args()
    try:
        return asyncio.run(main_async(args))
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    sys.exit(main())
