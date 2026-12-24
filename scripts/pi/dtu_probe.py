#!/usr/bin/env python3
"""读取 Y100E（DTU 固件）的 IMEI / ICCID / CSQ 信号 / 固件 / APN。

为什么需要这个：DTU 固件的串口命令是**逗号分隔**：``config,get,imei\\r\\n``
（不是点号 ``config.getimei``；点号写法不会报错但没有任何回显，容易误判成
接线或模块坏了）。

用法（先停掉常驻上行服务，避免 2 Hz 数据写入串口干扰命令）：

    systemctl --user stop dtu-uplink
    python3 ~/usb-cam-link/scripts/pi/dtu_probe.py
    systemctl --user start dtu-uplink
"""

import argparse
import re
import sys
import time

CMD_LIST = [
    ('imei', 'config,get,imei'),
    ('iccid', 'config,get,iccid'),
    ('csq', 'config,get,csq'),
    ('firmwarever', 'config,get,firmwarever'),
    ('apn', 'config,get,apn'),
    # 网络通道当前实际生效的参数（排查"灯闪但云端没数据"最关键：常发现连的是测试服务器）
    ('ssta', 'config,get,ssta'),
    ('netstatus', 'config,get,netstatus,1'),
    ('netchaninfo', 'config,get,netchaninfo,1'),
]

SSTA_HINT = {
    '0': '系统空闲',
    '1': '不识别 SIM 卡',
    '2': '识别卡但没有网络',
    '3': '网络正常，但还没连上服务器',
    '4': '网络正常，且已连上服务器',
    '5': '设备未初始化',
}

CSQ_HINT = {
    '99': '无信号/不可测：查 4G 天线是否接在 4G 口、是否在窗边，以及供电是否足够',
    '0': '信号极弱',
}


def ask(ser, key, cmd, timeout=1.5):
    ser.reset_input_buffer()
    ser.write((cmd + '\r\n').encode('ascii'))
    deadline = time.monotonic() + timeout
    buf = b''
    while time.monotonic() < deadline:
        buf += ser.read(256)
        text = buf.decode('ascii', 'replace')
        for line in re.split(r'[\r\n]+', text):
            if line.startswith('config,' + key + ','):
                return line
        time.sleep(0.05)
    return ''


def main():
    ap = argparse.ArgumentParser(description='读取 Y100E DTU 模块状态')
    ap.add_argument('--port', default='/dev/ttyUSB0')
    ap.add_argument('--baud', type=int, default=115200)
    args = ap.parse_args()

    try:
        import serial
    except ImportError:
        raise SystemExit('缺少 pyserial：sudo apt install -y python3-serial')

    try:
        ser = serial.Serial(args.port, args.baud, timeout=0.2)
    except Exception as exc:  # noqa: BLE001
        raise SystemExit(f'打不开 {args.port}：{exc}\n'
                         '已停 dtu-uplink 了吗？USB-TTL 插好了吗？')

    print(f'串口 {args.port} @ {args.baud}')
    result = {}
    try:
        time.sleep(0.3)
        for key, cmd in CMD_LIST:
            line = ask(ser, key, cmd)
            result[key] = line
            print(f'  {key:12s} <- {line or "（无回显）"}')
    finally:
        ser.close()

    imei = result.get('imei', '').split(',')[-1] if result.get('imei') else ''
    csq_line = result.get('csq', '')
    csq = csq_line.split(',')[-1] if csq_line else ''
    print()
    if imei:
        print(f'IMEI={imei}（核对 dtu.yinerda.com「添加设备」的 IMEI 是否一致）')
    if csq:
        print(f'CSQ={csq}（0~31 正常，99=无信号；{CSQ_HINT.get(csq, "")}）')
        if csq == '99':
            print('NET 灯 100ms 快闪 = SIM 已识别但注册不上网络：优先查 4G 天线、位置、供电、卡状态')
    else:
        print('没有任何回显：确认 USB-TTL 的 TX/RX 交叉、GND 共地、波特率 115200、模块已开机')

    ssta = result.get('ssta', '').split(',')[-1] if result.get('ssta') else ''
    if ssta:
        print(f'设备状态 ssta={ssta}（{SSTA_HINT.get(ssta, "未知")}）')
    status = result.get('netstatus', '').split(',')[-1] if result.get('netstatus') else ''
    if status:
        print(f'通道1 连接状态 netstatus={status}（1=已连上服务器，0=未连接）')
    info = result.get('netchaninfo', '')
    if info and ',ok,' in info:
        fields = info.split(',ok,', 1)[1].split(',')
        proto = fields[0] if fields else '?'
        if proto == 'tcp' and len(fields) >= 8:
            print(f'通道1 配置：{proto} 串口={fields[1]} 心跳={fields[2]} '
                  f'服务器={fields[6]}:{fields[7]}')
        else:
            print(f'通道1 配置原文：{fields[:9]}')
        if proto != 'tcp' or '8.219.255.21' not in info:
            print('⚠️ 当前通道不是 TCP 指向 8.219.255.21:9000：'
                  '检查 DTU 平台参数是否保存并下发了，或按文档 §4.2 用串口直配')


if __name__ == '__main__':
    main()
