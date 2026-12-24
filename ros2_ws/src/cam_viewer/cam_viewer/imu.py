"""IMU（MPU6050，I2C）+ 红外测温（MLX90614，I2C），给网页「传感器」视图供数。

采样和图像推流一样分工：独立线程里读传感器、解算，只把"最新状态"放进
快照槽；WebSocket 端按 seq 变化取走。I2C 偶发失败不会拖住视频链路，
`imu_enabled: false` 时整块逻辑完全不启动，行为和以前一模一样。

硬件接线（树莓派 40pin 物理引脚，I2C1，两个传感器共总线）：
  MPU6050（姿态 0x68）：VCC -> 3V3 (pin 1)  GND -> GND (pin 6)
                        SDA -> GPIO2 (pin 3) SCL -> GPIO3 (pin 5)
                        AD0 -> GND 时地址 0x68（接 3V3 是 0x69）
  MLX90614（红外测温 0x5A）：VCC -> 3V3 (pin 1)  GND -> GND (pin 6)
                        SDA -> GPIO2 (pin 3)  SCL -> GPIO3 (pin 5)
                        和 MPU6050 并联，地址不同不冲突。
ubuntu 需在 i2c 组，且 /dev/i2c-1 存在（sudo raspi-config 开 I2C）。
红外测温失败只影响 ir_* 字段（ir_error 给原因并自动重试），不影响姿态。

滤波（默认四元数 AHRS，缺依赖自动退回内置卡尔曼）：
  默认用开源库 ahrs（https://github.com/Mayitzin/ahrs ，MIT）的 Mahony
  互补滤波（6 轴 IMU 模式，无需磁力计），四元数姿态 + 陀螺零偏在线估计；
  可选 imu_filter=madgwick；没装 ahrs/numpy 时退回内置 Kalman1D，不影响出流。
  MPU6050 的 DLPF 默认开到 3（加速度 44Hz / 陀螺 42Hz），100Hz 采样下更干净。

角度约定（和参考实现一致，避免"静着也一直漂"）：
  roll / pitch：相对启动（或重新校准）时姿态的增量。陀螺积分做预测，
      加速度计在模长接近 1g 时做观测修正，滤波在线估零偏；
  静止检测：三轴角速度都小 && 加速度接近 1g → 零速修正 + yaw 缓慢回 0；
  yaw：MPU6050 没有磁力计，只能陀螺积分，是近似航向不是绝对方向。
"""

import math
import threading
import time

from .mlx90614 import MLX90614, MLX90614_DEFAULT_ADDR

try:
    import numpy as np
    from ahrs.filters import Mahony as _AhrsMahony
    from ahrs.filters import Madgwick as _AhrsMadgwick
    from ahrs.common.orientation import acc2q as _ahrs_acc2q
    HAS_AHRS = True
except Exception:  # noqa: BLE001 - 缺 numpy/ahrs 时退回内置卡尔曼
    np = None
    HAS_AHRS = False

G = 9.80665  # 标准重力 m/s^2

# 量程 -> 灵敏度（原始 LSB 每单位）
_GYRO_SENS = {250: 131.0, 500: 65.5, 1000: 32.8, 2000: 16.4}   # LSB / (°/s)
_ACCEL_SENS = {2: 16384.0, 4: 8192.0, 8: 4096.0, 16: 2048.0}   # LSB / g

_REG = {
    'PWR_MGMT_1': 0x6B,
    'SMPLRT_DIV': 0x19,
    'CONFIG': 0x1A,
    'GYRO_CONFIG': 0x1B,
    'ACCEL_CONFIG': 0x1C,
    'ACCEL_XOUT_H': 0x3B,
}


def wrap_180(angle):
    """把角度归一化到 [-180, 180)，避免 ±180° 跳变。"""
    return (float(angle) + 180.0) % 360.0 - 180.0


def _norm(v):
    n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    return (v[0] / n, v[1] / n, v[2] / n) if n > 1e-9 else (0.0, 0.0, 1.0)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def gravity_basis(ax, ay, az):
    """三轴加速度归一化为重力方向单位向量。"""
    return _norm((float(ax), float(ay), float(az)))


