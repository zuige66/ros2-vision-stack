// cam_probe —— 摄像头"体检"工具，纯 C++，不依赖 ROS
//
// 插上 USB 摄像头之后第一件事永远是跑它，用来回答四个问题：
//   1) 这个 /dev/videoN 是不是真正的采集节点（UVC 会同时注册 metadata 节点，
//      选错节点表现为"能打开但一帧都出不来"）
//   2) 驱动是谁、挂在哪条 USB 总线上
//   3) 支持哪些像素格式、每种格式下有哪些分辨率、每个分辨率能跑多少帧
//   4) 曝光/增益/亮度这些控件存不存在、范围多少、当前值多少
//
// 单独编译（还没装 ROS 时也能用）：
//   bash scripts/wsl/04_build_probe_only.sh
// 等价的手工命令。注意这一行故意不写续行反斜杠：
//   // 注释里以 \ 结尾会被当成续行，触发 -Wcomment 警告
//   g++ -O2 -std=c++17 src/probe_main.cpp src/v4l2_camera.cpp src/v4l2_controls.cpp -Iinclude -o /tmp/cam_probe
//
// 用法：
//   cam_probe                         扫描 /dev/video0..9
//   cam_probe /dev/video2             只看一个节点
//   cam_probe /dev/video0 --brief     不列格式，只看能力和控件（快）
//   cam_probe /dev/video0 --set exposure_absolute=200 --set gain=80
//   cam_probe /dev/video0 --format YUYV:640x480:20

#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <utility>
#include <vector>

#include <fcntl.h>
#include <linux/videodev2.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <unistd.h>

#include "usb_cam_link/v4l2_camera.hpp"
#include "usb_cam_link/v4l2_controls.hpp"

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

void print_separator()
{
  std::printf("------------------------------------------------------------\n");
}

/// 枚举一个节点支持的全部格式 / 分辨率 / 帧率。
void dump_formats(int fd)
{
  std::printf("\n[格式]\n");

  v4l2_fmtdesc fmt{};
  fmt.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
  fmt.index = 0;

  bool any = false;
  while (xioctl(fd, VIDIOC_ENUM_FMT, &fmt) == 0) {
    any = true;
    const std::string fourcc = usb_cam_link::fourcc_to_string(fmt.pixelformat);
    std::printf("  %s  %-28s %s\n", fourcc.c_str(),
      reinterpret_cast<const char *>(fmt.description),
      (fmt.flags & V4L2_FMT_FLAG_COMPRESSED) ? "(压缩)" : "");

    v4l2_frmsizeenum size{};
    size.pixel_format = fmt.pixelformat;
    size.index = 0;

    while (xioctl(fd, VIDIOC_ENUM_FRAMESIZES, &size) == 0) {
      std::vector<std::pair<int, int>> wh;
      if (size.type == V4L2_FRMSIZE_TYPE_DISCRETE) {
        wh.emplace_back(static_cast<int>(size.discrete.width),
          static_cast<int>(size.discrete.height));
      } else {
        // stepwise / continuous：驱动只给区间，实际可用分辨率是驱动自己挑的
        std::printf("      %s:%ux%u ~ %ux%u (步进 %ux%u)\n",
          size.type == V4L2_FRMSIZE_TYPE_STEPWISE ? "区间" : "连续",
          size.stepwise.min_width, size.stepwise.min_height,
          size.stepwise.max_width, size.stepwise.max_height,
          size.stepwise.step_width, size.stepwise.step_height);
        break;
      }

      for (const auto & s : wh) {
        std::string fps_list;
        v4l2_frmivalenum iv{};
        iv.pixel_format = fmt.pixelformat;
        iv.width = static_cast<uint32_t>(s.first);
        iv.height = static_cast<uint32_t>(s.second);
        iv.index = 0;
        while (xioctl(fd, VIDIOC_ENUM_FRAMEINTERVALS, &iv) == 0) {
          if (iv.type == V4L2_FRMIVAL_TYPE_DISCRETE) {
            if (iv.discrete.numerator > 0) {
              const double fps = static_cast<double>(iv.discrete.denominator) /
                static_cast<double>(iv.discrete.numerator);
              char buf[32];
              std::snprintf(buf, sizeof(buf), "%.0f", fps);
              if (!fps_list.empty()) {
                fps_list += ",";
              }
              fps_list += buf;
            }
          } else {
            fps_list = "区间";
            break;
          }
          ++iv.index;
        }

        std::printf("      %4dx%-4d  帧率: %s\n", s.first, s.second,
          fps_list.empty() ? "驱动未上报" : fps_list.c_str());
      }
      ++size.index;
    }

    // 有的驱动不支持 ENUM_FRAMESIZES，那就只报格式
    if (size.index == 0) {
      std::printf("      (驱动不支持枚举分辨率)\n");
    }
    ++fmt.index;
  }

  if (!any) {
    std::printf("  (一个格式都枚举不到，大概率选错了节点)\n");
  }
}

