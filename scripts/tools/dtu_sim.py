#!/usr/bin/env python3
"""没有 Y100E 硬件时，用本机 pty 模拟 DTU 的「串口 ↔ 4G TCP」透传。

它做的事和 Y100E 的 DTU 固件一致：
    dtu_uplink.py 写 /dev/pts/N → 本脚本原样转发 → TCP 云主机接收端；
    云主机回发的数据也会原样写回 pty，供串口一端读取。

用法（Pi 或电脑上，另开一个终端）：

    python3 scripts/tools/dtu_sim.py --peer 8.219.255.21:9000
    # stdout 第一行打印 pty 路径，例如 /dev/pts/7

    python3 scripts/pi/dtu_uplink.py --port /dev/pts/7 --hz 2 --count 5

可选：--link /tmp/ttyDTU 生成一个固定软链，免去每次看路径。
"""

import argparse
import errno
import os
import pty
import select
import signal
import socket
import sys
import threading
import time
import tty


def parse_peer(text):
    host, _, port = text.rpartition(':')
    if not host or not port.isdigit():
        raise SystemExit(f'--peer 需为 host:port，收到：{text}')
    return host, int(port)


def main():
    ap = argparse.ArgumentParser(description='模拟 Y100E 的串口→TCP 透传')
    ap.add_argument('--peer', default='8.219.255.21:9000',
                    help='云主机接收端 host:port')
    ap.add_argument('--link', default='',
                    help='可选：把 pty 软链到固定路径，如 /tmp/ttyDTU')
    args = ap.parse_args()
    host, port = parse_peer(args.peer)

    master, slave = pty.openpty()
    tty.setraw(slave)  # 关闭回显/换行转换，等价于串口 8N1 原始字节
    slave_path = os.ttyname(slave)
    if args.link:
        try:
            if os.path.lexists(args.link):
                os.unlink(args.link)
            os.symlink(slave_path, args.link)
        except OSError as exc:
            print(f'[sim] 软链失败：{exc}', file=sys.stderr, flush=True)
        slave_path = args.link

    stop = threading.Event()
    holder = {'sock': None}
    stats = {'serial_to_tcp': 0, 'tcp_to_serial': 0}

    def _sig(_s, _f):
        stop.set()

    signal.signal(signal.SIGTERM, _sig)
    signal.signal(signal.SIGINT, _sig)

    def tcp_loop():
        """连接云主机；收云主机下行写回 pty；断线 1s 重连。"""
        last_err = ''
        while not stop.is_set():
            try:
                sock = socket.create_connection((host, port), timeout=5)
                sock.settimeout(0.5)
                holder['sock'] = sock
                print(f'[sim] 已连上 {host}:{port}', file=sys.stderr, flush=True)
                while not stop.is_set() and holder['sock'] is sock:
                    try:
                        data = sock.recv(4096)
                    except socket.timeout:
                        continue
                    if not data:
                        break
                    os.write(master, data)
                    stats['tcp_to_serial'] += len(data)
            except OSError as exc:
                msg = str(exc)
                if msg != last_err:
                    last_err = msg
                    print(f'[sim] TCP 未连接/断开：{msg}；重试中',
                          file=sys.stderr, flush=True)
            finally:
                sock = holder.pop('sock', None)
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass
            if stop.wait(1.0):
                break

    th = threading.Thread(target=tcp_loop, name='tcp', daemon=True)
    th.start()

    print(slave_path, flush=True)
    try:
        while not stop.is_set():
            try:
                r, _, _ = select.select([master], [], [], 0.2)
            except (InterruptedError, OSError):
                continue
            if not r:
                continue
            try:
                data = os.read(master, 4096)
            except OSError as exc:
                if exc.errno == errno.EIO:  # 对端暂时没打开 slave
                    time.sleep(0.05)
                    continue
                raise
            if not data:
                continue
            stats['serial_to_tcp'] += len(data)
            sock = holder.get('sock')
            if sock is None:
                continue  # 断开期间丢弃，避免内存堆积
            try:
                sock.sendall(data)
            except OSError:
                pass
    finally:
        stop.set()
        try:
            os.close(master)
        except OSError:
            pass
        try:
            os.close(slave)
        except OSError:
            pass
        if args.link and os.path.islink(args.link):
            try:
                os.unlink(args.link)
            except OSError:
                pass
        print(f'[sim] 退出：串口→TCP {stats["serial_to_tcp"]} 字节，'
              f'TCP→串口 {stats["tcp_to_serial"]} 字节',
              file=sys.stderr, flush=True)


if __name__ == '__main__':
    main()