def relative_tilt(g_now, g_ref):
    """当前重力相对校准基准的 roll/pitch 倾角（度）。

    以 g_ref 为"上"建基准坐标系再投影，所以传感器正放/倒放/侧放都能用，
    静止时输出就是 0；用 atan2 保留倾斜方向，也远离 ±180 分支跳变。
    """
    up = _norm(g_ref)
    fwd = _cross(up, (0.0, 1.0, 0.0))
    if _dot(fwd, fwd) < 1e-8:       # up 与 Y 平行时换参考轴
        fwd = _cross(up, (1.0, 0.0, 0.0))
    fwd = _norm(fwd)
    right = _norm(_cross(fwd, up))

    along_up = _dot(g_now, up)
    along_right = _dot(g_now, right)
    along_fwd = _dot(g_now, fwd)
    roll = math.degrees(math.atan2(along_right, along_up))    # 绕前轴
    pitch = math.degrees(math.atan2(-along_fwd, along_up))    # 绕右轴
    return wrap_180(roll), wrap_180(pitch)


class Kalman1D:
    """一维姿态卡尔曼滤波：状态 x = [angle, gyro_bias]。

    角度用陀螺积分做预测，加速度计角度做观测，bias 在线估计并扣除。
    观测在 accel_ok=False 时直接跳过，避免运动加速度把角度拽飞。
    """

    def __init__(self, q_angle=0.001, q_bias=0.003, r_measure=0.03):
        self.q_angle = float(q_angle)
        self.q_bias = float(q_bias)
        self.r_measure = float(r_measure)
        self.angle = 0.0
        self.bias = 0.0
        self.P = [[0.0, 0.0], [0.0, 0.0]]

    def reset(self, angle=0.0, bias=0.0):
        self.angle = float(angle)
        self.bias = float(bias)
        self.P = [[0.0, 0.0], [0.0, 0.0]]

    def update(self, measured_angle, gyro_rate, dt, accel_ok=True):
        dt = max(1e-4, min(float(dt), 0.25))
        p00, p01 = self.P[0]
        p10, p11 = self.P[1]

        # 预测：陀螺积分（扣除当前估计零偏）
        self.angle += dt * (float(gyro_rate) - self.bias)
        p00 += dt * (dt * p11 - p01 - p10 + self.q_angle)
        p01 -= dt * p11
        p10 -= dt * p11
        p11 += self.q_bias * dt

        # 观测更新：加速度计角度可信时才用
        if accel_ok:
            s = p00 + self.r_measure
            if s > 1e-12:
                k0 = p00 / s
                k1 = p10 / s
                y = wrap_180(float(measured_angle) - self.angle)
                self.angle += k0 * y
                self.bias += k1 * y
                p00_t, p01_t = p00, p01
                p00 -= k0 * p00_t
                p01 -= k0 * p01_t
                p10 -= k1 * p00_t
                p11 -= k1 * p01_t
        self.P = [[p00, p01], [p10, p11]]
        return self.angle

    def zero_velocity_update(self, strength=0.02):
        """静止时把估计零偏继续收敛，抑制残漂。"""
        self.bias *= (1.0 - strength)


