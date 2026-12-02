"""启动 usb_cam 采集节点。

用法：
    ros2 launch usb_cam_link cam.launch.py
    ros2 launch usb_cam_link cam.launch.py device:=/dev/video2
    ros2 launch usb_cam_link cam.launch.py params_file:=/path/to/my.yaml
"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    default_params = os.path.join(
        get_package_share_directory('usb_cam_link'), 'config', 'cam.yaml')

    params_file = LaunchConfiguration('params_file')
    device = LaunchConfiguration('device')

    return LaunchDescription([
        DeclareLaunchArgument(
            'params_file', default_value=default_params,
            description='参数文件路径'),
        DeclareLaunchArgument(
            'device', default_value='/dev/video0',
            description='摄像头设备节点，会覆盖 yaml 里的 device'),
        Node(
            package='usb_cam_link',
            executable='usb_cam_node',
            name='usb_cam',
            parameters=[params_file, {'device': device}],
            output='screen',
            emulate_tty=True,
        ),
    ])
