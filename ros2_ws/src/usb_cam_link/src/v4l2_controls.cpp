#include "usb_cam_link/v4l2_controls.hpp"

#include <cctype>
#include <cerrno>
#include <cstring>
#include <string>

#include <linux/videodev2.h>
#include <sys/ioctl.h>

namespace usb_cam_link
{
namespace
{

int xioctl(int fd, unsigned long request, void * arg)
{
  int r = 0;
  do {
    r = ::ioctl(fd, request, arg);
  } while (r == -1 && errno == EINTR);
  return r;
}

std::string ctrl_name(const v4l2_queryctrl & q)
{
  return std::string(reinterpret_cast<const char *>(q.name));
}

const char * type_name(uint32_t type)
{
  switch (type) {
    case V4L2_CTRL_TYPE_INTEGER: return "int";
    case V4L2_CTRL_TYPE_BOOLEAN: return "bool";
    case V4L2_CTRL_TYPE_MENU: return "menu";
    case V4L2_CTRL_TYPE_BUTTON: return "button";
    case V4L2_CTRL_TYPE_INTEGER64: return "int64";
    case V4L2_CTRL_TYPE_CTRL_CLASS: return "class";
    case V4L2_CTRL_TYPE_STRING: return "string";
    case V4L2_CTRL_TYPE_BITMASK: return "bitmask";
    case V4L2_CTRL_TYPE_INTEGER_MENU: return "int_menu";
    default: return "other";
  }
}

std::string to_lower(std::string s)
{
  for (char & c : s) {
    c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
  }
  return s;
}

/// 符号名 -> V4L2 控件 id。
///
/// 为什么必须按 id 查：uvcvideo 的显示名是它自己拼的，
/// "Exposure Time, Absolute"、"Exposure, Dynamic Framerate" 这类名字
/// 既带逗号又和符号名不同序，拿 "exposure_absolute" 去精确比对必然失败。
/// 而 V4L2_CID_* 是规范里的常量，跨模组、跨内核版本都稳定。
/// 表里同时收了 v4l2-ctl 惯用的别名（auto_exposure 等），方便命令行直传。
uint32_t cid_of(const std::string & name)
{
  struct Alias
  {
    const char * name;
    uint32_t cid;
  };
  static const Alias kMap[] = {
    // 常规图像
    {"brightness", V4L2_CID_BRIGHTNESS},
    {"contrast", V4L2_CID_CONTRAST},
    {"saturation", V4L2_CID_SATURATION},
    {"hue", V4L2_CID_HUE},
    {"gamma", V4L2_CID_GAMMA},
    {"sharpness", V4L2_CID_SHARPNESS},
    {"backlight_compensation", V4L2_CID_BACKLIGHT_COMPENSATION},
    // 增益
    {"gain", V4L2_CID_GAIN},
    // 白平衡
    {"white_balance_temperature_auto", V4L2_CID_AUTO_WHITE_BALANCE},
    {"auto_white_balance", V4L2_CID_AUTO_WHITE_BALANCE},
    {"white_balance_automatic", V4L2_CID_AUTO_WHITE_BALANCE},
    {"white_balance_temperature", V4L2_CID_WHITE_BALANCE_TEMPERATURE},
    // 曝光
    {"exposure_auto", V4L2_CID_EXPOSURE_AUTO},
    {"auto_exposure", V4L2_CID_EXPOSURE_AUTO},
    {"exposure_absolute", V4L2_CID_EXPOSURE_ABSOLUTE},
    {"exposure_time_absolute", V4L2_CID_EXPOSURE_ABSOLUTE},
    {"exposure_auto_priority", V4L2_CID_EXPOSURE_AUTO_PRIORITY},
    {"exposure_dynamic_framerate", V4L2_CID_EXPOSURE_AUTO_PRIORITY},
    // 频闪
    {"power_line_frequency", V4L2_CID_POWER_LINE_FREQUENCY},
    // 对焦 / 云台（本项目的模组云台范围是坏的，只开放读写不做校验）
    {"focus_auto", V4L2_CID_FOCUS_AUTO},
    {"focus_absolute", V4L2_CID_FOCUS_ABSOLUTE},
    {"zoom_absolute", V4L2_CID_ZOOM_ABSOLUTE},
    {"pan_absolute", V4L2_CID_PAN_ABSOLUTE},
    {"tilt_absolute", V4L2_CID_TILT_ABSOLUTE},
  };

  for (const Alias & a : kMap) {
    if (name == a.name) {
      return a.cid;
    }
  }
  return 0;
}

/// 按名字找控件，两条路：
///   1) 认得出是符号名 -> 按标准 id 查（首选，稳）
///   2) 否则按显示名精确/忽略大小写匹配（cam_probe --set "Brightness=10" 走这条）
bool find_control(int fd, const std::string & name, v4l2_queryctrl * out)
{
  const uint32_t cid = cid_of(name);
  if (cid != 0) {
    v4l2_queryctrl q{};
    q.id = cid;
    if (xioctl(fd, VIDIOC_QUERYCTRL, &q) == 0 && !(q.flags & V4L2_CTRL_FLAG_DISABLED)) {
      if (out != nullptr) {
        *out = q;
      }
      return true;
    }
    // 这个模组没有该控件，落到下面按名字再找一次（可能调用方传的就是显示名）
  }

  const std::string want = to_lower(name);
  v4l2_queryctrl q{};
  q.id = V4L2_CTRL_FLAG_NEXT_CTRL;
  while (xioctl(fd, VIDIOC_QUERYCTRL, &q) == 0) {
    const std::string got = ctrl_name(q);
    if (got == name || to_lower(got) == want) {
      if (out != nullptr) {
        *out = q;
      }
      return true;
    }
    q.id |= V4L2_CTRL_FLAG_NEXT_CTRL;
  }
  return false;
}

/// 把 exposure_auto 切到手动：菜单项的编号各驱动不一致，按名字里的 "Manual" 找。
bool set_exposure_manual(int fd)
{
  v4l2_queryctrl qc{};
  if (!find_control(fd, "exposure_auto", &qc)) {
    return false;
  }

  int32_t target = -1;
  v4l2_querymenu qm{};
  qm.id = qc.id;
  for (int32_t i = qc.minimum; i <= qc.maximum; ++i) {
    qm.index = static_cast<uint32_t>(i);
    if (xioctl(fd, VIDIOC_QUERYMENU, &qm) == 0) {
      const std::string item(reinterpret_cast<const char *>(qm.name));
      if (item.find("Manual") != std::string::npos) {
        target = i;
        break;
      }
    }
  }
  if (target < 0) {
    target = 1;  // uvcvideo 的枚举顺序里 1 就是 Manual Mode
  }

  v4l2_control c{};
  c.id = qc.id;
  c.value = target;
  return xioctl(fd, VIDIOC_S_CTRL, &c) == 0;
}

}  // namespace

std::vector<ControlInfo> list_controls(int fd)
{
  std::vector<ControlInfo> out;

  v4l2_queryctrl q{};
  q.id = V4L2_CTRL_FLAG_NEXT_CTRL;
  while (xioctl(fd, VIDIOC_QUERYCTRL, &q) == 0) {
    ControlInfo info;
    info.id = q.id;
    info.name = ctrl_name(q);
    info.type = type_name(q.type);
    info.minimum = q.minimum;
    info.maximum = q.maximum;
    info.step = q.step;
    info.default_value = q.default_value;
    info.flags = q.flags;

    if (q.type == V4L2_CTRL_TYPE_MENU) {
      v4l2_querymenu qm{};
      qm.id = q.id;
      for (int32_t i = q.minimum; i <= q.maximum; ++i) {
        qm.index = static_cast<uint32_t>(i);
        if (xioctl(fd, VIDIOC_QUERYMENU, &qm) == 0) {
          info.menu_items.push_back(std::to_string(i) + "=" +
            std::string(reinterpret_cast<const char *>(qm.name)));
        }
      }
    } else if (q.type != V4L2_CTRL_TYPE_BUTTON && q.type != V4L2_CTRL_TYPE_CTRL_CLASS) {
      v4l2_control c{};
      c.id = q.id;
      if (xioctl(fd, VIDIOC_G_CTRL, &c) == 0) {
        info.value = c.value;
      }
    }

    // 只列用户可写的：只读项（如已弃用的 flag）对调参没用。
    if (!(q.flags & V4L2_CTRL_FLAG_DISABLED)) {
      out.push_back(info);
    }
    q.id |= V4L2_CTRL_FLAG_NEXT_CTRL;
  }

  return out;
}

bool set_control(int fd, const std::string & name, int32_t value, int32_t * applied)
{
  v4l2_queryctrl qc{};
  if (!find_control(fd, name, &qc)) {
    return false;
  }

  v4l2_control c{};
  c.id = qc.id;
  c.value = value;
  if (xioctl(fd, VIDIOC_S_CTRL, &c) == -1) {
    return false;
  }

  if (applied != nullptr) {
    // 回读：驱动会静默截断超出范围的值，不回读就不知道实际生效多少。
    v4l2_control readback{};
    readback.id = qc.id;
    *applied = (xioctl(fd, VIDIOC_G_CTRL, &readback) == 0) ? readback.value : value;
  }
  return true;
}

bool get_control(int fd, const std::string & name, int32_t * value)
{
  v4l2_queryctrl qc{};
  if (!find_control(fd, name, &qc)) {
    return false;
  }
  v4l2_control c{};
  c.id = qc.id;
  if (xioctl(fd, VIDIOC_G_CTRL, &c) == -1) {
    return false;
  }
  if (value != nullptr) {
    *value = c.value;
  }
  return true;
}

int apply_controls(int fd, const CameraControls & controls)
{
  int ok = 0;

  if (!controls.lock) {
    return 0;
  }

  // 1) 先去频闪，必须排在最前。
  //    这个控件会参与驱动内部的自动曝光策略，写在锁死曝光之后有被重算的风险；
  //    而且日光灯/LED 下不设 50Hz，画面会有横向滚动暗带，
  //    人眼看着难受，YOLO 也会被这些条纹干扰。
  //    注意菜单值是 0=Disabled / 1=50Hz / 2=60Hz，不是布尔。
  int32_t v = 0;
  if (controls.power_line_freq >= 0 &&
    set_control(fd, "power_line_frequency", controls.power_line_freq, &v))
  {
    ++ok;
  }

  // 2) 关掉"动态降帧"。不关的话手动曝光也压不住自动调整，
  //    暗光下积分时间被拉到 100ms，帧率直接掉到 10fps。
  if (set_control(fd, "exposure_auto_priority", 0, &v)) {
    ++ok;
  }

  // 3) 切手动曝光，否则下一步写的曝光值会被自动算法立刻覆盖。
  if (set_exposure_manual(fd)) {
    ++ok;
  }

  // 4) 曝光时间，单位 100µs。
  if (controls.exposure >= 0 &&
    set_control(fd, "exposure_absolute", controls.exposure, &v))
  {
    ++ok;
  }

  // 5) 增益。曝光锁死后暗处靠它提亮，代价是噪点。
  if (controls.gain >= 0 && set_control(fd, "gain", controls.gain, &v)) {
    ++ok;
  }

  // 6) 亮度最后写，前面几项会重置部分模组的默认值。
  if (controls.brightness >= 0 &&
    set_control(fd, "brightness", controls.brightness, &v))
  {
    ++ok;
  }

  return ok > 0 ? ok : -1;
}

}  // namespace usb_cam_link