class AhrsFilter:
    """ahrs 库的四元数姿态滤波（Mahony / Madgwick，6 轴 IMU 模式）。

    坐标系沿用 ahrs 约定：q 把传感器机体坐标转到世界坐标（世界 Z 朝上），
    传感器静止时加速度计读数指向 +g（Z 朝上即 az≈+9.8）。
    - update() 输入工程单位（加速度 m/s^2、角速度 °/s），返回
      (机体坐标系下重力单位向量, 相对校准姿态的航向角°)
    - gravity_body() 给 relative_tilt 用，roll/pitch 的定义和旧实现完全一致
    - accel_ok=False 时传零加速度：只做陀螺积分，不被运动加速度带偏
    """

    def __init__(self, kind='mahony', rate=100.0):
        kind = (kind or 'mahony').lower()
        if kind not in ('mahony', 'madgwick'):
            kind = 'mahony'
        self.kind = kind
        self.rate = max(1.0, float(rate))
        self.q = np.array([1.0, 0.0, 0.0, 0.0])
        self.q_ref = self.q.copy()
        if kind == 'madgwick':
            self._f = _AhrsMadgwick(frequency=self.rate)
        else:
            # k_P：姿态误差反馈增益；k_I：陀螺零偏积分增益（ahrs 默认值）
            self._f = _AhrsMahony(
                frequency=self.rate, k_P=1.0, k_I=0.3)

    def reset_from_accel(self, ax, ay, az):
        """用重力方向初始化姿态，并把当前姿态记为相对基准（静止输出 0）。"""
        a = np.array([float(ax), float(ay), float(az)], dtype=float)
        if np.linalg.norm(a) < 1e-6:
            a = np.array([0.0, 0.0, 1.0])
        q = np.asarray(_ahrs_acc2q(a), dtype=float)
        n = np.linalg.norm(q)
        self.q = q / n if n > 1e-9 else np.array([1.0, 0.0, 0.0, 0.0])
        self.q_ref = self.q.copy()
        if hasattr(self._f, 'b'):
            self._f.b = np.zeros(3)      # 重新校准后零偏从头估
        return self.q

    def update(self, ax, ay, az, gx_dps, gy_dps, gz_dps, dt, accel_ok=True):
        gyr = np.array([gx_dps, gy_dps, gz_dps], dtype=float) * (
            math.pi / 180.0)
        acc = (np.array([ax, ay, az], dtype=float) if accel_ok
               else np.zeros(3))
        q = np.asarray(
            self._f.updateIMU(self.q, gyr, acc, dt=float(dt)), dtype=float)
        n = np.linalg.norm(q)
        if n > 1e-9:
            q = q / n
        self.q = q
        return self.gravity_body(), self.relative_yaw()

    def gravity_body(self):
        """当前姿态下重力方向在机体坐标系的单位向量（R(q)^T·e_z）。"""
        w, x, y, z = self.q
        return _norm((2.0 * (x * z - w * y),
                      2.0 * (y * z + w * x),
                      1.0 - 2.0 * (x * x + y * y)))

    def relative_yaw(self):
        """相对校准姿态、绕校准时机体 Z 轴的航向角（度，ZYX 欧拉）。"""
        w, x, y, z = self.q
        rw, rx, ry, rz = self.q_ref
        # q_rel = conj(q_ref) * q
        cw, cx, cy, cz = rw, -rx, -ry, -rz
        qw = cw * w - cx * x - cy * y - cz * z
        qx = cw * x + cx * w + cy * z - cz * y
        qy = cw * y - cx * z + cy * w + cz * x
        qz = cw * z + cx * y - cy * x + cz * w
        yaw = math.degrees(math.atan2(
            2.0 * (qw * qz + qx * qy),
            1.0 - 2.0 * (qy * qy + qz * qz)))
        return wrap_180(yaw)


def _to_int16(high, low):
    v = (high << 8) | low
    return v - 65536 if v >= 32768 else v


