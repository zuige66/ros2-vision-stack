"""启动网页预览节点。

用法：
    ros2 launch cam_viewer viewer.launch.py
    ros2 launch cam_viewer viewer.launch.py model:=$HOME/yolov8n.pt
    ros2 launch cam_viewer viewer.launch.py port:=8080
"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    default_params = os.path.join(
        get_package_share_directory('cam_viewer'), 'config', 'viewer.yaml')

    params_file = LaunchConfiguration('params_file')
    model = LaunchConfiguration('model')
    port = LaunchConfiguration('port')

    return LaunchDescription([
        DeclareLaunchArgument(
            'params_file', default_value=default_params,
            description='参数文件路径'),
        DeclareLaunchArgument(
            'model', default_value='',
            description='YOLO 权重路径，留空为纯预览'),
        DeclareLaunchArgument(
            'port', default_value='8000', description='网页端口'),
        Node(
            package='cam_viewer',
            executable='viewer_node',
            name='cam_viewer',
            parameters=[params_file, {
                'model': model,
                # 显式声明成 int：LaunchConfiguration 求值出来是字符串，
                # 直接塞给整型参数会报 invalid type
                'port': ParameterValue(port, value_type=int),
            }],
            output='screen',
            emulate_tty=True,
        ),
    ])
