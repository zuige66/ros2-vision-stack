#!/usr/bin/env python3
"""银尔达 Y100E（Air780E）4G DTU 遥测接收端 —— 部署在公网云主机。

拓扑：
    树莓派 dtu_uplink.py → /dev/ttyUSB0 → Y100E → 4G → 本脚本 TCP:9000
    浏览器/手机 → http://<云主机IP>:9001 → 最新传感器数值（只读，无鉴权）

为什么是 TCP 透传而不是 HTTP：Y100E 的 DTU 固件把串口字节流原样转到
配置好的 TCP 地址，不需要在模块里做协议解析；Pi 端每行一条 JSON，
本脚本按行拆开、落盘 JSONL，并在网页上给出最新一帧。

只依赖 Python 标准库（云主机 3.10 不用装第三方包）。

部署示例（云主机）：
    /usr/bin/python3 /opt/y100e/receiver.py \\
        --port 9000 --http-port 9001 \\
        --file /opt/y100e/data/telemetry.jsonl

测试：echo '{"hello":1}' | nc <云主机IP> 9000
自检：curl http://<云主机IP>:9001/healthz
"""

import argparse
import json
import os
import signal
import socket
import socketserver
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_LINE = 8192          # 单行上限，防止坏数据无限吃内存
ROTATE_BYTES = 20 << 20  # 单个 JSONL 文件 20 MB，超了轮转
ROTATE_KEEP = 5          # 保留 5 个历史文件


class Store:
    """线程安全的状态：最新一帧、计数、JSONL 落盘（按大小轮转）。"""

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self.latest = None
        self.latest_at = 0.0
        self.count = 0
        self.clients = 0
        self.last_peer = ''
        self.started = time.time()
        self.bad = 0
        if path:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)

    def _rotate(self):
        try:
            if os.path.getsize(self.path) < ROTATE_BYTES:
                return
        except OSError:
            return
        for i in range(ROTATE_KEEP, 0, -1):
            src = f'{self.path}.{i - 1}' if i > 1 else self.path
            dst = f'{self.path}.{i}'
            if os.path.exists(src):
                os.replace(src, dst)

    def add(self, peer, line):
        """收到一行（已去掉换行）：能解析成 JSON 就存结构，否则存原文。

        DTU 的心跳包/注册包可能和 JSON 粘在同一行（如 ``hello{...}``）：
        从第一个 ``{`` 再尝试解析一次，避免整帧被算成坏数据或丢掉。
        """
        now = time.time()
        data = None
        try:
            data = json.loads(line)
            ok = True
        except (ValueError, TypeError):
            ok = False
            idx = line.find('{')
            if idx > 0:
                try:
                    data = json.loads(line[idx:])
                    ok = True
                except (ValueError, TypeError):
                    ok = False
        if ok:
            rec = {'ts': round(now, 3), 'peer': peer, 'data': data}
        else:
            rec = {'ts': round(now, 3), 'peer': peer, 'raw': line}
        with self.lock:
            self.count += 1
            if ok:
                self.latest = data
                self.latest_at = now
            else:
                self.bad += 1
            if self.path:
                self._rotate()
                try:
                    with open(self.path, 'a', encoding='utf-8') as f:
                        f.write(json.dumps(rec, ensure_ascii=False,
                                           separators=(',', ':')) + '\n')
                except OSError as exc:  # 落盘失败不影响接收
                    print(f'[warn] 写文件失败：{exc}', file=sys.stderr, flush=True)
        return ok, rec

    def stats(self):
        with self.lock:
            return {
                'ok': True,
                'uptime_s': round(time.time() - self.started, 1),
                'count': self.count,
                'bad': self.bad,
                'latest_at': round(self.latest_at, 3),
                'age_s': round(time.time() - self.latest_at, 2)
                if self.latest_at else None,
                'clients': self.clients,
                'last_peer': self.last_peer,
                'latest': self.latest,
            }


class Handler(socketserver.BaseRequestHandler):
    """一个 DTU TCP 连接：按 \n 切行，支持一条连接持续发、也支持断线重连。"""

    def handle(self):
        peer = f'{self.client_address[0]}:{self.client_address[1]}'
        store = self.server.store
        with store.lock:
            store.clients += 1
            store.last_peer = peer
        print(f'[conn] 接入 {peer}', flush=True)
        buf = b''
        try:
            self.request.settimeout(None)
            while True:
                chunk = self.request.recv(4096)
                if not chunk:
                    break
                buf += chunk
                while b'\n' in buf:
                    raw, buf = buf.split(b'\n', 1)
                    if len(raw) > MAX_LINE:
                        raw = raw[:MAX_LINE]
                    line = raw.strip().decode('utf-8', 'replace')
                    if not line:
                        continue
                    ok, rec = store.add(peer, line)
                    tag = 'rx' if ok else 'raw'
                    body = json.dumps(rec.get('data', rec.get('raw')),
                                      ensure_ascii=False,
                                      separators=(',', ':'))
                    if len(body) > 300:
                        body = body[:300] + '...'
                    print(f'[{tag}] {peer} {body}', flush=True)
                if len(buf) > MAX_LINE:  # 长时间没有换行，丢弃脏数据
                    buf = b''
        except (ConnectionError, OSError) as exc:
            print(f'[conn] {peer} 断开：{exc}', flush=True)
        finally:
            with store.lock:
                store.clients -= 1
            print(f'[conn] 关闭 {peer}', flush=True)


class TcpServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 32


PAGE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>4G 遥测 · Y100E</title>
<style>
 :root{color-scheme:light dark}
 *{box-sizing:border-box}
 body{margin:0;padding:28px 20px 40px;font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;
      background:#fff;color:#111}
 .wrap{max-width:900px;margin:0 auto}
 h1{font-size:22px;font-weight:700;letter-spacing:.01em;margin:0 0 20px}
 .cards{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}
 .card{background:#fafafa;border:1px solid #e6e6e6;border-radius:12px;padding:16px 18px}
 .card .k{font-size:13px;color:#666;margin-bottom:4px}
 .card .v{font-size:28px;font-weight:700;color:#111;font-variant-numeric:tabular-nums;
          white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
 .empty{grid-column:1/-1;color:#888;padding:24px 0;font-size:15px}
 @media (max-width:640px){
  body{padding:20px 14px 28px}
  h1{font-size:20px;margin-bottom:14px}
  .cards{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
  .card{padding:13px 14px}
  .card .v{font-size:23px}
 }
 @media (prefers-color-scheme:dark){
  body{background:#0a0a0a;color:#f5f5f5}
  .card{background:#161616;border-color:#2c2c2c}
  .card .k{color:#9a9a9a}
  .card .v{color:#f5f5f5}
  .empty{color:#7a7a7a}
 }
</style></head><body><div class="wrap">
<h1>4G 遥测 · 视觉感知终端</h1>
<div class="cards" id="cards"><div class="empty">等待数据…</div></div>
</div>
<script>
const LABELS = [
  ['roll','横滚 Roll (°)'], ['pitch','俯仰 Pitch (°)'], ['yaw','航向 Yaw (°)'],
  ['temp','芯片温度 (°C)'], ['ir_obj','红外物体温度 (°C)'], ['ir_amb','红外环境温度 (°C)'],
  ['hz','姿态采样 (Hz)'], ['valid','姿态有效'], ['ir_valid','红外在线']
];
function fmt(v){ return typeof v==='number' ? (Math.round(v*100)/100) : String(v); }
async function tick(){
  const box = document.getElementById('cards');
  try{
    const r = await fetch('/latest.json', {cache:'no-store'});
    const s = await r.json();
    const d = s.latest || {};
    const rows = LABELS.filter(([k]) => k in d);
    if(!rows.length){ box.innerHTML = '<div class="empty">等待数据…</div>'; return; }
    box.innerHTML = rows.map(([k,label]) =>
      `<div class="card"><div class="k">${label}</div>` +
      `<div class="v">${fmt(d[k])}</div></div>`).join('');
  }catch(e){
    box.innerHTML = '<div class="empty">连接中断，正在重试…</div>';
  }
}
tick(); setInterval(tick, 1000);
</script></body></html>
"""


class HttpHandler(BaseHTTPRequestHandler):
    store = None

    def log_message(self, fmt, *args):  # 静默访问日志，避免刷屏
        pass

    def _send(self, code, body, ctype):
        data = body if isinstance(body, bytes) else body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split('?', 1)[0]
        if path in ('/', '/index.html'):
            self._send(200, PAGE, 'text/html; charset=utf-8')
        elif path == '/latest.json':
            self._send(200, json.dumps(self.store.stats(),
                                       ensure_ascii=False),
                       'application/json; charset=utf-8')
        elif path == '/healthz':
            self._send(200, 'ok\n', 'text/plain; charset=utf-8')
        else:
            self._send(404, 'not found\n', 'text/plain; charset=utf-8')


def main():
    ap = argparse.ArgumentParser(description='Y100E 4G DTU 遥测接收端')
    ap.add_argument('--bind', default='0.0.0.0', help='监听地址')
    ap.add_argument('--port', type=int, default=9000, help='DTU TCP 端口')
    ap.add_argument('--http-port', type=int, default=9001,
                    help='状态页端口（0 关闭）')
    ap.add_argument('--file', default='/opt/y100e/data/telemetry.jsonl',
                    help='JSONL 落盘路径（空字符串关闭落盘）')
    args = ap.parse_args()

    store = Store(args.file)
    tcp = TcpServer((args.bind, args.port), Handler)
    tcp.store = store
    httpd = None
    if args.http_port:
        HttpHandler.store = store
        httpd = ThreadingHTTPServer((args.bind, args.http_port), HttpHandler)
        threading.Thread(target=httpd.serve_forever, name='http',
                         daemon=True).start()
    print(f'[ready] DTU TCP {args.bind}:{args.port}'
          + (f'，状态页 http://{args.bind}:{args.http_port}/'
             if httpd else '')
          + f'，落盘 {args.file or "(关闭)"}', flush=True)

    stop = threading.Event()

    def _sig(_signum, _frame):
        stop.set()
        threading.Thread(target=tcp.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _sig)
    signal.signal(signal.SIGINT, _sig)
    try:
        tcp.serve_forever(poll_interval=0.5)
    finally:
        tcp.server_close()
        if httpd:
            httpd.shutdown()
        print('[exit] 已停止', flush=True)


if __name__ == '__main__':
    main()
