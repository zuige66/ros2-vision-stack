// usb_cam 采集节点：V4L2 -> JPEG -> sensor_msgs/CompressedImage
//
// 三条铁律（都是从参考项目的实测里抄来的，改动前先读注释）：
//   1) QoS 必须 BEST_EFFORT + KEEP_LAST(1)。YUYV 640x480 一帧 600KB，
//      可靠传输 + 深队列一旦下游跟不上，积压只增不减，延迟几百毫秒起步。
//      实时视频宁丢帧不排队，发布端和订阅端都要这么设，只设一端没用。
//   2) buffers 必须 > 1，等于 1 时驱动要等缓冲区回收才能重新入队，帧率砍半。
//   3) 控件在 open() 之后、STREAMON 之前锁死，顺序见 v4l2_controls.cpp。
//
// 与参考项目的差别：采集走自己写的 V4L2 ioctl/mmap（不用 OpenCV 的
// VideoCapture），这样能拿到驱动的原始时间戳、协商结果和控件能力表，
// 也正好对应"USB 驱动怎么把数据交到用户态"这条主线。

#include <linux/videodev2.h>

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <memory>
#include <string>
#include <vector>

#include <opencv2/core.hpp>
#include <opencv2/imgcodecs.hpp>
#include <opencv2/imgproc.hpp>
#include <rclcpp/rclcpp.hpp>
#include <sensor_msgs/msg/compressed_image.hpp>

#include "usb_cam_link/v4l2_camera.hpp"
#include "usb_cam_link/v4l2_controls.hpp"

namespace usb_cam_link
{

namespace
{

/// MJPG 直通前的最低成本结构校验：看 SOI 和 EOI 两个标记。
///
/// 为什么需要它：usbip 之类的虚拟 USB 总线在等时传输里丢/错字节时，
/// 内核**常常不置** V4L2_BUF_FLAG_ERROR，驱动把坏帧当好帧交上来。
/// 实测（640x480 MJPG）：5 帧里 3 帧头不是 FFD8 或尾不是 FFD9，
/// 浏览器仍能"解码"这种半截 JPEG，于是画面上半部撕裂、下半部糊成灰块。
///
/// 校验成本只有几次字节比较，对每帧 10KB 的 MJPG 完全可忽略；
/// 而 YUYV 走的是转码分支，没有 JPEG 结构可查，不适用。
bool jpeg_intact(const Frame & f)
{
  if (f.size < 4) {
    return false;
  }
  if (f.data[0] != 0xFF || f.data[1] != 0xD8) {
    return false;  // 开头不是 SOI
  }
  // 尾巴上允许有 1~3 字节填充（个别模组会补 0），在最后 4 字节内找 EOI。
  for (size_t i = 0; i + 1 < f.size && i < 4; ++i) {
    if (f.data[f.size - 1 - i] == 0xD9 && f.data[f.size - 2 - i] == 0xFF) {
      return true;
    }
  }
  return false;
}

}  // namespace

class CamNode : public rclcpp::Node
{
public:
  CamNode()
  : rclcpp::Node("usb_cam")
  {
    device_ = declare_parameter<std::string>("device", "/dev/video0");
    topic_ = declare_parameter<std::string>("topic", "/image_raw/compressed");
    width_ = declare_parameter<int>("width", 1280);
    height_ = declare_parameter<int>("height", 720);
    fps_ = declare_parameter<double>("fps", 30.0);
    fourcc_ = declare_parameter<std::string>("fourcc", "MJPG");
    quality_ = declare_parameter<int>("quality", 80);
    frame_id_ = declare_parameter<std::string>("frame_id", "camera_optical_frame");
    buffers_ = declare_parameter<int>("buffers", 4);
    timeout_ms_ = declare_parameter<int>("timeout_ms", 1000);
    print_every_ = declare_parameter<int>("print_every", 40);

    controls_.lock = declare_parameter<bool>("lock_controls", true);
    controls_.exposure = declare_parameter<int>("exposure", 250);
    controls_.gain = declare_parameter<int>("gain", 0);
    controls_.brightness = declare_parameter<int>("brightness", 0);
    // 0=Disabled 1=50Hz 2=60Hz。国内给 1，否则灯管下会有滚动暗带。
    controls_.power_line_freq = declare_parameter<int>("power_line_freq", 1);

    rclcpp::QoS qos(rclcpp::KeepLast(1));
    qos.best_effort();
    pub_ = create_publisher<sensor_msgs::msg::CompressedImage>(topic_, qos);

    jpeg_params_ = {cv::IMWRITE_JPEG_QUALITY, quality_};
  }

