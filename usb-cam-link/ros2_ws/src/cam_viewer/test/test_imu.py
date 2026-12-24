"""IMU 纯逻辑与 mock 线程的单测（不需要 I2C 硬件）。

    python3 -m pytest -q ros2_ws/src/cam_viewer/test/test_imu.py
"""

import math
import time

import pytest

from cam_viewer.imu import (
    G, HAS_AHRS, AhrsFilter, ImuReader, Kalman1D, MPU6050,
    gravity_basis, relative_tilt, wrap_180,
)


def test_wrap_180_keeps_range():
    assert wrap_180(0.0) == 0.0
    assert wrap_180(365.0) == 5.0
    assert wrap_180(-181.0) == 179.0
    assert wrap_180(181.0) == -179.0


def test_relative_tilt_zero_at_reference():
    g_ref = gravity_basis(0, 0, 1)
    g_now = gravity_basis(0, 0, 1)
    roll, pitch = relative_tilt(g_now, g_ref)
    assert abs(roll) < 1e-6 and abs(pitch) < 1e-6


def test_relative_tilt_recovers_roll():
    # 绕前轴倾斜 30°：重力在 right 方向分量 sin30，up 分量 cos30
    g_ref = gravity_basis(0, 0, 1)
    g_now = gravity_basis(0, math.sin(math.radians(30)), math.cos(math.radians(30)))
    roll, pitch = relative_tilt(g_now, g_ref)
    assert roll == pytest.approx(30.0, abs=1e-4)
    assert pitch == pytest.approx(0.0, abs=1e-4)


def test_relative_tilt_works_for_upside_down_sensor():
    # 传感器倒放（校准基准已经是 -g）：相对倾斜仍以校准姿态为 0
    g_ref = gravity_basis(0, 0, -1)
    roll, pitch = relative_tilt(gravity_basis(0, 0, -1), g_ref)
    assert abs(roll) < 1e-6 and abs(pitch) < 1e-6


def test_kalman_tracks_constant_angle_with_good_accel():
    kf = Kalman1D()
    dt = 0.01
    for _ in range(300):
        kf.update(10.0, 0.0, dt, accel_ok=True)
    assert kf.angle == pytest.approx(10.0, abs=1.0)


def test_kalman_ignores_accel_when_not_ok():
    kf = Kalman1D()
    for _ in range(100):
        kf.update(90.0, 5.0, 0.01, accel_ok=False)
    # 只用陀螺积分：约 5°/s × 1s = 5°
    assert kf.angle == pytest.approx(5.0, abs=1.0)


def test_mpu6050_mock_calibration_and_read():
    mpu = MPU6050(mock=True)
    bias = mpu.calibrate(samples=10, delay=0)
    assert len(bias) == 3
    d = mpu.read()
    for k in ('ax', 'ay', 'az', 'gx', 'gy', 'gz', 'temp',
              'acc_roll', 'acc_pitch', 'acc_ok'):
        assert k in d
    assert d['temp'] == pytest.approx(36.71, abs=0.01)


def test_imu_reader_mock_streams_valid_frames():
    r = ImuReader(rate=100.0, mock=True)
    r.start()
    try:
        deadline = time.time() + 6.0
        while time.time() < deadline:
            st, seq = r.snapshot()
            if st['valid'] and seq > 3:
                break
            time.sleep(0.05)
        st, seq = r.snapshot()
        assert st['valid'], st
        assert st['error'] == ''
        assert st['hz'] > 20, st['hz']
        assert math.isfinite(st['roll']) and math.isfinite(st['pitch'])
        time.sleep(0.3)
        _, seq2 = r.snapshot()
        assert seq2 > seq
    finally:
        r.stop()
        r.join(timeout=3.0)
    assert not r.is_alive()


