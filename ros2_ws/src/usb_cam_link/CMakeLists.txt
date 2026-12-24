cmake_minimum_required(VERSION 3.8)
project(usb_cam_link)

if(CMAKE_COMPILER_IS_GNUCXX OR CMAKE_CXX_COMPILER_ID MATCHES "Clang")
  add_compile_options(-Wall -Wextra -Wpedantic)
endif()

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(ament_cmake REQUIRED)
find_package(rclcpp REQUIRED)
find_package(sensor_msgs REQUIRED)
find_package(OpenCV REQUIRED COMPONENTS core imgproc imgcodecs)

# V4L2 采集与控件逻辑独立成库：节点和探测工具共用同一份代码，
# 保证 cam_probe 看到的格式能力跟节点实际用的是同一套逻辑。
add_library(v4l2_camera SHARED
  src/v4l2_camera.cpp
  src/v4l2_controls.cpp
)
target_include_directories(v4l2_camera PUBLIC
  $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
  $<INSTALL_INTERFACE:include>
)
target_compile_features(v4l2_camera PUBLIC cxx_std_17)

add_executable(usb_cam_node src/cam_node.cpp)
# OpenCV 的头在 /usr/include/opencv4，不在编译器默认搜索路径里，
# 只链 ${OpenCV_LIBS} 不带头路径会直接 "opencv2/core.hpp: No such file"。
target_include_directories(usb_cam_node PRIVATE ${OpenCV_INCLUDE_DIRS})
target_link_libraries(usb_cam_node
  v4l2_camera
  rclcpp::rclcpp
  ${sensor_msgs_TARGETS}
  ${OpenCV_LIBS}
)

# 纯 C++ 工具，不链接 rclcpp：没装 ROS 也能单独编译出来用（见文件头注释）。
add_executable(cam_probe src/probe_main.cpp)
target_link_libraries(cam_probe v4l2_camera)

install(TARGETS usb_cam_node cam_probe
  DESTINATION lib/${PROJECT_NAME}
)

install(TARGETS v4l2_camera
  EXPORT export_${PROJECT_NAME}
  ARCHIVE DESTINATION lib
  LIBRARY DESTINATION lib
  RUNTIME DESTINATION bin
)
install(DIRECTORY include/ DESTINATION include)

install(DIRECTORY config launch
  DESTINATION share/${PROJECT_NAME}
)

ament_export_include_directories(include)
ament_export_libraries(v4l2_camera)
ament_export_targets(export_${PROJECT_NAME} HAS_LIBRARY_TARGET)
ament_package()