class MPU6050:
    """MPU6050 最小驱动：初始化寄存器、读 14 字节、静止校准零偏。"""

    def __init__(self, bus=1, addr=0x68, gyro_range=250, accel_range=2,
                 dlpf=3, sample_div=9, mock=False):
        self.bus_no = int(bus)
        self.addr = int(addr)
        self.gyro_range = int(gyro_range)
        self.accel_range = int(accel_range)
        self.dlpf = int(dlpf)
        self.sample_div = int(sample_div)
        self.mock = bool(mock)
        self.gyro_sens = _GYRO_SENS[self.gyro_range]
        self.accel_sens = _ACCEL_SENS[self.accel_range]
        self.gyro_bias = [0.0, 0.0, 0.0]   # 原始 LSB
        self.g_ref = (0.0, 0.0, 1.0)       # 校准时的重力单位向量
        self.i2c = None
        self._mock_t0 = time.monotonic()
        self._mock_calibrating = False
        if not self.mock:
            self._open()

    def _open(self):
        try:
            from smbus2 import SMBus
        except ImportError as exc:
            raise RuntimeError(
                '缺少 smbus2（sudo apt install -y python3-smbus2）') from exc
        self.i2c = SMBus(self.bus_no)
        # 器件没应答时及时关掉 fd：否则节点反复重连会耗尽 Too many open files
        try:
            self.i2c.write_byte_data(self.addr, _REG['PWR_MGMT_1'], 0x80)  # reset
            time.sleep(0.1)
            self.i2c.write_byte_data(self.addr, _REG['PWR_MGMT_1'], 0x01)  # 唤醒
            self.i2c.write_byte_data(self.addr, _REG['CONFIG'], self.dlpf & 0x07)
            self.i2c.write_byte_data(
                self.addr, _REG['SMPLRT_DIV'], self.sample_div & 0xFF)
            self.i2c.write_byte_data(
                self.addr, _REG['GYRO_CONFIG'],
                {250: 0, 500: 1, 1000: 2, 2000: 3}[self.gyro_range] << 3)
            self.i2c.write_byte_data(
                self.addr, _REG['ACCEL_CONFIG'],
                {2: 0, 4: 1, 8: 2, 16: 3}[self.accel_range] << 3)
            time.sleep(0.05)
        except Exception:  # noqa: BLE001
            self.close()
            raise

    def close(self):
        if self.i2c is not None:
            try:
                self.i2c.close()
            except Exception:  # noqa: BLE001 - 关闭失败无所谓
                pass
            self.i2c = None

    def read_raw(self):
        """返回 (ax, ay, az, gx, gy, gz, temp_raw) 原始 LSB。"""
        if self.mock:
            return self._mock_raw()
        b = self.i2c.read_i2c_block_data(
            self.addr, _REG['ACCEL_XOUT_H'], 14)
        ax = _to_int16(b[0], b[1])
        ay = _to_int16(b[2], b[3])
        az = _to_int16(b[4], b[5])
        temp = _to_int16(b[6], b[7])
        gx = _to_int16(b[8], b[9])
        gy = _to_int16(b[10], b[11])
        gz = _to_int16(b[12], b[13])
        return ax, ay, az, gx, gy, gz, temp

    def _mock_raw(self):
        """无硬件自检/演示：带零漂的缓慢摆动 + 噪声。"""
        t = time.monotonic() - self._mock_t0
        if self._mock_calibrating:
            return (0, 0, int(self.accel_sens),
                    int(3.0 * self.gyro_sens), int(-1.5 * self.gyro_sens),
                    int(0.4 * self.gyro_sens), 0)
        roll = 12.0 * math.sin(0.7 * t)
        pitch = 8.0 * math.sin(0.45 * t)
        roll_rate = 12.0 * 0.7 * math.cos(0.7 * t)
        pitch_rate = 8.0 * 0.45 * math.cos(0.45 * t)
        ax = -math.sin(math.radians(pitch)) * self.accel_sens
        ay = math.sin(math.radians(roll)) * self.accel_sens
        az = math.cos(math.radians(roll)) * math.cos(math.radians(pitch)) \
            * self.accel_sens
        ax += 180.0 * math.sin(31.0 * t)
        ay += 180.0 * math.sin(27.0 * t)
        gx = (roll_rate + 3.0) * self.gyro_sens + 40.0 * math.sin(23.0 * t)
        gy = (pitch_rate - 1.5) * self.gyro_sens + 40.0 * math.sin(19.0 * t)
        gz = 0.4 * self.gyro_sens
        return (int(ax), int(ay), int(az), int(gx), int(gy), int(gz), 0)

    def calibrate(self, samples=200, delay=0.01):
        """静止时求陀螺零偏和重力基准方向（默认约 2 秒，期间保持不动）。"""
        sx = sy = sz = 0.0
        axs = ays = azs = 0.0
        self._mock_calibrating = True
        try:
            for _ in range(int(samples)):
                ax, ay, az, gx, gy, gz, _ = self.read_raw()
                sx += gx
                sy += gy
                sz += gz
                axs += ax
                ays += ay
                azs += az
                time.sleep(delay)
        finally:
            self._mock_calibrating = False
        n = float(max(1, int(samples)))
        self.gyro_bias = [sx / n, sy / n, sz / n]
        # 相对基准：记录校准时的重力方向，而不是假设传感器正放
        self.g_ref = gravity_basis(axs / n, ays / n, azs / n)
        return list(self.gyro_bias)

    def read(self):
        """读一次并换算工程单位。返回 dict（见下方字段）。"""
        ax, ay, az, gx, gy, gz, temp_raw = self.read_raw()
        ax_ms2 = ax / self.accel_sens * G
        ay_ms2 = ay / self.accel_sens * G
        az_ms2 = az / self.accel_sens * G
        gx_dps = (gx - self.gyro_bias[0]) / self.gyro_sens
        gy_dps = (gy - self.gyro_bias[1]) / self.gyro_sens
        gz_dps = (gz - self.gyro_bias[2]) / self.gyro_sens
        temp_c = temp_raw / 340.0 + 36.71

        g_now = gravity_basis(ax, ay, az)
        acc_roll, acc_pitch = relative_tilt(g_now, self.g_ref)
        gn = math.sqrt((ax / self.accel_sens) ** 2
                       + (ay / self.accel_sens) ** 2
                       + (az / self.accel_sens) ** 2)
        return {
            'ax': ax_ms2, 'ay': ay_ms2, 'az': az_ms2,
            'gx': gx_dps, 'gy': gy_dps, 'gz': gz_dps,
            'temp': temp_c,
            'acc_roll': acc_roll, 'acc_pitch': acc_pitch,
            # 模长接近 1g 才信加速度计（无运动加速度干扰）
            'acc_ok': abs(gn - 1.0) < 0.15,
        }


