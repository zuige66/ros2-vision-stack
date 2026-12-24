// 前端冒烟测试：不用浏览器，用最小 DOM 桩把 index.html 里的脚本跑起来，
// 再模拟"点击工具条按钮"，检查状态真的变了、文件真的下载了。
//
//   node scripts/tests/web_ui_smoke.js
//   node scripts/tests/web_ui_smoke.js path/to/index.html
//
// 为什么需要它：这台机器没有可用的无头浏览器（firefox 是 snap，起不来；
// 也没装 playwright/puppeteer），前端改动只能靠人点。这个桩能兜住
// "按钮点了没反应""文案错""下载没触发"这类问题——它们全是运行时报错，
// 静态检查（语法、id 引用）看不出来。
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const target = process.argv[2]
  || path.join(__dirname, '../../ros2_ws/src/cam_viewer/cam_viewer/web/index.html');
const html = fs.readFileSync(target, 'utf8');
// 页面里不止一个内联 <script>（embed 检测那一行短脚本 + 主脚本）；
// 主脚本是 type="module" 的内联脚本，外链模块内容为空，直接取最长即可。
const inline = [...html.matchAll(/<script(\s[^>]*)?>([\s\S]*?)<\/script>/g)]
  .map((m) => m[2])
  .sort((a, b) => b.length - a.length);
const code = inline[0] || '';

const els = new Map();
const downloads = [];
let toasts = [];

function mkEl(id) {
  const el = {
    id, textContent: '', title: '', className: '', width: 1280, height: 720,
    style: {}, _cls: new Set(), _ev: {}, hidden: false, open: false, _attrs: {},
    setAttribute(k, v) { el._attrs[k] = String(v); },
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(el._attrs, k) ? el._attrs[k] : null; },
    show() { el.open = true; },
    close() { el.open = false; },
    toDataURL: (type) => 'data:' + (type || 'image/png') + ';base64,' + 'A'.repeat(160),
    classList: {
      add: (...c) => c.forEach((x) => el._cls.add(x)),
      remove: (...c) => c.forEach((x) => el._cls.delete(x)),
      toggle: (c, force) => {
        const on = force === undefined ? !el._cls.has(c) : !!force;
        on ? el._cls.add(c) : el._cls.delete(c);
        return on;
      },
      contains: (c) => el._cls.has(c),
    },
    addEventListener: (ev, fn) => { (el._ev[ev] = el._ev[ev] || []).push(fn); },
    querySelector: () => { el._sub = el._sub || mkEl(id + '-sub'); return el._sub; },
    appendChild: () => {}, remove: () => {}, click: () => {},
    requestFullscreen: () => {},
    // 真实 DOM 里 <b> 的 parentElement 是外层 <span>，桩里给个够用的对象：
    // 页面会给这个 <span> 设 className，也会 toggle 它的 classList（如 f-sdrop 的 warn）
    get parentElement() {
      el._p = el._p || {
        className: '',
        classList: {
          _s: new Set(),
          add(c) { this._s.add(c); }, remove(c) { this._s.delete(c); },
          contains(c) { return this._s.has(c); },
          toggle(c, force) {
            const on = force === undefined ? !this._s.has(c) : !!force;
            on ? this._s.add(c) : this._s.delete(c);
            return on;
          },
        },
      };
      return el._p;
    },
    getContext: () => ctxStub,
    toBlob: (cb) => cb({ size: 512 * 1024 }),
    captureStream: () => ({ getTracks: () => [{ stop() {} }] }),
    fire(ev, arg) { (el._ev[ev] || []).forEach((f) => f(arg || { target: el })); },
  };
  return el;
}

const ctxStub = {
  drawImage() {}, strokeRect() {}, fillRect() {}, fillText() {},
  measureText: () => ({ width: 40 }),
  getImageData: (x, y, w, h) => ({ data: new Uint8ClampedArray(w * h * 4).fill(100) }),
  setTransform() {}, save() {}, restore() {}, clearRect() {},
};

function getEl(id) {
  if (!els.has(id)) els.set(id, mkEl(id));
  return els.get(id);
}

