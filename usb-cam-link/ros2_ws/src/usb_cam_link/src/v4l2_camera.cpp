#include "usb_cam_link/v4l2_camera.hpp"

#include <cerrno>
#include <cstring>

#include <fcntl.h>
#include <linux/videodev2.h>
#include <poll.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

namespace usb_cam_link
{
namespace
{

/// ioctl 会被信号打断，EINTR 必须重试，否则偶发失败很难查。
int xioctl(int fd, unsigned long request, void * arg)
{
  int r = 0;
  do {
    r = ::ioctl(fd, request, arg);
  } while (r == -1 && errno == EINTR);
  return r;
}

std::string errno_text(const char * what)
{
  return std::string(what) + " 失败: " + std::strerror(errno);
}

}  // namespace

std::string fourcc_to_string(uint32_t pixfmt)
{
  std::string s(4, ' ');
  for (int i = 0; i < 4; ++i) {
    const char c = static_cast<char>((pixfmt >> (8 * i)) & 0xff);
    s[i] = (c >= 32 && c < 127) ? c : '?';
  }
  return s;
}

uint32_t string_to_fourcc(const std::string & fourcc)
{
  if (fourcc.size() != 4) {
    return 0;
  }
  return v4l2_fourcc(fourcc[0], fourcc[1], fourcc[2], fourcc[3]);
}

V4l2Camera::~V4l2Camera()
{
  stop();
}

bool V4l2Camera::open_device(const std::string & device, std::string * err)
{
  // O_NONBLOCK：没有帧时 read 立刻返回 EAGAIN，配合 poll 使用不会空转。
  fd_ = ::open(device.c_str(), O_RDWR | O_NONBLOCK, 0);
  if (fd_ < 0) {
    if (err) {
      *err = "打不开 " + device + ": " + std::strerror(errno);
      if (errno == EBUSY) {
        *err += "（设备被别的进程占用，先停掉自启服务或另一个采集进程）";
      } else if (errno == ENOENT) {
        *err += "（设备节点不存在，先确认 USB 已直通到这台机器：ls /dev/video*）";
      } else if (errno == EACCES) {
        *err += "（当前用户不在 video 组，执行 sudo usermod -aG video $USER 后重新登录）";
      }
    }
    return false;
  }

  v4l2_capability cap{};
  if (xioctl(fd_, VIDIOC_QUERYCAP, &cap) == -1) {
    if (err) {
      *err = errno_text("VIDIOC_QUERYCAP");
    }
    stop();
    return false;
  }

  const uint32_t caps = (cap.capabilities & V4L2_CAP_DEVICE_CAPS) ?
    cap.device_caps : cap.capabilities;
  if (!(caps & V4L2_CAP_VIDEO_CAPTURE)) {
    if (err) {
      *err = device + " 不是视频采集设备（可能选到了 UVC 的 metadata 节点，换另一个 /dev/videoN）";
    }
    stop();
    return false;
  }
  if (!(caps & V4L2_CAP_STREAMING)) {
    if (err) {
      *err = device + " 不支持 streaming I/O，本项目只实现了 mmap 取流";
    }
    stop();
    return false;
  }

  // 多输入设备（比如带 S-Video 的采集卡）要显式选 0 号输入。
  //
  // 纯 UVC 摄像头没有 selector unit，但 ENUMINPUT 只要有 input terminal 就返回 0
  // （不是 ENOTTY），所以这段会被执行。此时 S_INPUT 落到 V4L2 core 的
  // v4l_enable_media_source()：media graph 正被占用（另一种进程在取流、上次进程
  // 被强杀留下未释放的 pipeline）时它返回 EBUSY。单输入设备本来就没有"选输入"
  // 这回事，index 0 是唯一值，这一步失败不影响后面取流，因此不作为致命错误。
  // 真被占用会在 REQBUFS / STREAMON 处再次失败，那里的报错更准确。
  v4l2_input input{};
  input.index = 0;
  if (xioctl(fd_, VIDIOC_ENUMINPUT, &input) == 0) {
    if (xioctl(fd_, VIDIOC_S_INPUT, &input) == -1) {
      // ENOTTY/EINVAL：驱动不实现或不支持该输入；EBUSY：media graph 被占用。
      if (errno != ENOTTY && errno != EINVAL && errno != EBUSY) {
        if (err) {
          *err = errno_text("VIDIOC_S_INPUT");
        }
        stop();
        return false;
      }
    }
  }

  return true;
}

bool V4l2Camera::set_format(
  const std::string & fourcc, int width, int height, double fps, std::string * err)
{
  if (!is_open()) {
    if (err) {
      *err = "设备尚未打开";
    }
    return false;
  }
  const uint32_t want_fourcc = string_to_fourcc(fourcc);
  if (want_fourcc == 0) {
    if (err) {
      *err = "fourcc 必须是 4 个字符，收到 \"" + fourcc + "\"";
    }
    return false;
  }

  v4l2_format fmt{};
  fmt.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
  fmt.fmt.pix.width = static_cast<uint32_t>(width);
  fmt.fmt.pix.height = static_cast<uint32_t>(height);
  fmt.fmt.pix.pixelformat = want_fourcc;
  fmt.fmt.pix.field = V4L2_FIELD_ANY;

  // 驱动会在 S_FMT 里回填它真正接受的格式，不看返回值只看回填。
  if (xioctl(fd_, VIDIOC_S_FMT, &fmt) == -1) {
    if (err) {
      *err = errno_text("VIDIOC_S_FMT") + "（" + fourcc + " " +
        std::to_string(width) + "x" + std::to_string(height) + " 这个组合驱动不接受）";
    }
    return false;
  }

  format_.pixfmt = fmt.fmt.pix.pixelformat;
  format_.fourcc = fourcc_to_string(fmt.fmt.pix.pixelformat);
  format_.width = static_cast<int>(fmt.fmt.pix.width);
  format_.height = static_cast<int>(fmt.fmt.pix.height);
  format_.bytesperline = static_cast<int>(fmt.fmt.pix.bytesperline);
  format_.sizeimage = static_cast<int>(fmt.fmt.pix.sizeimage);
  format_.fps = fps;

  // 帧率走 S_PARM，很多 UVC 模组会忽略（返回 0/1），失败不致命。
  if (fps > 0.0) {
    v4l2_streamparm parm{};
    parm.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    if (xioctl(fd_, VIDIOC_G_PARM, &parm) == 0 &&
      (parm.parm.capture.capability & V4L2_CAP_TIMEPERFRAME))
    {
      parm.parm.capture.timeperframe.numerator = 1;
      parm.parm.capture.timeperframe.denominator = static_cast<uint32_t>(fps + 0.5);
      xioctl(fd_, VIDIOC_S_PARM, &parm);
    }
    v4l2_streamparm readback{};
    readback.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    if (xioctl(fd_, VIDIOC_G_PARM, &readback) == 0) {
      const auto & tf = readback.parm.capture.timeperframe;
      if (tf.numerator > 0 && tf.denominator > 0) {
        format_.fps = static_cast<double>(tf.denominator) / tf.numerator;
      }
    }
  }

  return true;
}

bool V4l2Camera::start(int buffers, std::string * err)
{
  if (!is_open()) {
    if (err) {
      *err = "设备尚未打开";
    }
    return false;
  }
  if (streaming_) {
    return true;
  }
  if (buffers < 2) {
    // 单缓冲下驱动必须等缓冲区回收才能重新入队，实测帧率直接砍半。
    buffers = 2;
  }

  v4l2_requestbuffers req{};
  req.count = static_cast<uint32_t>(buffers);
  req.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
  req.memory = V4L2_MEMORY_MMAP;
  if (xioctl(fd_, VIDIOC_REQBUFS, &req) == -1) {
    if (err) {
      *err = errno_text("VIDIOC_REQBUFS（可能是连续内存不足，试着降低分辨率）");
    }
    return false;
  }
  if (req.count < 2) {
    if (err) {
      *err = "驱动只分配了 " + std::to_string(req.count) + " 个缓冲区，少于 2 个无法稳定出流";
    }
    return false;
  }

  buffers_.assign(req.count, nullptr);
  buffer_sizes_.assign(req.count, 0);

  for (uint32_t i = 0; i < req.count; ++i) {
    v4l2_buffer buf{};
    buf.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    buf.memory = V4L2_MEMORY_MMAP;
    buf.index = i;
    if (xioctl(fd_, VIDIOC_QUERYBUF, &buf) == -1) {
      if (err) {
        *err = errno_text("VIDIOC_QUERYBUF");
      }
      stop();
      return false;
    }

    void * p = mmap(
      nullptr, buf.length, PROT_READ | PROT_WRITE, MAP_SHARED, fd_,
      static_cast<off_t>(buf.m.offset));
    if (p == MAP_FAILED) {
      if (err) {
        *err = errno_text("mmap");
      }
      stop();
      return false;
    }
    buffers_[i] = p;
    buffer_sizes_[i] = buf.length;

    // 申请到的缓冲区必须立刻全部入队，驱动才有地方写数据。
    if (xioctl(fd_, VIDIOC_QBUF, &buf) == -1) {
      if (err) {
        *err = errno_text("VIDIOC_QBUF");
      }
      stop();
      return false;
    }
  }

  v4l2_buf_type type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
  if (xioctl(fd_, VIDIOC_STREAMON, &type) == -1) {
    if (err) {
      *err = errno_text("VIDIOC_STREAMON（常见原因：格式没协商成功或带宽不足）");
    }
    stop();
    return false;
  }

  streaming_ = true;
  return true;
}

bool V4l2Camera::acquire(Frame * frame, int timeout_ms, std::string * err)
{
  if (!streaming_ || frame == nullptr) {
    if (err) {
      *err = "还没开流";
    }
    return false;
  }

  pollfd pfd{};
  pfd.fd = fd_;
  pfd.events = POLLIN;

  const int pr = ::poll(&pfd, 1, timeout_ms);
  if (pr == -1) {
    if (errno == EINTR) {
      return false;  // 被信号打断，交给上层决定是否继续
    }
    if (err) {
      *err = errno_text("poll");
    }
    return false;
  }
  if (pr == 0) {
    return false;  // 超时：摄像头这帧没来，不算错误
  }
  if (pfd.revents & (POLLERR | POLLHUP | POLLNVAL)) {
    if (err) {
      *err = "摄像头节点异常（可能被拔掉或 USB 掉线）";
    }
    return false;
  }

  v4l2_buffer buf{};
  buf.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
  buf.memory = V4L2_MEMORY_MMAP;
  if (xioctl(fd_, VIDIOC_DQBUF, &buf) == -1) {
    if (errno == EAGAIN) {
      return false;
    }
    if (err) {
      *err = errno_text("VIDIOC_DQBUF");
    }
    return false;
  }

  frame->data = static_cast<const uint8_t *>(buffers_[buf.index]);
  frame->size = buf.bytesused > 0 ? buf.bytesused : buffer_sizes_[buf.index];
  frame->index = buf.index;
  frame->pixfmt = format_.pixfmt;
  frame->width = format_.width;
  frame->height = format_.height;
  frame->bytesperline = format_.bytesperline;
  frame->timestamp = static_cast<double>(buf.timestamp.tv_sec) +
    static_cast<double>(buf.timestamp.tv_usec) * 1e-6;

  // 等时传输丢包时内核置这个标志，数据是坏的。
  // 压缩格式下还多一种情况：bytesused 为 0，也当作坏帧。
  // 这两种都必须由调用方丢弃，否则浏览器会解出撕裂/色块的图。
  frame->corrupted = (buf.flags & V4L2_BUF_FLAG_ERROR) != 0 ||
    (buf.bytesused == 0);

  // 时间戳全 0 说明驱动没填，标记出来让上层改用本地时钟。
  if (frame->timestamp <= 0.0) {
    frame->timestamp = -1.0;
  }
  return true;
}

void V4l2Camera::release(uint32_t index)
{
  if (!is_open() || !streaming_ || index >= buffers_.size()) {
    return;
  }
  v4l2_buffer buf{};
  buf.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
  buf.memory = V4L2_MEMORY_MMAP;
  buf.index = index;
  xioctl(fd_, VIDIOC_QBUF, &buf);
}

void V4l2Camera::stop()
{
  if (streaming_ && fd_ >= 0) {
    v4l2_buf_type type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    xioctl(fd_, VIDIOC_STREAMOFF, &type);
    streaming_ = false;
  }

  for (size_t i = 0; i < buffers_.size(); ++i) {
    if (buffers_[i] != nullptr) {
      munmap(buffers_[i], buffer_sizes_[i]);
    }
  }
  buffers_.clear();
  buffer_sizes_.clear();

  if (fd_ >= 0) {
    ::close(fd_);
    fd_ = -1;
  }
}

}  // namespace usb_cam_link