def _blank_state(**over):
    """快照默认值。字段和前端 /health 直接消费的 JSON 对齐。"""
    st = {
        'valid': False,
        'calibrating': False,
        'still': False,
        't': 0.0,
        'roll': 0.0,
        'pitch': 0.0,
        'yaw': 0.0,
        'gx': 0.0,
        'gy': 0.0,
        'gz': 0.0,
        'ax': 0.0,
        'ay': 0.0,
        'az': 0.0,
        'temp': 0.0,
        'hz': 0.0,
        'mock': False,
        'filter': '',
        'error': '',
        # 红外测温（MLX90614）：ir_obj 物体温度 / ir_amb 环境温度（°C）
        'ir_valid': False,
        'ir_obj': 0.0,
        'ir_amb': 0.0,
        'ir_error': '',
    }
    st.update(over)
    return st


class ImuReader(threading.Thread):
    """后台线程：初始化 → 校准 → 按 rate 循环读传感器并更新快照。

    快照里带递增的 seq，WebSocket 端只按 seq 变化推，不会重复推同一帧。
    硬件不在线不退出，记录 error 并每 2 秒重试 → 插回传感器后自动恢复。
    """

    def __init__(self, bus=1, addr=0x68, rate=100.0, mock=False,
                 filter_kind='mahony', dlpf=3,
                 ir_enabled=True, ir_bus=1, ir_addr=MLX90614_DEFAULT_ADDR,
                 ir_hz=4.0, ir_mock=False):
        super().__init__(name='imu-reader', daemon=True)
        self.bus = int(bus)
        self.addr = int(addr)
        self.rate = max(1.0, float(rate))
        self.mock = bool(mock)
        self.filter_kind = (filter_kind or 'mahony').lower()
        self.dlpf = int(dlpf)

        # 红外测温（MLX90614）：和 MPU6050 共用 I2C1，独立重试/降级
        self.ir_enabled = bool(ir_enabled)
        self.ir_bus = int(ir_bus)
        self.ir_addr = int(ir_addr)
        self.ir_hz = max(0.2, float(ir_hz))
        self.ir_mock = bool(ir_mock)
        self._thermo = None
        self._ir_next_t = 0.0
        self._ir_retry_t = 0.0
        self._ir_state = {
            'ir_valid': False, 'ir_obj': 0.0, 'ir_amb': 0.0,
            'ir_error': 'disabled' if not self.ir_enabled else '',
        }

        self._lock = threading.Lock()
        self._stop_ev = threading.Event()
        self._seq = 0
        self._state = _blank_state(
            mock=self.mock,
            ir_error='disabled' if not self.ir_enabled else '')
        self.filter_name = 'kalman'

        self._sensor = None
        self._kf_roll = Kalman1D()
        self._kf_pitch = Kalman1D()
        self._ahrs = None
        self._yaw = 0.0
        self._yaw_off = 0.0
        self._last_t = None
        self._push_times = []

        # 静止判定与 yaw 回收参数（与参考实现同口径）
        self.still_gyro_th = 1.5     # °/s
        self.still_acc_th = 0.35     # m/s^2（偏离 1g）
        self.yaw_decay = 0.5         # 每秒衰减比例

    # ---------- 对外接口 ----------

    def stop(self):
        self._stop_ev.set()
        if self._sensor is not None:
            self._sensor.close()
        if self._thermo is not None:
            try:
                self._thermo.close()
            except Exception:  # noqa: BLE001 - 停线程时关闭失败无所谓
                pass
            self._thermo = None

    def snapshot(self):
        """返回 (状态 dict 的浅拷贝, seq)。"""
        with self._lock:
            return dict(self._state), self._seq

    def health(self):
        """给 /health 的精简版（不带 seq、ax 等细节也一并带上无妨）。"""
        st, _ = self.snapshot()
        return st

    # ---------- 内部实现 ----------

    def _publish(self, **fields):
        with self._lock:
            self._state.update(fields)
            self._state['t'] = round(time.time(), 3)
            self._seq += 1

    def _mark_bus_down(self, error):
        """姿态读取失败：I2C 总线异常时红外也暂停，清掉旧值避免前端显示过期温度。"""
        if self._thermo is not None:
            try:
                self._thermo.close()
            except Exception:  # noqa: BLE001 - 关句柄失败不掩盖原错误
                pass
            self._thermo = None
        self._ir_state = {
            'ir_valid': False, 'ir_obj': 0.0, 'ir_amb': 0.0,
            'ir_error': 'I²C 总线异常，红外暂停',
        }
        self._publish(
            valid=False, calibrating=False, still=False,
            error=error, **self._ir_state)

    def _open(self):
        # 重新打开期间红外也暂停：清掉旧温度，避免前端把上次读数当实时值
        self._thermo = None
        self._ir_state = {
            'ir_valid': False, 'ir_obj': 0.0, 'ir_amb': 0.0,
            'ir_error': 'disabled' if not self.ir_enabled else '',
        }
        self._publish(
            calibrating=True, valid=False, error='', still=False,
            **self._ir_state)
        sensor = MPU6050(
            bus=self.bus, addr=self.addr, mock=self.mock, dlpf=self.dlpf)
        try:
            bias = sensor.calibrate(samples=200, delay=0.01)
        except Exception:  # noqa: BLE001 - 初始化读取失败也要释放 i2c 句柄
            sensor.close()
            raise
        self._sensor = sensor
        self._kf_roll.reset(0.0, 0.0)
        self._kf_pitch.reset(0.0, 0.0)
        self._yaw = 0.0
        self._yaw_off = 0.0
        self._last_t = None
        self._push_times = []
        # 滤波：优先 ahrs 四元数（mahony/madgwick），没装就退回内置卡尔曼
        want = self.filter_kind
        if want in ('mahony', 'madgwick') and HAS_AHRS:
            self._ahrs = AhrsFilter(kind=want, rate=self.rate)
            self._ahrs.reset_from_accel(*sensor.g_ref)
            self.filter_name = want
        else:
            self._ahrs = None
            self.filter_name = 'kalman'
        self._publish(
            calibrating=False, valid=False, error='',
            mock=self.mock, filter=self.filter_name)
        # 红外测温尝试打开：失败只记 ir_error，姿态链路照常
        self._ir_next_t = 0.0
        self._ir_retry_t = 0.0
        if self.ir_enabled:
            self._try_open_ir()
        self._publish(**self._ir_state)
        return bias

    # ---------- 红外测温（MLX90614）----------

    def _try_open_ir(self):
        """尝试打开 MLX90614；失败不抛错，记录 ir_error 并等 2 秒再试。"""
        try:
            self._thermo = MLX90614(
                bus=self.ir_bus, addr=self.ir_addr, mock=self.ir_mock)
            self._ir_next_t = 0.0
            self._ir_state = {
                'ir_valid': False, 'ir_obj': 0.0, 'ir_amb': 0.0,
                'ir_error': '',
            }
            return True
        except Exception as exc:  # noqa: BLE001 - 红外缺失不能拖垮姿态
            self._thermo = None
            self._ir_next_t = 0.0
            self._ir_retry_t = time.monotonic() + 2.0
            self._ir_state = {
                'ir_valid': False, 'ir_obj': 0.0, 'ir_amb': 0.0,
                'ir_error': f'MLX90614 初始化失败：{exc}',
            }
            return False

    def _poll_ir(self, now):
        """按 ir_hz 读一次红外；失败关闭句柄，下轮按 2 秒退避重连。"""
        if not self.ir_enabled:
            return
        if self._thermo is None:
            if now < self._ir_retry_t or not self._try_open_ir():
                return
        if now < self._ir_next_t:
            return
        self._ir_next_t = now + 1.0 / self.ir_hz
        try:
            d = self._thermo.read()
            self._ir_state = {
                'ir_valid': True,
                'ir_obj': round(float(d['obj']), 2),
                'ir_amb': round(float(d['amb']), 2),
                'ir_error': '',
            }
        except Exception as exc:  # noqa: BLE001
            try:
                self._thermo.close()
            except Exception:  # noqa: BLE001
                pass
            self._thermo = None
            self._ir_retry_t = now + 2.0
            self._ir_state = {
                'ir_valid': False, 'ir_obj': 0.0, 'ir_amb': 0.0,
                'ir_error': f'MLX90614 读取失败：{exc}',
            }

    def _read_and_update(self):
        d = self._sensor.read()
        now = time.monotonic()
        dt = (1.0 / self.rate) if self._last_t is None else (now - self._last_t)
        if dt <= 0 or dt > 0.5:
            dt = 1.0 / self.rate
        self._last_t = now

        acc_norm = math.sqrt(d['ax'] ** 2 + d['ay'] ** 2 + d['az'] ** 2)
        still = (abs(d['gx']) < self.still_gyro_th
                 and abs(d['gy']) < self.still_gyro_th
                 and abs(d['gz']) < self.still_gyro_th
                 and abs(acc_norm - G) < self.still_acc_th)
        if self._ahrs is not None:
            g_body, yaw_raw = self._ahrs.update(
                d['ax'], d['ay'], d['az'],
                d['gx'], d['gy'], d['gz'], dt, accel_ok=d['acc_ok'])
            roll, pitch = relative_tilt(g_body, self._sensor.g_ref)
            self._yaw = wrap_180(yaw_raw - self._yaw_off)
        else:
            roll = self._kf_roll.update(
                d['acc_roll'], d['gx'], dt, accel_ok=d['acc_ok'])
            pitch = self._kf_pitch.update(
                d['acc_pitch'], d['gy'], dt, accel_ok=d['acc_ok'])
            self._yaw = wrap_180(self._yaw + d['gz'] * dt)

        if still:
            if self._ahrs is not None:
                # 静止时把显示航向缓慢拉回 0：只挪显示偏移，不改滤波状态
                k = min(1.0, self.yaw_decay * dt)
                self._yaw_off = wrap_180(self._yaw_off + self._yaw * k)
                self._yaw = wrap_180(yaw_raw - self._yaw_off)
            else:
                self._kf_roll.zero_velocity_update()
                self._kf_pitch.zero_velocity_update()
                self._yaw = wrap_180(
                    self._yaw * max(0.0, 1.0 - self.yaw_decay * dt))

        self._push_times.append(now)
        if len(self._push_times) > 50:
            del self._push_times[0]
        if len(self._push_times) > 1:
            span = self._push_times[-1] - self._push_times[0]
            hz = (len(self._push_times) - 1) / span if span > 0 else 0.0
        else:
            hz = 0.0

        self._poll_ir(now)
        self._publish(
            valid=True,
            calibrating=False,
            still=bool(still),
            roll=round(wrap_180(roll), 2),
            pitch=round(wrap_180(pitch), 2),
            yaw=round(self._yaw, 2),
            gx=round(d['gx'], 2),
            gy=round(d['gy'], 2),
            gz=round(d['gz'], 2),
            ax=round(d['ax'], 3),
            ay=round(d['ay'], 3),
            az=round(d['az'], 3),
            temp=round(d['temp'], 1),
            hz=round(hz, 1),
            filter=self.filter_name,
            error='',
            **self._ir_state,
        )

    def run(self):
        while not self._stop_ev.is_set():
            if self._sensor is None:
                try:
                    self._open()
                except Exception as exc:  # noqa: BLE001 - 硬件问题不能拖垮节点
                    self._mark_bus_down(str(exc))
                    self._stop_ev.wait(2.0)
                    continue
            t0 = time.monotonic()
            try:
                self._read_and_update()
            except Exception as exc:  # noqa: BLE001
                # I2C 掉线/读失败：关掉下轮重开，网页仍然能看
                try:
                    self._sensor.close()
                except Exception:  # noqa: BLE001
                    pass
                self._sensor = None
                self._ir_retry_t = 0.0
                self._mark_bus_down(f'读取失败：{exc}')
                self._stop_ev.wait(1.0)
                continue
            delay = max(0.0, 1.0 / self.rate - (time.monotonic() - t0))
            self._stop_ev.wait(delay)
