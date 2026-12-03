#!/usr/bin/env python3
"""对焦体检（走网页接口版）：不装 ROS、不看设备，直接从 8000 端口取样判断清不清晰。

和 `11_focus_check.py` 的区别只有一个数据来源：

    11_focus_check.py   订阅 ROS 话题（需要 source ROS，只能在采集机上跑）
    ws_focus.py         从 WebSocket 收帧（只要有网络和 python3-opencv，任何机器都能跑）

判据与 HUD 上的「清晰度」完全同口径（中心 50% 的 Laplacian 方差）：

    < 20      基本没焦        先拧镜头 / 撕保护膜，别怀疑链路
    20 ~ 80   有点焦但还软    继续微调
    80 ~ 200  可用
    > 200     合焦

除了总分，它还会把画面切成 3x3 分别打分，用来区分"整幅都糊"和"只有边缘糊"：

    全幅低 + 亮度低        → 欠曝，先加 gain/exposure，噪点会把方差抬起来，别误判
    中心高 + 四角明显低    → 边缘失焦（近摄或模组场曲），不是没对焦
    全幅都低且很均匀       → 真没对焦，或者膜没撕

用法：

    python3 scripts/tests/ws_focus.py                       # 默认 ws://127.0.0.1:8000/ws
    python3 scripts/tests/ws_focus.py --host 10.44.213.201  # 从别的机器测
    python3 scripts/tests/ws_focus.py --frames 40 --save /tmp/best.jpg
"""

import argparse
import asyncio
import json
import struct
import sys

import cv2
import numpy as np

try:
    import aiohttp
except ImportError:
    raise SystemExit('缺 aiohttp：sudo apt install -y python3-aiohttp')


def verdict(score):
    if score < 20:
        return '没焦'
    if score < 80:
        return '偏软'
    if score < 200:
        return '可用'
    return '合焦'


def lap(gray):
    """各向同性 3x3 拉普拉斯方差。糊掉的是高频，方差掉得最直观。"""
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def analyze(img):
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    ch, cw = int(h * 0.5), int(w * 0.5)
    y0, x0 = (h - ch) // 2, (w - cw) // 2
    center = lap(gray[y0:y0 + ch, x0:x0 + cw])

    # 3x3 分区：只为了看清"哪里糊"，判级仍以中心为准
    cells = []
    for gy in range(3):
        row = []
        for gx in range(3):
            cell = gray[gy * h // 3:(gy + 1) * h // 3, gx * w // 3:(gx + 1) * w // 3]
            row.append(lap(cell))
        cells.append(row)

    return {
        'w': w,
        'h': h,
        'center': center,
        'full': lap(gray),
        'brightness': float(gray.mean()),
        'cells': cells,
    }


async def run(args):
    url = f'ws://{args.host}:{args.port}/ws'
    samples = []

    async with aiohttp.ClientSession() as sess:
        async with sess.ws_connect(url, heartbeat=None, max_msg_size=0) as ws:
            print(f'已连上 {url}，取样 {args.frames} 帧……')
            while len(samples) < args.frames:
                msg = await asyncio.wait_for(ws.receive(), timeout=10)
                if msg.type != aiohttp.WSMsgType.BINARY:
                    if msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                        raise SystemExit('连接被关闭，网页节点还在跑吗？')
                    continue
                data = msg.data
                if len(data) < 5:
                    continue
                hlen = struct.unpack('<I', data[:4])[0]
                header = json.loads(data[4:4 + hlen].decode())
                jpeg = data[4 + hlen:]
                img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
                if img is None:
                    print('  收到一帧但解不开，跳过（JPEG 不完整）')
                    continue
                st = analyze(img)
                st['bytes'] = len(jpeg)
                st['fps'] = header.get('fps')
                st['lat_ms'] = header.get('lat_ms')
                samples.append((st, img))
                print(f'  #{len(samples):2d}  {st["w"]}x{st["h"]}  '
                      f'{st["bytes"] / 1024:6.1f}KB  中心 {st["center"]:7.1f}  '
                      f'亮度 {st["brightness"]:5.1f}')

    if not samples:
        raise SystemExit('一帧都没取到')

    scores = [s['center'] for s, _ in samples]
    best_i = int(np.argmax(scores))
    best = samples[best_i][0]

    print()
    print(f'== 统计（{len(samples)} 帧）==')
    print(f'  中心清晰度  中位 {np.median(scores):.1f}  最好 {max(scores):.1f}  '
          f'最差 {min(scores):.1f}  → {verdict(np.median(scores))}')
    print(f'  全幅清晰度  {best["full"]:.1f}')
    print(f'  平均亮度    {np.mean([s["brightness"] for s, _ in samples]):.1f}'
          '   （< 40 偏暗，> 200 过曝）')
    print(f'  单帧体积    {np.median([s["bytes"] for s, _ in samples]) / 1024:.1f}KB'
          '   （同场景下越小 = 细节越少）')

    print()
    print('== 3x3 分区清晰度（最好的那一帧）==')
    for row in best['cells']:
        print('  ' + '  '.join(f'{v:8.1f}' for v in row))

    # 诊断：把"哪一块糊"翻译成"该动什么"
    center = np.median(scores)
    corners = np.mean([best['cells'][0][0], best['cells'][0][2],
                       best['cells'][2][0], best['cells'][2][2]])
    bright = np.mean([s['brightness'] for s, _ in samples])
    print()
    print('== 结论 ==')
    if bright < 40:
        print('  画面偏暗：先加 gain（0~63）或 exposure（≤333），')
        print('  欠曝时噪点会拉高方差，分数会虚高，别拿这个数判对焦。')
    if center < 20:
        print('  基本没焦。按顺序：① 撕保护膜 ② 拉到 0.5~1m 外再拧 ③ 换模组')
        print('  （帧率、码率都正常的话，链路没问题，就是光学的事）')
    elif center < 80:
        print('  有焦但软。继续微调镜头，盯这个数字的峰值而不是眼睛。')
    else:
        print(f'  中心 {center:.0f}，{verdict(center)}。')
    if center > 80 and corners < center * 0.35:
        print(f'  四角只有中心的 {corners / center:.0%}：边缘失焦，')
        print('  常见于近摄距离太近或模组场曲。退远一点再测，别硬拧镜头。')

    if args.save:
        cv2.imwrite(args.save, samples[best_i][1])
        print(f'  最好的一帧已存：{args.save}')
    return 0


def main():
    p = argparse.ArgumentParser(description='对焦体检（从网页 WebSocket 取样）')
    p.add_argument('--host', default='127.0.0.1')
    p.add_argument('--port', type=int, default=8000)
    p.add_argument('--frames', type=int, default=20)
    p.add_argument('--save', default='')
    args = p.parse_args()
    try:
        return asyncio.run(run(args))
    except (asyncio.TimeoutError, aiohttp.ClientError) as exc:
        raise SystemExit(f'连不上 {args.host}:{args.port}：{exc}') from exc


if __name__ == '__main__':
    sys.exit(main())