class FakeWS {
  constructor(url) { this.url = url; this.readyState = 1; FakeWS.last = this; }
  close() { this.readyState = 3; }
}

class FakeRecorder {
  static isTypeSupported() { return true; }
  constructor(stream, opts) { this.state = 'inactive'; this.options = opts; FakeRecorder.last = this; }
  start() { this.state = 'recording'; }
  stop() { this.state = 'inactive'; if (this.onstop) this.onstop(); }
}

const sandbox = {
  console,
  document: {
    getElementById: getEl,
    createElement: () => {
      const a = {
        href: '', download: '', click: () => downloads.push(a.download), remove() {},
        width: 0, height: 0,
        getContext: () => ({ drawImage() {} }),
        toDataURL: () => 'data:image/jpeg;base64,' + 'A'.repeat(80),
      };
      return a;
    },
    body: {
      appendChild() {},
      classList: {
        _s: new Set(),
        toggle(c, force) {
          const on = force === undefined ? !this._s.has(c) : !!force;
          on ? this._s.add(c) : this._s.delete(c);
          return on;
        },
        add(c) { this._s.add(c); },
        remove(c) { this._s.delete(c); },
        contains(c) { return this._s.has(c); },
      },
    },
    addEventListener() {},
    hidden: false,
    fullscreenElement: null,
    exitFullscreen() {},
  },
  window: { addEventListener() {}, MediaRecorder: FakeRecorder },
  WebSocket: FakeWS,
  MediaRecorder: FakeRecorder,
  Blob: class { constructor(parts, o) { this.size = 1e6; this.type = (o || {}).type; } },
  URL: { createObjectURL: () => 'blob:x', revokeObjectURL() {} },
  TextDecoder,
  DataView,
  Uint8Array,
  Uint8ClampedArray,
  createImageBitmap: async () => ({ width: 1280, height: 720, close() {} }),
  performance: { now: () => Date.now() },
  setTimeout: (fn, ms) => 0,
  clearTimeout: () => {},
  setInterval: () => 0,
  clearInterval: () => {},
  AbortController: class { constructor() { this.signal = {}; } abort() {} },
  fetch: async () => ({ ok: true, json: async () => (sandbox.__health || {}) }),
  location: { protocol: 'http:', host: '127.0.0.1:8000' },
  requestAnimationFrame: () => 0,
  Date,
};
sandbox.globalThis = sandbox;

const fails = [];
function check(name, cond, extra) {
  console.log(`${cond ? 'PASS' : 'FAIL'}  ${name}${extra ? '  ' + extra : ''}`);
  if (!cond) fails.push(name);
}