void dump_current_format(int fd)
{
  v4l2_format f{};
  f.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
  if (xioctl(fd, VIDIOC_G_FMT, &f) == -1) {
    return;
  }
  std::printf("\n[当前格式] %s %ux%u stride=%u sizeimage=%u\n",
    usb_cam_link::fourcc_to_string(f.fmt.pix.pixelformat).c_str(),
    f.fmt.pix.width, f.fmt.pix.height,
    f.fmt.pix.bytesperline, f.fmt.pix.sizeimage);
}

void dump_controls(int fd)
{
  const auto controls = usb_cam_link::list_controls(fd);
  std::printf("\n[控件] 共 %zu 项（只列驱动实际支持的）\n", controls.size());
  if (controls.empty()) {
    std::printf("  一项都没有：可能是选到了 metadata 节点，或者驱动没暴露 UVC 控件\n");
    return;
  }

  std::printf("  %-28s %-7s %-22s %s\n", "名称", "类型", "范围", "当前值");
  for (const auto & c : controls) {
    std::string range = std::to_string(c.minimum) + " ~ " + std::to_string(c.maximum);
    if (c.step > 1) {
      range += " (步进 " + std::to_string(c.step) + ")";
    }
    std::printf("  %-28s %-7s %-22s %d\n", c.name.c_str(), c.type.c_str(),
      range.c_str(), c.value);
    for (const auto & item : c.menu_items) {
      std::printf("      - %s\n", item.c_str());
    }
  }
}

bool path_exists(const std::string & p)
{
  struct stat st{};
  return ::stat(p.c_str(), &st) == 0;
}

void probe_one(const std::string & device, bool brief)
{
  print_separator();

  const int fd = ::open(device.c_str(), O_RDWR | O_NONBLOCK, 0);
  if (fd < 0) {
    std::printf("%s  打不开: %s\n", device.c_str(), std::strerror(errno));
    if (errno == EBUSY) {
      std::printf("  -> 设备正被别的进程占用（另一个采集进程 / systemd 服务 / Cheese 之类）\n");
    }
    if (errno == EACCES) {
      std::printf("  -> 当前用户不在 video 组：sudo usermod -aG video $USER 后重新登录\n");
    }
    return;
  }

  v4l2_capability cap{};
  if (xioctl(fd, VIDIOC_QUERYCAP, &cap) == -1) {
    std::printf("%s  VIDIOC_QUERYCAP 失败: %s\n", device.c_str(), std::strerror(errno));
    ::close(fd);
    return;
  }

  const uint32_t caps = (cap.capabilities & V4L2_CAP_DEVICE_CAPS) ?
    cap.device_caps : cap.capabilities;
  const bool is_capture = (caps & V4L2_CAP_VIDEO_CAPTURE) != 0;
  const bool can_stream = (caps & V4L2_CAP_STREAMING) != 0;

  std::printf("%s\n", device.c_str());
  std::printf("  驱动    : %s\n", reinterpret_cast<const char *>(cap.driver));
  std::printf("  设备名  : %s\n", reinterpret_cast<const char *>(cap.card));
  std::printf("  总线    : %s\n", reinterpret_cast<const char *>(cap.bus_info));
  std::printf("  能力    : %s%s%s\n",
    is_capture ? "视频采集 " : "",
    can_stream ? "流式IO " : "",
    (caps & V4L2_CAP_READWRITE) ? "读写IO" : "");

  if (!is_capture) {
    std::printf("  -> 这不是采集节点，UVC 的 metadata 节点就是长这样，换下一个 /dev/videoN\n");
    ::close(fd);
    return;
  }
  if (!can_stream) {
    std::printf("  -> 不支持 streaming I/O，本项目用不了\n");
    ::close(fd);
    return;
  }

  dump_current_format(fd);
  if (!brief) {
    dump_formats(fd);
  }
  dump_controls(fd);

  ::close(fd);
}

void usage(const char * argv0)
{
  std::printf(
    "用法:\n"
    "  %s [设备] [选项]\n\n"
    "选项:\n"
    "  --brief                 不枚举格式，只看能力和控件\n"
    "  --format SPEC           设格式并回读，SPEC 形如 YUYV:640x480:20\n"
    "  --set NAME=VALUE        写控件，可重复，如 --set exposure_absolute=200\n\n"
    "例子:\n"
    "  %s                             # 扫描 /dev/video0..9\n"
    "  %s /dev/video0 --brief         # 只看能力和控件\n"
    "  %s /dev/video0 --set gain=100  # 调增益并回读\n",
    argv0, argv0, argv0, argv0);
}

