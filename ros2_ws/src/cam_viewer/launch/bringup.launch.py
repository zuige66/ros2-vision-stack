"""一条命令起整条链路：采集节点 + 网页节点（可选 YOLO）。

以前要开两个终端，漏一个就永远"等待第一帧"，这是新上手的第一道坎。

    ros2 launch cam_viewer bringup.launch.py                 # 纯预览
    ros2 launch cam_viewer bringup.launch.py yolo:=true      # 带检测
    ros2 launch cam_viewer bringup.launch.py width:=640 height:=480 fps:=15
    ros2 launch cam_viewer bringup.launch.py device:=/dev/video2 port:=8080

yolo:=true 等价于 model:=$HOME/yolov8n.pt；显式给 model:= 就以给出的为准。
"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def _nodes(context):
    cfg = context.launch_configurations

    # yolo:=true 只是"用默认权重"的语法糖，真正的开关还是 model 路径。
    # 节点本身对空 model / 文件不存在都能退化成纯预览，所以这里不用再校验。
    model = cfg.get('model') or ''
    if not model and str(cfg.get('yolo', '')).lower() in ('1', 'true', 'yes'):
        model = os.path.expanduser('~/yolov8n.pt')

    cam_params = os.path.join(
        get_package_share_directory('usb_cam_link'), 'config', 'cam.yaml')
    viewer_params = os.path.join(
        get_package_share_directory('cam_viewer'), 'config', 'viewer.yaml')

    return [
        Node(
            package='usb_cam_link',
            executable='usb_cam_node',
            name='usb_cam',
            parameters=[cam_params, {
                'device': cfg['device'],
                # 这里拿到的已经是字符串，得自己转类型：ROS 2 参数是按类型
                # 声明再按类型覆盖的，传字符串 "1280" 会直接报 not an instance of int。
                'width': int(cfg['width']),
                'height': int(cfg['height']),
                'fps': float(cfg['fps']),
            }],
            output='screen',
            emulate_tty=True,
        ),
        Node(
            package='cam_viewer',
            executable='viewer_node',
            name='cam_viewer',
            parameters=[viewer_params, {
                'model': model,
                'port': int(cfg['port']),
            }],
            output='screen',
            emulate_tty=True,
        ),
    ]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('device', default_value='/dev/video0',
                              description='摄像头设备节点'),
        DeclareLaunchArgument('width', default_value='1280',
                              description='采集宽高，跨网时降到 640x480'),
        DeclareLaunchArgument('height', default_value='720'),
        DeclareLaunchArgument('fps', default_value='30.0',
                              description='跨网/省流量时降到 15'),
        DeclareLaunchArgument('port', default_value='8000',
                              description='网页端口，被占用时换一个'),
        DeclareLaunchArgument('model', default_value='',
                              description='YOLO 权重路径，留空且 yolo:=false 就是纯预览'),
        DeclareLaunchArgument('yolo', default_value='false',
                              description='true = 用 ~/yolov8n.pt 开检测'),
        OpaqueFunction(function=_nodes),
    ])