  bool open_camera()
  {
    std::string err;
    if (!cam_.open_device(device_, &err)) {
      RCLCPP_ERROR(get_logger(), "%s", err.c_str());
      return false;
    }

    if (!cam_.set_format(fourcc_, width_, height_, fps_, &err)) {
      RCLCPP_ERROR(get_logger(), "%s", err.c_str());
      return false;
    }

    const CameraFormat & f = cam_.format();
    if (f.fourcc != fourcc_) {
      RCLCPP_WARN(
        get_logger(), "请求 %s，驱动只给 %s —— 已按驱动实际格式继续",
        fourcc_.c_str(), f.fourcc.c_str());
    }
    if (f.width != width_ || f.height != height_) {
      RCLCPP_WARN(
        get_logger(), "请求 %dx%d，驱动实际 %dx%d", width_, height_, f.width, f.height);
    }

    if (controls_.lock) {
      const int n = apply_controls(cam_.fd(), controls_);
      if (n > 0) {
        RCLCPP_INFO(
          get_logger(), "已锁死 %d 项控件（曝光 %d x100us、增益 %d、亮度 %d、去频闪 %d）",
          n, controls_.exposure, controls_.gain, controls_.brightness,
          controls_.power_line_freq);
      } else {
        RCLCPP_WARN(
          get_logger(),
          "控件一项都没写进去，暗光下自动曝光可能把帧率压到 10fps（用 cam_probe 看支持哪些控件）");
      }
    } else {
      RCLCPP_INFO(get_logger(), "lock_controls=false，保留驱动默认的自动曝光");
    }

    if (!cam_.start(buffers_, &err)) {
      RCLCPP_ERROR(get_logger(), "%s", err.c_str());
      return false;
    }

    RCLCPP_INFO(
      get_logger(), "%s %s %dx%d @%.1ffps stride=%d -> %s (q%d, buffers %d)",
      device_.c_str(), f.fourcc.c_str(), f.width, f.height, f.fps,
      f.bytesperline, topic_.c_str(), quality_, buffers_);
    return true;
  }

