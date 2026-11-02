"""长按去重和快捷键捕获的线程边界。"""

import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core.hotkey import HotkeyListener


def test_key_repeat_triggers_only_one_recording():
    press, release = Mock(), Mock()
    listener = HotkeyListener(press, release)
    listener.set_hotkey("a")
    key = SimpleNamespace(char="a")
    listener._on_press_raw(key)
    listener._on_press_raw(key)
    listener._on_release_raw(key)
    listener._on_release_raw(key)
    press.assert_called_once()
    release.assert_called_once()
    listener._on_press_raw(key)
    assert press.call_count == 2


def test_capture_finishes_on_gui_thread():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from gui.hotkey_capture import HotkeyCaptureButton

    app = QApplication.instance() or QApplication([])
    button = HotkeyCaptureButton()
    button._capturing = True
    button._listener = Mock()
    worker = threading.Thread(target=lambda: button._on_press(SimpleNamespace(char="a")))
    worker.start()
    worker.join()
    assert button.spec() == "f4"
    app.processEvents()
    assert button.spec() == "a"
    assert not button._capturing


def test_failed_listener_start_can_be_retried(monkeypatch):
    backend = Mock()
    backend.start.side_effect = RuntimeError("not ready")
    monkeypatch.setattr("core.hotkey.keyboard.Listener", Mock(return_value=backend))
    listener = HotkeyListener(Mock(), Mock())
    with pytest.raises(RuntimeError):
        listener.start()
    assert listener._listener is None
    backend.start.side_effect = None
    listener.start()
    listener.start()
    assert backend.start.call_count == 2
    listener.stop()
    backend.stop.assert_called_once()
    assert listener._listener is None