/// 解析 YUYV:640x480:20 这种规格。
bool parse_format_spec(const std::string & spec, std::string * fourcc, int * w, int * h, double * fps)
{
  const size_t c1 = spec.find(':');
  if (c1 == std::string::npos) {
    return false;
  }
  const size_t c2 = spec.find(':', c1 + 1);
  *fourcc = spec.substr(0, c1);
  const std::string size = (c2 == std::string::npos) ?
    spec.substr(c1 + 1) : spec.substr(c1 + 1, c2 - c1 - 1);
  const size_t x = size.find('x');
  if (x == std::string::npos) {
    return false;
  }
  *w = std::atoi(size.substr(0, x).c_str());
  *h = std::atoi(size.substr(x + 1).c_str());
  *fps = (c2 == std::string::npos) ? 0.0 : std::atof(spec.substr(c2 + 1).c_str());
  return fourcc->size() == 4 && *w > 0 && *h > 0;
}

}  // namespace

int main(int argc, char ** argv)
{
  std::string device;
  bool brief = false;
  std::vector<std::string> sets;
  std::string format_spec;

  for (int i = 1; i < argc; ++i) {
    const std::string a = argv[i];
    if (a == "-h" || a == "--help") {
      usage(argv[0]);
      return 0;
    } else if (a == "--brief") {
      brief = true;
    } else if (a == "--set" && i + 1 < argc) {
      sets.emplace_back(argv[++i]);
    } else if (a == "--format" && i + 1 < argc) {
      format_spec = argv[++i];
    } else if (!a.empty() && a[0] != '-') {
      device = a;
    } else {
      usage(argv[0]);
      return 1;
    }
  }

  // 有 --set / --format 时必须指定单个设备
  if (!sets.empty() || !format_spec.empty()) {
    if (device.empty()) {
      std::printf("--set / --format 需要显式指定设备，例如 cam_probe /dev/video0 --set gain=100\n");
      return 1;
    }

    usb_cam_link::V4l2Camera cam;
    std::string err;
    if (!cam.open_device(device, &err)) {
      std::printf("%s\n", err.c_str());
      return 1;
    }

    if (!format_spec.empty()) {
      std::string fourcc;
      int w = 0;
      int h = 0;
      double fps = 0.0;
      if (!parse_format_spec(format_spec, &fourcc, &w, &h, &fps)) {
        std::printf("--format 格式不对，应该像 YUYV:640x480:20\n");
        return 1;
      }
      if (!cam.set_format(fourcc, w, h, fps, &err)) {
        std::printf("%s\n", err.c_str());
        return 1;
      }
      const auto & f = cam.format();
      std::printf("已设格式: 请求 %s %dx%d@%.1f -> 实际 %s %dx%d@%.1f stride=%d\n",
        fourcc.c_str(), w, h, fps, f.fourcc.c_str(), f.width, f.height, f.fps, f.bytesperline);
    }

    for (const auto & kv : sets) {
      const size_t eq = kv.find('=');
      if (eq == std::string::npos) {
        std::printf("--set 的参数应该像 exposure_absolute=200，收到 \"%s\"\n", kv.c_str());
        continue;
      }
      const std::string name = kv.substr(0, eq);
      const int32_t value = std::atoi(kv.substr(eq + 1).c_str());
      int32_t applied = 0;
      if (usb_cam_link::set_control(cam.fd(), name, value, &applied)) {
        std::printf("已写 %s = %d，驱动实际生效 %d\n", name.c_str(), value, applied);
      } else {
        std::printf("写 %s 失败：控件不存在或被拒绝（先不加 --set 跑一遍看支持哪些）\n",
          name.c_str());
      }
    }
    return 0;
  }

  if (!device.empty()) {
    probe_one(device, brief);
    return 0;
  }

  // 扫描模式
  int found = 0;
  for (int i = 0; i < 10; ++i) {
    const std::string p = "/dev/video" + std::to_string(i);
    if (!path_exists(p)) {
      continue;
    }
    ++found;
    probe_one(p, brief);
  }

  if (found == 0) {
    print_separator();
    std::printf("没有找到任何 /dev/video* 设备。按顺序排查：\n"
                "  1) lsusb 有没有看到摄像头\n"
                "  2) dmesg | tail -30 有没有 uvcvideo 的注册日志\n"
                "  3) WSL 里还要确认 USB 已经 attach（Windows 侧 usbipd list 状态为 Attached）\n");
    return 1;
  }

  std::printf("\n共发现 %d 个节点。选带\"视频采集\"且控件不为空的那个，写进 cam.yaml 的 device。\n",
    found);
  return 0;
}