  void run()
  {
    using clock = std::chrono::steady_clock;

    std::vector<uchar> jpeg;
    jpeg.reserve(96 * 1024);

    int64_t frames = 0;
    int64_t timeouts = 0;
    int64_t errors = 0;
    int64_t corrupt = 0;
    int64_t bytes_total = 0;
    double enc_ms_total = 0.0;
    auto window_start = clock::now();

    while (rclcpp::ok()) {
      Frame frame;
      std::string err;
      if (!cam_.acquire(&frame, timeout_ms_, &err)) {
        if (!err.empty()) {
          ++errors;
          if (errors % 50 == 1) {
            RCLCPP_WARN(get_logger(), "取帧失败（累计 %ld 次）：%s",
              static_cast<long>(errors), err.c_str());
          }
          if (errors > 100) {
            // 连续大量失败一般是设备掉了，退出让 systemd 拉起来重连。
            RCLCPP_ERROR(get_logger(), "错误过多，退出");
            break;
          }
        } else {
          // 超时：这一帧没来，直接等下一帧，不要 sleep，也不要补帧。
          ++timeouts;
        }
        continue;
      }

      // 坏帧（等时传输不完整）：缓冲必须还回去，否则队列耗尽就再也取不到帧；
      // 但数据不能发——浏览器能解半截 JPEG，只会显示成撕裂的彩条。
      // 内核不置错误标志时（usbip 就常这样），再补一道 SOI/EOI 结构校验。
      bool bad = frame.corrupted;
      if (!bad &&
        (frame.pixfmt == V4L2_PIX_FMT_MJPEG || frame.pixfmt == V4L2_PIX_FMT_JPEG))
      {
        bad = !jpeg_intact(frame);
      }

      if (bad) {
        cam_.release(frame.index);
        ++corrupt;
        RCLCPP_WARN_THROTTLE(
          get_logger(), *get_clock(), 3000,
          "坏帧（链路丢数据，累计 %ld）——降分辨率/帧率，或换到真实 USB 口",
          static_cast<long>(corrupt));
        continue;
      }

      const auto t_enc0 = clock::now();
      bool ok = encode(frame, &jpeg, &err);
      const double enc_ms =
        std::chrono::duration<double, std::milli>(clock::now() - t_enc0).count();

      // 无论编码成功与否都必须还缓冲，否则队列耗尽就再也取不到帧。
      cam_.release(frame.index);

      if (!ok) {
        RCLCPP_WARN_THROTTLE(
          get_logger(), *get_clock(), 2000, "编码失败：%s", err.c_str());
        continue;
      }

      sensor_msgs::msg::CompressedImage msg;
      msg.header.stamp = now();
      msg.header.frame_id = frame_id_;
      msg.format = "jpeg";
      // 用 assign 而不是 move：保住 jpeg 的 capacity，每帧少一次重新分配。
      msg.data.assign(jpeg.begin(), jpeg.end());

      ++frames;
      bytes_total += static_cast<int64_t>(msg.data.size());
      enc_ms_total += enc_ms;

      pub_->publish(std::move(msg));

      if (print_every_ > 0 && frames % print_every_ == 0) {
        const double dt = std::chrono::duration<double>(
          clock::now() - window_start).count();
        RCLCPP_INFO(
          get_logger(), "%.1f fps | 编码 %.2f ms | %.0f KB/s | 超时 %ld | 坏帧 %ld",
          print_every_ / dt,
          enc_ms_total / print_every_,
          bytes_total / 1024.0 / dt,
          static_cast<long>(timeouts),
          static_cast<long>(corrupt));
        window_start = clock::now();
        bytes_total = 0;
        enc_ms_total = 0.0;
      }
      jpeg.clear();
    }

    cam_.stop();
    RCLCPP_INFO(
      get_logger(), "已停止，共发出 %ld 帧，丢弃坏帧 %ld 帧",
      static_cast<long>(frames), static_cast<long>(corrupt));
  }

private:
  /// 把驱动交上来的原始帧变成 JPEG 字节流。
  bool encode(const Frame & frame, std::vector<uchar> * out, std::string * err)
  {
    // MJPG 模组吐出来的本来就是 JPEG，原样转发，一个字节都不用重编码。
    if (frame.pixfmt == V4L2_PIX_FMT_MJPEG || frame.pixfmt == V4L2_PIX_FMT_JPEG) {
      out->assign(frame.data, frame.data + frame.size);
      return true;
    }

    cv::Mat bgr;
    if (frame.pixfmt == V4L2_PIX_FMT_YUYV) {
      // YUYV 是打包格式，一个像素占 2 字节，用 CV_8UC2 描述，step 取驱动的 stride。
      cv::Mat yuyv(frame.height, frame.width, CV_8UC2,
        const_cast<uint8_t *>(frame.data), static_cast<size_t>(frame.bytesperline));
      cv::cvtColor(yuyv, bgr, cv::COLOR_YUV2BGR_YUYV);
    } else if (frame.pixfmt == V4L2_PIX_FMT_UYVY) {
      cv::Mat uyvy(frame.height, frame.width, CV_8UC2,
        const_cast<uint8_t *>(frame.data), static_cast<size_t>(frame.bytesperline));
      cv::cvtColor(uyvy, bgr, cv::COLOR_YUV2BGR_UYVY);
    } else if (frame.pixfmt == V4L2_PIX_FMT_NV12) {
      cv::Mat nv12(frame.height * 3 / 2, frame.width, CV_8UC1,
        const_cast<uint8_t *>(frame.data), static_cast<size_t>(frame.bytesperline));
      cv::cvtColor(nv12, bgr, cv::COLOR_YUV2BGR_NV12);
    } else {
      if (err) {
        *err = "不支持的像素格式 " + fourcc_to_string(frame.pixfmt) +
          "，请在 cam.yaml 里把 fourcc 改成 YUYV 或 MJPG";
      }
      return false;
    }

    if (bgr.empty()) {
      if (err) {
        *err = "转换后图像为空（stride 或分辨率不匹配）";
      }
      return false;
    }

    return cv::imencode(".jpg", bgr, *out, jpeg_params_);
  }

  std::string device_;
  std::string topic_;
  int width_ = 640;
  int height_ = 480;
  double fps_ = 20.0;
  std::string fourcc_ = "YUYV";
  int quality_ = 80;
  std::string frame_id_ = "camera_optical_frame";
  int buffers_ = 4;
  int timeout_ms_ = 1000;
  int print_every_ = 40;

  CameraControls controls_;
  V4l2Camera cam_;
  std::vector<int> jpeg_params_;
  rclcpp::Publisher<sensor_msgs::msg::CompressedImage>::SharedPtr pub_;
};

}  // namespace usb_cam_link

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  auto node = std::make_shared<usb_cam_link::CamNode>();
  if (!node->open_camera()) {
    rclcpp::shutdown();
    return 1;
  }
  node->run();
  rclcpp::shutdown();
  return 0;
}