(async () => {
  // 首页加载时就会立刻 pollHealth() 一次。这里先给服务端一个"没有加载权重"的
  // 回答，模拟用户实际遇到的情况：检查器没开时，点"检测框"不能只说"已显示"。
  sandbox.__health = { detector: false, detector_error: '', frames_in: 100, frames_out: 100 };

  vm.runInNewContext(code, sandbox, { filename: 'index.html<script>' });

  const boxes = getEl('tb-boxes');
  const toast = getEl('toast');

  // 初始：检测框默认开，按钮应带 on
  check('初始检测框按钮是 on 状态', boxes.classList.contains('on'));

  // 点一次 → 关
  boxes.fire('click');
  check('点一次关闭检测框', !boxes.classList.contains('on'), toast.textContent);
  check('有反馈提示', /隐藏/.test(toast.textContent), toast.textContent);

  // 再点一次 → 开
  boxes.fire('click');
  check('再点一次恢复显示', boxes.classList.contains('on'));

  // 等首页那次 pollHealth 落地（fetch 是 async）
  await new Promise((r) => setImmediate(r));
  await new Promise((r) => setImmediate(r));
  check('服务端检测器状态已同步', getEl('f-det').textContent === '未启用', getEl('f-det').textContent);

  // 服务端没加载权重时，打开"检测框"必须说清原因，否则用户以为按钮坏了
  boxes.fire('click');
  boxes.fire('click');
  check('未加载模型时提示原因', /未加载检测模型/.test(toast.textContent), toast.textContent);

  // 详情面板
  const info = getEl('tb-info');
  info.fire('click');
  check('详情面板打开', getEl('details').open === true);

  // 调参面板：点开就去读 /api/controls。没有摄像头（或没装 v4l-utils）时
  // 应该给一句人话，而不是把异常抛到控制台。
  getEl('tb-tune').fire('click');
  check('调参面板打开', getEl('tune').classList.contains('show'));
  await new Promise((r) => setImmediate(r));
  await new Promise((r) => setImmediate(r));
  check('无控件时给出提示', /控件/.test(getEl('tune-list').textContent),
    getEl('tune-list').textContent);

  // 没有帧时截图应被拦住（而不是存一张黑图）
  getEl('tb-shot').fire('click');
  check('无画面时截图被拦截', /还没有画面/.test(toast.textContent), toast.textContent);

  // 喂一帧进去（构造 [4B len][JSON][JPEG]）
  const header = JSON.stringify({
    w: 1280, h: 720, bytes: 47610, det: true, infer_ms: 12.3, lat_ms: 40, n: 1, fps: 30,
    dets: [{ cls: 0, name: 'person', conf: 0.91, x1: 10, y1: 20, x2: 300, y2: 400 }],
  });
  const hb = Buffer.from(header, 'utf8');
  const lenBuf = Buffer.alloc(4);
  lenBuf.writeUInt32LE(hb.length, 0);
  const buf = Buffer.concat([lenBuf, hb, Buffer.from([0xff, 0xd8, 0xff, 0xd9])]);
  const frame = buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
  await FakeWS.last.onmessage({ data: frame });

  check('收到帧后遮罩隐藏', getEl('overlay').classList.contains('hide'));
  check('目标统计已更新', getEl('s-obj').textContent === 'person×1', getEl('s-obj').textContent);
  check('推理耗时显示', getEl('s-infer').textContent === '12.3', getEl('s-infer').textContent);

  // 有帧之后截图应该成功
  getEl('tb-shot').fire('click');
  check('截图触发了下载', downloads.length === 1, JSON.stringify(downloads));
  check('截图文件名是 png', /^远程画面_\d{8}_\d{6}\.png$/.test(downloads[0] || ''), downloads[0]);

  // 录制：桌面浏览器没有原生桥接（captureBridge=null），应明确提示用 App，
  // 而不是像以前那样假装开始录
  const rec = getEl('tb-rec');
  rec.fire('click');
  check('无桥接时录制被拦截并提示', /App/.test(toast.textContent), toast.textContent);
  check('录制按钮不进入录制态', !rec.classList.contains('rec'));

  // 摄像头 / 传感器视图切换 + /ws/imu 数据刷新
  const imuTab = getEl('tab-imu');
  imuTab.fire('click');
  check('切到传感器视图后面板显示', getEl('imu-panel').hidden === false);
  check('切到传感器视图后摄像头调参面板收起', !getEl('tune').classList.contains('show'));
  getEl('tb-tune').fire('click');
  check('传感器视图下调参按钮不会再弹出面板', !getEl('tune').classList.contains('show'));
  check('切到传感器视图后连接 /ws/imu', FakeWS.last.url.endsWith('/ws/imu'), FakeWS.last.url);
  FakeWS.last.onmessage({
    data: JSON.stringify({
      valid: true, calibrating: false, still: true, error: '',
      roll: 12.34, pitch: -5.6, yaw: 1.2,
      gx: 0.1, gy: 0.2, gz: 0.3, ax: 0.0, ay: 0.0, az: 9.8,
      temp: 36.7, hz: 99.5,
      ir_valid: true, ir_obj: 26.43, ir_amb: 24.18, ir_error: '',
    }),
  });
  check('IMU roll 数值已更新', getEl('imu-roll').textContent === '12.3', getEl('imu-roll').textContent);
  check('IMU pitch 数值已更新', getEl('imu-pitch').textContent === '-5.60', getEl('imu-pitch').textContent);
  check('IMU 状态显示静止', getEl('imu-status').textContent === '静止', getEl('imu-status').textContent);
  check('IMU 频率/芯片温度已更新', getEl('imu-rate').textContent === '100' && getEl('imu-temp').textContent === '36.7',
    getEl('imu-rate').textContent + '/' + getEl('imu-temp').textContent);
  check('红外温度已更新', getEl('ir-obj').textContent === '26.4' && getEl('ir-amb').textContent === '24.2',
    getEl('ir-obj').textContent + '/' + getEl('ir-amb').textContent);
  check('红外状态显示在线', getEl('ir-state').textContent === '在线', getEl('ir-state').textContent);
  // 红外失败不影响姿态读数：显示不可用，提示里带原因
  // （文字面板节流 50ms，等一拍再喂下一帧）
  await new Promise((r) => setTimeout(r, 70));
  FakeWS.last.onmessage({
    data: JSON.stringify({
      valid: true, calibrating: false, still: true, error: '',
      roll: 12.34, pitch: -5.6, yaw: 1.2,
      gx: 0.1, gy: 0.2, gz: 0.3, ax: 0.0, ay: 0.0, az: 9.8,
      temp: 36.7, hz: 99.5,
      ir_valid: false, ir_obj: 0.0, ir_amb: 0.0,
      ir_error: 'MLX90614 初始化失败：Remote I/O error',
    }),
  });
  check('红外不可用时姿态仍正常', getEl('imu-roll').textContent === '12.3', getEl('imu-roll').textContent);
  check('红外不可用显示不可用并清空数值', getEl('ir-state').textContent === '不可用'
    && getEl('ir-obj').textContent === '--', getEl('ir-state').textContent + '/' + getEl('ir-obj').textContent);
  check('红外提示带出错误原因',
    /MLX90614/.test(getEl('ir-card').getAttribute('data-tip') || ''));

  // I2C 总线超时（Errno 110）：姿态和红外都要标不可用，不能继续显示旧红外温度
  await new Promise((r) => setTimeout(r, 70));
  FakeWS.last.onmessage({
    data: JSON.stringify({
      valid: false, calibrating: false, still: false,
      error: '[Errno 110] Connection timed out',
      roll: 12.34, pitch: -5.6, yaw: 1.2,
      gx: 0.1, gy: 0.2, gz: 0.3, ax: 0.0, ay: 0.0, az: 9.8,
      temp: 36.7, hz: 99.5,
      ir_valid: false, ir_obj: 0.0, ir_amb: 0.0, ir_error: 'I²C 总线异常，红外暂停',
    }),
  });
  check('总线超时状态翻译为可读提示并保留原始错误',
    getEl('imu-status').textContent === '不可用：I²C 总线超时（检查接线/供电）'
    && /Errno 110/.test(getEl('imu-status').title || ''),
    getEl('imu-status').textContent + ' | ' + getEl('imu-status').title);
  check('总线超时时姿态数值清空', getEl('imu-roll').textContent === '--', getEl('imu-roll').textContent);
  check('总线超时时红外不再显示旧温度',
    getEl('ir-state').textContent === '不可用' && getEl('ir-obj').textContent === '--'
    && /红外暂停/.test(getEl('ir-card').getAttribute('data-tip') || ''),
    getEl('ir-state').textContent + '/' + getEl('ir-obj').textContent);

  // 回到摄像头视图：IMU 面板收起，重新连接 /ws
  getEl('tab-camera').fire('click');
  check('切回摄像头面板隐藏', getEl('imu-panel').hidden === true);
  check('切回摄像头重连 /ws', /\/ws(\?|$)/.test(FakeWS.last.url) && !/\/ws\/imu/.test(FakeWS.last.url), FakeWS.last.url);

  console.log(fails.length ? `\n${fails.length} 项失败` : '\n全部通过');
  process.exit(fails.length ? 1 : 0);
})().catch((e) => { console.error('脚本异常：', e); process.exit(2); });
