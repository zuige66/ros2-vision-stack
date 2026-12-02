// V4L2 用户态采集封装
//
// 这一层就是老师说的"让 Linux 读到 USB 摄像头数据"的地方：
// UVC 摄像头插上后内核的 uvcvideo 驱动会把设备注册成 /dev/videoN，
// 我们不需要写内核模块，需要做的是按 V4L2 的规定跟驱动对话——
//   打开设备 -> 协商格式(S_FMT) -> 申请缓冲区(REQBUFS) -> 内存映射(mmap)
//   -> 入队(QBUF) -> 开流(STREAMON) -> 出队拿帧(DQBUF) -> 用完还回去(QBUF)
// 少一步都拿不到数据，顺序错了驱动会直接返回 EINVAL。

#ifndef USB_CAM_LINK__V4L2_CAMERA_HPP_
#define USB_CAM_LINK__V4L2_CAMERA_HPP_

#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

namespace usb_cam_link
{

/// 驱动实际接受的格式（不是我们请求的格式，以回读为准）。
struct CameraFormat
{
  uint32_t pixfmt = 0;    ///< V4L2_PIX_FMT_* 四字符编码展开成的 32 位数
  std::string fourcc;     ///< 人类可读的四字符，如 "YUYV"
  int width = 0;
  int height = 0;
  int bytesperline = 0;   ///< 每行字节数，可能大于 width*2（驱动会补齐）
  int sizeimage = 0;      ///< 驱动建议的单帧缓冲大小
  double fps = 0.0;
};

/// 一帧数据。data 指向 mmap 到的内核缓冲区，release() 之后即失效。
struct Frame
{
  const uint8_t * data = nullptr;
  size_t size = 0;
  uint32_t index = 0;
  uint32_t pixfmt = 0;
  int width = 0;
  int height = 0;
  int bytesperline = 0;
  double timestamp = 0.0;   ///< 驱动打的采集时间戳（秒，通常 CLOCK_MONOTONIC）
  /// 内核置了 V4L2_BUF_FLAG_ERROR：这一帧的等时传输不完整，数据是坏的。
  /// MJPG 下表现为"半截 JPEG"，浏览器照样能解，只是画面上半部撕裂、
  /// 下半部糊成色块。必须丢掉，不能发。调用方仍然要 release(index)。
  bool corrupted = false;
};

class V4l2Camera
{
public:
  V4l2Camera() = default;
  ~V4l2Camera();

  V4l2Camera(const V4l2Camera &) = delete;
  V4l2Camera & operator=(const V4l2Camera &) = delete;

  /// 打开设备节点。失败时把原因写进 err（含 strerror）。
  bool open_device(const std::string & device, std::string * err);

  /// 协商格式与帧率。fourcc 必须是 4 个字符；实际生效值从 format() 读。
  bool set_format(
    const std::string & fourcc, int width, int height, double fps, std::string * err);

  /// 申请 buffers 个 MMAP 缓冲区、映射、入队并开流。buffers 必须 > 1。
  bool start(int buffers, std::string * err);

  /// 取一帧，最多等 timeout_ms。超时返回 false 但不算错误（err 留空）。
  bool acquire(Frame * frame, int timeout_ms, std::string * err);

  /// 把缓冲区还给驱动。不还的话队列耗尽，之后再也取不到帧。
  void release(uint32_t index);

  /// 停流、解映射。析构时也会调用，可重复调用。
  void stop();

  bool is_open() const { return fd_ >= 0; }
  bool is_streaming() const { return streaming_; }
  int fd() const { return fd_; }
  const CameraFormat & format() const { return format_; }

private:
  int fd_ = -1;
  bool streaming_ = false;
  CameraFormat format_;
  std::vector<void *> buffers_;
  std::vector<size_t> buffer_sizes_;
};

/// 把 V4L2_PIX_FMT_* 转成 "YUYV" 这样的字符串，未知格式返回四字符原样。
std::string fourcc_to_string(uint32_t pixfmt);

/// 把 "YUYV" 转成 V4L2_PIX_FMT_*，长度不是 4 返回 0。
uint32_t string_to_fourcc(const std::string & fourcc);

}  // namespace usb_cam_link

#endif  // USB_CAM_LINK__V4L2_CAMERA_HPP_
