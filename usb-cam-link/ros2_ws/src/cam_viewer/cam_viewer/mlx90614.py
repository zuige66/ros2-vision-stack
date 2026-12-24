"""MLX90614 非接触红外测温（I2C / SMBus），给网页「传感器」视图出物体温度。

硬件接线（树莓派 40pin 物理引脚，I2C1，和 MPU6050 共总线）：
  VCC -> 3V3 (pin 1)     GND -> GND (pin 6)
  SDA -> GPIO2 (pin 3)   SCL -> GPIO3 (pin 5)
  GY-906 等模块把 VIN 接 3.3V，SCL/SDA 直接和 MPU6050 并联（都挂 I2C1）。
  地址出厂固定 0x5A（十进制 90），和 MPU6050 的 0x68 不冲突；不需要 AD0。

读数要点：
  - 走 SMBus read word：寄存器 0x06 = TA（传感器/环境温度）、
    0x07 = TOBJ1（主物体温度）、0x08 = TOBJ2（第二目标，单区传感器恒 0）。
  - i2cdetect 用 SMBus read byte 探针，MLX90614 不支持该命令会 NACK，
    所以 i2cdetect 看不到 0x5A 不代表没接上；用 i2cget -y 1 0x5a 0x06 w
    能读到合理数值才算正常。
  - 原始值低字节先出，1 LSB = 0.02 K：°C = raw * 0.02 - 273.15。
  - MLX90614 是 SMBus 器件（上限 100kHz），树莓派 I2C1 默认 100kHz 正好，
    不要为了别的器件把总线拉到 400kHz。
  - 读温偶发失败/原始值明显异常时抛异常，由上层记录 error 并重试，
    不影响 MPU6050 姿态链路。

本文件不依赖 numpy；mock=True 时不需要 smbus2 和硬件，方便单测/演示。
"""

import math
import time

MLX90614_DEFAULT_ADDR = 0x5A

REG_TA = 0x06
REG_TOBJ1 = 0x07
REG_TOBJ2 = 0x08

LSB_KELVIN = 0.02
KELVIN_OFFSET = 273.15
MIN_C = -70.0      # 数据手册量程：-70 ~ 380 °C
MAX_C = 380.0


def raw_to_celsius(raw):
    """原始 16 位读数 -> 摄氏度（0.02 K/LSB，开尔文减 273.15）。"""
    return float(raw) * LSB_KELVIN - KELVIN_OFFSET


def _valid_raw(raw):
    """排除 0x0000 / 0xFFFF 等明显坏值；量程外也当读取失败。"""
    if not (0 < int(raw) < 0xFFFF):
        return False
    return MIN_C <= raw_to_celsius(raw) <= MAX_C


class MLX90614:
    """MLX90614 最小驱动：读物体温度与环境温度，mock 模式可无硬件演示。"""

    def __init__(self, bus=1, addr=MLX90614_DEFAULT_ADDR, mock=False):
        self.bus_no = int(bus)
        self.addr = int(addr)
        self.mock = bool(mock)
        self.i2c = None
        self._mock_t0 = time.monotonic()
        if not self.mock:
            self._open()

    def _open(self):
        try:
            from smbus2 import SMBus
        except ImportError as exc:
            raise RuntimeError(
                '缺少 smbus2（sudo apt install -y python3-smbus2）') from exc
        self.i2c = SMBus(self.bus_no)
        # 初始化失败（器件不在/读数异常）必须关掉刚打开的 /dev/i2c-N，
        # 否则每次 2 秒重试都泄漏一个 fd，约半小时后耗尽进程句柄。
        try:
            # 先读一次环境温度探活：器件不在线会立刻抛 OSError，上层好提示
            raw = self.i2c.read_word_data(self.addr, REG_TA)
            if not _valid_raw(raw):
                raise RuntimeError(
                    f'MLX90614 0x{self.addr:02x} 返回值异常：0x{raw:04x}')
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

    def _read_raw(self, reg):
        return self.i2c.read_word_data(self.addr, reg)

    def read(self):
        """返回 {'obj': 物体温度 °C, 'amb': 环境温度 °C}。失败抛异常。"""
        if self.mock:
            t = time.monotonic() - self._mock_t0
            obj = 26.5 + 2.0 * math.sin(t / 5.0) + 0.05 * math.sin(37.0 * t)
            amb = 24.2 + 0.3 * math.sin(t / 17.0)
            return {'obj': round(obj, 2), 'amb': round(amb, 2)}

        raw_obj = self._read_raw(REG_TOBJ1)
        raw_amb = self._read_raw(REG_TA)
        if not _valid_raw(raw_obj):
            raise RuntimeError(
                f'MLX90614 物体温度读数异常：0x{raw_obj:04x}')
        if not _valid_raw(raw_amb):
            raise RuntimeError(
                f'MLX90614 环境温度读数异常：0x{raw_amb:04x}')
        return {
            'obj': round(raw_to_celsius(raw_obj), 2),
            'amb': round(raw_to_celsius(raw_amb), 2),
        }
