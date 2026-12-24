#!/usr/bin/env python3
"""通过串口把 Y100E（Air780E DTU 固件）的网络通道 1 直配成 TCP 客户端。

为什么需要这个：DTU 平台（dtu.yinerda.com）保存的参数如果没有成功下发，
模块会一直用出厂默认的 HTTP 测试服务器（``http://test.yinerda.com:1000``），
表现为 NET 灯 1 s 慢闪（"已连上服务器"）但自己的云端收不到任何数据。
``dtu_probe.py`` 的 ``netchaninfo`` 能直接看出这一点。

用法（先在 Pi 上停掉常驻上行，避免数据写入串口抢通道）：

    systemctl --user stop dtu-uplink
    python3 ~/usb-cam-link/scripts/pi/dtu_config_tcp.py
    # 等 25 秒让模块重启、重新注册 4G 并连服务器
    python3 ~/usb-cam-link/scripts/pi/dtu_probe.py
    systemctl --user start dtu-uplink

做了什么：
1) ``config,set,paramsrc,1`` 参数源改成"串口"（重启后不再被平台默认参数覆盖；
   以后想改回平台管理，在平台保存参数后串口发 ``config,set,paramsrc,2`` + save）。
2) ``config,set,tcp,...`` 通道 1 = TCP / uart / 心跳关 / 服务器 8.219.255.21:9000
   （心跳关是因为心跳数据会无换行混进 JSON 流；Pi 2 Hz 发数据本身就能保活）。
3) ``config,set,dcache,1`` 新连接清除缓存（断线重连不重发旧帧）。
4) ``config,set,save`` 保存并自动重启设备。
"""

import argparse
import sys
import time


def main():
    ap = argparse.ArgumentParser(description='串口直配 Y100E 网络通道为 TCP 客户端')
    ap.add_argument('--port', default='/dev/ttyUSB0')
    ap.add_argument('--baud', type=int, default=115200)
    ap.add_argument('--server', default='8.219.255.21')
    ap.add_argument('--dst-port', type=int, default=9000)
    ap.add_argument('--paramsrc', type=int, default=1, choices=(1, 2),
                    help='1=只认串口参数（推荐，防止被平台默认配置覆盖）；'
                         '2=串口和 WEB 平台都可以')
    args = ap.parse_args()

    try:
        import serial
    except ImportError:
        raise SystemExit('缺少 pyserial：sudo apt install -y python3-serial')

    try:
        s = serial.Serial(args.port, args.baud, timeout=0.6)
    except Exception as exc:  # noqa: BLE001
        raise SystemExit(f'打不开 {args.port}：{exc}\n已停 dtu-uplink 了吗？')

    def send(cmd, wait=0.9):
        s.reset_input_buffer()
        s.write((cmd + '\r\n').encode('ascii'))
        time.sleep(wait)
        text = s.read(512).decode('utf-8', 'replace').strip()
        print(f'{cmd}  =>  {text or "（无回显）"}')
        return text

    ok = True
    try:
        time.sleep(0.3)
        s.reset_input_buffer()
        ok &= ',ok' in send(f'config,set,paramsrc,{args.paramsrc}')
        tcp = (f'config,set,tcp,1,uart,0,1,hello,60,'
               f'{args.server},{args.dst_port},0,0,0,0,0,0,0,0')
        ok &= ',ok' in send(tcp)
        ok &= ',ok' in send('config,set,dcache,1')
        info = send('config,get,netchaninfo,1')
        if 'tcp' not in info or args.server not in info or str(args.dst_port) not in info:
            print('⚠️ 回显不符合预期，未保存；请检查串口/供电/模块型号')
            ok = False
        if ok:
            ok &= ',ok' in send('config,set,save', 1.0)
    finally:
        s.close()

    if ok:
        print('\n已保存，模块约 2 秒后自动重启；等 25 秒后可用 dtu_probe.py 确认')
    else:
        print('\n配置未完整成功，见上面回显', file=sys.stderr)
        raise SystemExit(1)


if __name__ == '__main__':
    main()
