import os
from glob import glob

from setuptools import setup

package_name = 'cam_viewer'

setup(
    name=package_name,
    version='0.1.0',
    packages=[package_name],
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        (os.path.join('share', package_name, 'launch'),
            glob('launch/*.launch.py')),
        (os.path.join('share', package_name, 'config'),
            glob('config/*.yaml')),
        (os.path.join('share', package_name, 'web'),
            glob('cam_viewer/web/*.html')),
        # Material Web 组件是 web/vendor/ 下的独立文件，glob('web/*') 只到一层，
        # 不单独声明的话 install 里没有 vendor 目录，浏览器拿 404、组件不升级。
        (os.path.join('share', package_name, 'web', 'vendor'),
            ['cam_viewer/web/vendor/material-web.js']),
        (os.path.join('share', package_name, 'web', 'vendor', 'fonts'),
            glob('cam_viewer/web/vendor/fonts/*.woff2')),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='lirui',
    maintainer_email='lirui@example.com',
    description='CompressedImage -> HTTP/WebSocket -> 浏览器 canvas',
    license='MIT',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'viewer_node = cam_viewer.viewer_node:main',
        ],
    },
)