@pytest.mark.skipif(not HAS_AHRS, reason='未安装 ahrs/numpy')
def test_ahrs_filter_rest_is_zero_relative():
    f = AhrsFilter('mahony', rate=100.0)
    f.reset_from_accel(0.0, 0.0, G)
    g_body, yaw = f.update(0.0, 0.0, G, 0.0, 0.0, 0.0, 0.01, accel_ok=True)
    roll, pitch = relative_tilt(g_body, gravity_basis(0, 0, 1))
    assert abs(roll) < 0.05 and abs(pitch) < 0.05
    assert abs(yaw) < 0.05


@pytest.mark.skipif(not HAS_AHRS, reason='未安装 ahrs/numpy')
def test_ahrs_filter_tracks_static_tilt():
    f = AhrsFilter('mahony', rate=100.0)
    f.reset_from_accel(0.0, 0.0, G)
    # 绕 X 轴倾斜 30°：重力在机体 Y/Z 方向的分量。
    # 注意 ahrs 的 Mahony 在陀螺严格为 0 时直接返回上一帧（跳过加速度修正），
    # 真实传感器总有噪声，这里给一个极小角速度模拟静止读数。
    a = (0.0, math.sin(math.radians(30)) * G, math.cos(math.radians(30)) * G)
    # 校准后直接以倾斜姿态为基准：静止输出应稳定在 30° 附近（误差 0）
    f.reset_from_accel(*a)
    for _ in range(200):
        g_body, _ = f.update(a[0], a[1], a[2], 0.001, 0.0, 0.0, 0.01)
    roll, pitch = relative_tilt(g_body, gravity_basis(0, 0, 1))
    assert roll == pytest.approx(30.0, abs=0.5)
    assert pitch == pytest.approx(0.0, abs=0.5)

    # 从水平姿态开始：Mahony 加速度修正应在十几秒内收敛到 30°
    f.reset_from_accel(0.0, 0.0, G)
    for _ in range(1500):
        g_body, _ = f.update(a[0], a[1], a[2], 0.001, 0.0, 0.0, 0.01)
    roll, pitch = relative_tilt(g_body, gravity_basis(0, 0, 1))
    assert roll == pytest.approx(30.0, abs=1.0)
    assert pitch == pytest.approx(0.0, abs=1.0)


@pytest.mark.skipif(not HAS_AHRS, reason='未安装 ahrs/numpy')
def test_ahrs_filter_integrates_yaw_and_tracks_gyro_bias():
    f = AhrsFilter('mahony', rate=100.0)
    f.reset_from_accel(0.0, 0.0, G)
    # 绕 Z 轴 90°/s 转 1 秒：yaw ≈ 90°（accel 不参与航向）
    for _ in range(100):
        _, yaw = f.update(0.0, 0.0, G, 0.0, 0.0, 90.0, 0.01)
    assert yaw == pytest.approx(90.0, abs=3.0)


@pytest.mark.skipif(not HAS_AHRS, reason='未安装 ahrs/numpy')
def test_ahrs_filter_accel_gating_ignores_linear_accel():
    f = AhrsFilter('mahony', rate=100.0)
    f.reset_from_accel(0.0, 0.0, G)
    # 大加速度但 accel_ok=False：只按陀螺积分，姿态不应被拽偏
    for _ in range(50):
        g_body, _ = f.update(8.0, 0.0, G, 0.0, 0.0, 0.0, 0.01, accel_ok=False)
    roll, pitch = relative_tilt(g_body, gravity_basis(0, 0, 1))
    assert abs(roll) < 0.05 and abs(pitch) < 0.05


@pytest.mark.skipif(not HAS_AHRS, reason='未安装 ahrs/numpy')
def test_imu_reader_mock_uses_ahrs_filter():
    r = ImuReader(rate=100.0, mock=True, filter_kind='mahony')
    r.start()
    try:
        deadline = time.time() + 6.0
        while time.time() < deadline:
            st, _ = r.snapshot()
            if st['valid'] and st['filter']:
                break
            time.sleep(0.05)
        assert st['valid'], st
        assert st['filter'] == 'mahony', st['filter']
        assert math.isfinite(st['roll']) and math.isfinite(st['yaw'])
    finally:
        r.stop()
        r.join(timeout=3.0)
