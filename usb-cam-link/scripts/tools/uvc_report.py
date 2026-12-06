#!/usr/bin/env python3
"""直接解析 USB 配置描述符，列出 UVC 摄像头的能力（格式/分辨率/帧率/控件）。

为什么不用 v4l2-ctl：v4l2-ctl 要求 /dev/video* 可打开，在容器、CI、受限
shell 里常被隔离；而 /sys/bus/usb/devices/<dev>/descriptors 里就有完整的
UVC 描述符，只读、不需要 root、不需要设备节点。

    python3 scripts/tools/uvc_report.py              # 自动找所有 UVC 设备
    python3 scripts/tools/uvc_report.py /sys/bus/usb/devices/3-5

注意：这里读到的是"设备自报的能力"，也就是驱动能给你的上限。
实际可控的控件范围、步进、默认值仍要用 cam_probe / v4l2-ctl 实测，
因为有些厂商会把 bmControls 位域写错（本项目两颗模组的 Pan/Tilt 就是坏的）。
"""
import os
import sys
import glob
import struct

GUIDS = {
    "5955593200001000800000aa00389b71": "YUYV",
    "4e56313200001000800000aa00389b71": "NV12",
    "4934323000001000800000aa00389b71": "I420",
}
FMT_SUB = {
    0x04: "UNCOMPRESSED", 0x06: "MJPEG", 0x08: "MPEG-1", 0x0A: "MPEG-2 TS",
    0x0C: "MPEG-2 PS", 0x0E: "H.264", 0x10: "H.264 Simulcast", 0x12: "FRAME_BASED",
}
FRAME_SUB = {0x05, 0x07, 0x09, 0x0B, 0x0F, 0x11, 0x13}

CTRL = ["scanning_mode", "auto_exposure_mode", "auto_exposure_priority",
        "exposure_time_absolute", "focus_absolute", "focus_auto",
        "iris_absolute", "iris_relative", "zoom_absolute", "zoom_relative",
        "pan_tilt_absolute", "pan_tilt_relative", "roll_absolute", "roll_relative",
        "reserved_14", "reserved_15", "privacy", "digital_window",
        "region_of_interest", "reserved_19"]
PU = ["brightness", "contrast", "hue", "saturation", "sharpness", "gamma",
      "white_balance_temperature", "white_balance_component", "backlight_compensation",
      "gain", "power_line_frequency", "hue_auto", "white_balance_temperature_auto",
      "white_balance_component_auto", "digital_multiplier", "digital_multiplier_limit",
      "analog_video_standard", "analog_video_lock_status", "contrast_auto", "reserved_19"]


