"""离线测试入口：不连接桌面键盘，Qt 控件使用离屏平台。"""

import os
import tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["PYNPUT_BACKEND"] = "dummy"

# GUI 样式缓存和 QSettings 在模块导入时就可能访问目录，先隔离用户数据。
_test_data = tempfile.TemporaryDirectory(prefix="voice-input-tests-")
os.environ["XDG_CONFIG_HOME"] = _test_data.name + "/config"
os.environ["XDG_DATA_HOME"] = _test_data.name + "/data"
os.environ["XDG_CACHE_HOME"] = _test_data.name + "/cache"
