// V4L2 控件（曝光 / 增益 / 亮度 / 去频闪）的下发与回读
//
// 为什么单独拎出来：摄像头模组的默认值几乎一定是"自动曝光"，
// 而自动曝光在暗光下会把积分时间拉到 100ms，帧率直接从 30fps 掉到 10fps。
// 所以必须在 open() 之后、开流之前把控件锁死，而且顺序不能乱：
//   去频闪 -> 关动态降帧 -> 切手动曝光 -> 写曝光时间 -> 写增益 -> 写亮度
// 写完还要回读，因为驱动会静默截断超范围的值。
// 去频闪排第一是因为它参与驱动内部的自动曝光策略，
// 写在锁死曝光之后有被重算的风险。
//
// 命名有坑，必须两套都支持：
//   - 命令行/日志用内核的显示名，如 "Brightness"、"Exposure Time, Absolute"
//   - 代码内部用 V4L2 的符号名，如 "brightness"、"exposure_absolute"
// 前者由 uvcvideo 自己拼、各模组可能不同，后者是 V4L2 规范固定的。
// find_control() 先试符号名映射到 V4L2_CID_*，再退回显示名精确匹配。

#ifndef USB_CAM_LINK__V4L2_CONTROLS_HPP_
#define USB_CAM_LINK__V4L2_CONTROLS_HPP_

#include <cstdint>
#include <string>
#include <vector>

namespace usb_cam_link
{

/// 一个控件的取值范围与当前值，探测工具用它打印能力表。
struct ControlInfo
{
  uint32_t id = 0;
  std::string name;
  std::string type;     ///< int / bool / menu / button ...
  int32_t minimum = 0;
  int32_t maximum = 0;
  int32_t step = 0;
  int32_t default_value = 0;
  int32_t value = 0;
  int32_t flags = 0;
  std::vector<std::string> menu_items;
};

/// 列出设备支持的全部控件。失败返回空 vector。
std::vector<ControlInfo> list_controls(int fd);

/// 按名字写一个整型控件。name 可以是符号名（"brightness"）或内核显示名
/// （"Brightness"）。成功返回 true，并把驱动实际生效的值写进 applied。
bool set_control(int fd, const std::string & name, int32_t value, int32_t * applied = nullptr);

/// 按名字读一个整型控件，失败返回 false。name 规则同 set_control。
bool get_control(int fd, const std::string & name, int32_t * value);

/// 摄像头采集相关的控件集合。字段为负表示"不改这一项"。
struct CameraControls
{
  int32_t exposure = 250;      ///< exposure_absolute，单位 100µs（250 = 25ms，够 30fps）
  int32_t gain = 0;
  int32_t brightness = 0;
  /// power_line_frequency：0=Disabled 1=50Hz 2=60Hz。国内用 50Hz 消横向频闪带。
  /// 负值表示不改；设 0 会让部分模组自己猜，所以默认直接给 1。
  int32_t power_line_freq = 1;
  bool lock = true;            ///< false 时保留驱动默认的自动曝光
};

/// 按固定顺序锁死控件，返回成功写入的项数，全失败返回 -1。
int apply_controls(int fd, const CameraControls & controls);

}  // namespace usb_cam_link

#endif  // USB_CAM_LINK__V4L2_CONTROLS_HPP_