def read_text(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def find_uvc_devices():
    """有 VideoControl 接口（class 0x0e / subclass 0x01）的就是 UVC 设备。"""
    out = []
    for dev in sorted(glob.glob("/sys/bus/usb/devices/*")):
        if not os.path.isdir(dev):
            continue
        for itf in glob.glob(dev + ":*"):
            try:
                cls = int(read_text(os.path.join(itf, "bInterfaceClass")), 16)
                sub = int(read_text(os.path.join(itf, "bInterfaceSubClass")), 16)
            except ValueError:
                continue
            if cls == 0x0E and sub == 0x01:
                out.append(dev)
                break
    return out


def bcd(v):
    """0x0150 -> 1.50（BCD 编码，别当成普通整数）"""
    return "%x.%02x" % ((v >> 8) & 0xF, v & 0xFF)


def video_nodes(dev):
    """按 interface number 对应到 /sys/class/video4linux 的节点名。

    videoN/device 指向的是接口（3-5:1.0），而 dev 是设备（3-5），
    所以要比父目录，直接比 realpath 永远不相等。
    """
    nodes = []
    dev_real = os.path.realpath(dev)
    for v in sorted(glob.glob("/sys/class/video4linux/video*")):
        try:
            if os.path.dirname(os.path.realpath(os.path.join(v, "device"))) == dev_real:
                nodes.append(os.path.basename(v))
        except OSError:
            pass
    return nodes


def parse(path):
    data = open(path, "rb").read()
    cur_cls = cur_sub = None
    cur_alt = 0
    cur = None
    fmts = []
    bcd_uvc = None
    num_fmts = None
    ct = pu = xu = None

    i = 0
    while i + 2 <= len(data):
        blen, btype = data[i], data[i + 1]
        b = data[i:i + blen]
        if blen < 2 or i + blen > len(data):
            break
        if btype == 0x04:                                   # INTERFACE
            cur_alt, cur_cls, cur_sub = b[3], b[5], b[6]
            cur = None
        elif btype == 0x24 and cur_cls == 0x0E:              # CS_INTERFACE
            st = b[2]
            if cur_sub == 0x01 and cur_alt == 0:            # VideoControl
                if st == 0x01 and blen >= 12:
                    bcd_uvc = struct.unpack_from("<H", b, 3)[0]
                elif st == 0x02 and blen >= 18:             # Camera Terminal
                    # UVC 1.1 的 bmControls 是 3 字节，1.5 是 4 字节
                    n = 3 if blen == 18 else 4
                    ct = {"id": b[3], "type": struct.unpack_from("<H", b, 4)[0],
                          "focal": struct.unpack_from("<HHH", b, 8),
                          "bm": int.from_bytes(b[14:14 + n], "little")}
                elif st == 0x05 and blen >= 11:             # Processing Unit
                    sz = b[7]
                    pu = {"id": b[3], "src": b[4], "bm": int.from_bytes(b[8:8 + sz], "little")}
                elif st == 0x06 and blen >= 21:             # Extension Unit
                    xu = {"id": b[3], "guid": b[4:20].hex(), "nctrl": b[20]}
            elif cur_sub == 0x02 and cur_alt == 0:          # VideoStreaming
                if st == 0x01 and blen >= 12:
                    num_fmts = b[3]
                elif st in FMT_SUB:
                    name = GUIDS.get(b[5:21].hex(), "RAW") if st == 0x04 else FMT_SUB[st]
                    cur = {"fmt": name, "nframes": b[4], "frames": []}
                    fmts.append(cur)
                elif st in FRAME_SUB and cur is not None and blen >= 26:
                    w, h = struct.unpack_from("<HH", b, 5)
                    minbr, maxbr, maxbuf, dflt = struct.unpack_from("<IIII", b, 9)
                    nint = b[25]
                    ivs = []
                    if nint == 0 and blen >= 38:            # 连续区间
                        ivs.append(("cont",) + struct.unpack_from("<III", b, 26))
                    else:
                        for k in range(nint):
                            off = 26 + 4 * k
                            if off + 4 <= blen:
                                ivs.append(("disc", struct.unpack_from("<I", b, off)[0]))
                    cur["frames"].append({"i": b[3], "w": w, "h": h, "maxbr": maxbr,
                                          "maxbuf": maxbuf, "dflt": dflt, "ivs": ivs})
        i += blen
    return {"bcd_uvc": bcd_uvc, "num_fmts": num_fmts, "fmts": fmts,
            "ct": ct, "pu": pu, "xu": xu}


def report(dev):
    name = read_text(os.path.join(dev, "product")) or read_text(os.path.join(dev, "idProduct"))
    vid = read_text(os.path.join(dev, "idVendor"))
    pid = read_text(os.path.join(dev, "idProduct"))
    print("=" * 72)
    print("设备      : %s  (%s:%s)" % (name, vid, pid))
    print("序列号    : %s" % (read_text(os.path.join(dev, "serial")) or "-"))
    print("固件版本  : %s (bcdDevice)" % (read_text(os.path.join(dev, "bcdDevice")) or "-"))
    print("总线速率  : %s Mbps" % (read_text(os.path.join(dev, "speed")) or "?"))
    print("节点      : %s" % (", ".join(video_nodes(dev)) or "无"))
    print("sysfs     : %s" % dev)

    try:
        r = parse(os.path.join(dev, "descriptors"))
    except OSError as e:
        print("读不了描述符：%s" % e)
        return

    print("UVC 版本  : %s   bNumFormats: %s"
          % (bcd(r["bcd_uvc"] or 0), r["num_fmts"]))
    for f in r["fmts"]:
        print("\n[%s] %d 个帧描述符" % (f["fmt"], len(f["frames"])))
        for fr in sorted(f["frames"], key=lambda x: -x["w"] * x["h"]):
            fps = []
            for t in fr["ivs"]:
                if t[0] == "disc":
                    fps.append("%.2f" % (1e7 / t[1]) if t[1] else "-")
                else:
                    lo = 1e7 / t[2] if t[2] else 0
                    hi = 1e7 / t[1] if t[1] else 0
                    fps.append("%.1f~%.1f(step %d)" % (lo, hi, t[3]))
            print("  %5dx%-5d 默认 %-8s 可选 %-20s maxbuf %.2f MB"
                  % (fr["w"], fr["h"], "%.2ffps" % (1e7 / fr["dflt"]) if fr["dflt"] else "-",
                     ", ".join(fps) or "-", fr["maxbuf"] / 1048576))

    print()
    if r["ct"]:
        ct = r["ct"]
        on = [CTRL[k] for k in range(20) if ct["bm"] >> k & 1]
        fmin, fmax, _ = ct["focal"]
        print("Camera Terminal id=%d %s  控件: %s"
              % (ct["id"], "定焦" if fmin == fmax else "变焦 %d~%d" % (fmin, fmax),
                 ", ".join(on) or "无"))
        if not (ct["bm"] >> 3 & 1):
            print("  ⚠ 描述符未声明 exposure_time_absolute —— 标准 V4L2 曝光控件可能不存在")
    if r["pu"]:
        on = [PU[k] for k in range(20) if r["pu"]["bm"] >> k & 1]
        print("Processing Unit id=%d 控件: %s" % (r["pu"]["id"], ", ".join(on) or "无"))
    if r["xu"]:
        print("Extension Unit id=%d guid=%s %d 个私有控件（厂商自定义，uvcvideo 不解释语义）"
              % (r["xu"]["id"], r["xu"]["guid"], r["xu"]["nctrl"]))


def main():
    targets = sys.argv[1:] or find_uvc_devices()
    if not targets:
        print("没找到 UVC 设备（/sys/bus/usb/devices 下没有 class 0x0e/0x01 接口）")
        return 1
    for dev in targets:
        report(dev.rstrip("/"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
