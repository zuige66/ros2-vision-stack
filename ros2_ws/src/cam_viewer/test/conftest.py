"""让 pytest 直接跑源码目录，不必先 colcon build + source install。"""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
