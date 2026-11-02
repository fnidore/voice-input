"""托盘状态回归：真实 Qt 信号，模拟模型、设备及文字注入。"""

import threading
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("sounddevice")
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from core.config import Config
from core.history import History
from gui import tray_app
from gui.floating_window import ActivationReason
from gui.tray_app import State, TrayApp


@pytest.fixture
def tray(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(tray_app, "History", lambda **kw: History(path=tmp_path / "history.json"))
    monkeypatch.setattr(tray_app, "HotkeyListener", Mock())
    monkeypatch.setattr(tray_app, "_notify", Mock())
    instance = TrayApp(app, Config(play_sound=False, show_hud=False))
    instance._model_ready = True
    instance.state = State.IDLE
    yield instance
    instance._cleanup()
    app.processEvents()


@pytest.mark.parametrize("reason", [QSystemTrayIcon.DoubleClick, ActivationReason.DoubleClick, 2])
def test_double_click_opens_settings(tray, reason, monkeypatch):
    show = Mock()
    monkeypatch.setattr(tray, "show_settings", show)
    tray._on_tray_activated(reason)
    show.assert_called_once()


def test_pause_stops_recording(tray):
    recorder = Mock()
    tray.recorder = recorder
    tray.state = State.RECORDING
    tray._toggle_pause(True)
    recorder.stop.assert_called_once()
    assert tray.recorder is None
    assert tray.state == State.PAUSED


def test_worker_completion_preserves_pause(tray):
    tray._processing = True
    tray._toggle_pause(True)
    thread = threading.Thread(target=lambda: tray.processingFinished.emit(None, ""))
    thread.start()
    thread.join()
    assert tray._processing
    tray.app.processEvents()
    assert not tray._processing
    assert tray.state == State.PAUSED


def test_resume_during_processing_remains_busy(tray):
    tray._processing = True
    tray._toggle_pause(True)
    tray._toggle_pause(False)
    assert tray.state == State.PROCESSING
    assert tray._cancel_injection.is_set()


def test_load_completion_preserves_pause(tray):
    tray._loading = True
    tray._toggle_pause(True)
    tray._on_model_loaded("")
    assert tray.state == State.PAUSED
    tray.hotkey.start.assert_not_called()


def test_reload_deferred_until_recording_finishes(tray, monkeypatch):
    tray.recorder = Mock()
    tray.state = State.RECORDING
    old_recognizer = tray.recognizer
    thread = Mock()
    monkeypatch.setattr(tray_app.threading, "Thread", thread)
    tray._apply_config(replace(tray.config, model_device="cpu"))
    assert tray._reload_pending
    assert tray.recognizer is old_recognizer
    thread.assert_not_called()
    tray.recorder = None
    tray._restore_state()
    assert tray._loading
    assert tray.recognizer.device == "cpu"
    thread.return_value.start.assert_called_once()


def test_cancellation_prevents_text_injection(tray, monkeypatch):
    tray.recognizer = Mock()
    tray.recognizer.recognize.return_value = SimpleNamespace(
        text="测试", duration=1.0, rtf=0.1
    )
    inject = Mock()
    monkeypatch.setattr(tray_app, "inject_via_paste", inject)
    tray._cancel_injection.set()
    tray._recognize_and_inject(np.zeros(16000), replace(tray.config))
    inject.assert_not_called()
    assert tray.history.recent() == []


def test_injection_failure_reports_error_without_success(tray, monkeypatch):
    tray.recognizer = Mock()
    tray.recognizer.recognize.return_value = SimpleNamespace(
        text="测试", duration=1.0, rtf=0.1
    )
    monkeypatch.setattr(tray_app, "inject_via_paste", Mock(side_effect=RuntimeError("paste failed")))
    recognized = Mock()
    tray.recognized.connect(recognized)
    tray._recognize_and_inject(np.zeros(16000), replace(tray.config))
    assert tray.state == State.ERROR
    recognized.assert_not_called()
    assert tray.history.recent() == []


def test_hotkey_signal_runs_on_gui_thread(tray, monkeypatch):
    recorder = Mock()
    monkeypatch.setattr(tray_app, "Recorder", Mock(return_value=recorder))
    thread = threading.Thread(target=tray.hotkeyPressed.emit)
    thread.start()
    thread.join()
    recorder.start.assert_not_called()
    tray.app.processEvents()
    recorder.start.assert_called_once()
    assert tray.state == State.RECORDING


def test_late_error_timer_does_not_interrupt_new_recording(tray):
    tray.recorder = Mock()
    tray._restore_state()
    assert tray.state == State.RECORDING


def test_quit_ignores_late_model_result(tray):
    tray._cleanup()
    tray._on_model_loaded("")
    tray.hotkey.start.assert_not_called()


def test_recording_uses_snapshot_and_success_is_recorded(tray, monkeypatch):
    recorder = Mock()
    recorder.stop.return_value = np.zeros(16000)
    monkeypatch.setattr(tray_app, "Recorder", Mock(return_value=recorder))
    threads = Mock()
    monkeypatch.setattr(tray_app.threading, "Thread", threads)
    tray.recognizer = Mock()
    tray.recognizer.recognize.return_value = SimpleNamespace(text="完成", duration=1.0, rtf=0.1)
    inject = Mock()
    monkeypatch.setattr(tray_app, "inject_via_paste", inject)

    tray._on_hotkey_press()
    tray._apply_config(replace(tray.config, language="en", hotkey="f9", sample_rate=48000))
    tray.hotkey.set_hotkey.assert_not_called()
    tray._on_hotkey_release()
    assert tray.state == State.PROCESSING
    audio, cfg = threads.call_args.kwargs["args"]
    assert cfg.language == "zh"
    assert cfg.sample_rate == 16000
    tray._recognize_and_inject(audio, cfg)
    inject.assert_called_once()
    assert tray.history.recent()[0].language == "zh"
    assert tray.state == State.IDLE
    tray.hotkey.set_hotkey.assert_called_with("f9")


@pytest.mark.parametrize("audio", [None, np.zeros(100)])
def test_empty_or_short_recording_returns_idle(tray, monkeypatch, audio):
    recorder = Mock()
    recorder.stop.return_value = audio
    monkeypatch.setattr(tray_app, "Recorder", Mock(return_value=recorder))
    tray._on_hotkey_press()
    tray._on_hotkey_release()
    assert tray.state == State.IDLE
    assert tray.recorder is None


def test_mic_open_failure_can_recover(tray, monkeypatch):
    recorder = Mock()
    recorder.start.return_value = False
    monkeypatch.setattr(tray_app, "Recorder", Mock(return_value=recorder))
    tray._on_hotkey_press()
    assert tray.state == State.ERROR
    tray._restore_state()
    assert tray.state == State.IDLE


@pytest.mark.parametrize("error", [None, RuntimeError("load failed")])
def test_model_worker_only_reports_result(tray, error):
    tray.recognizer = Mock()
    tray.recognizer.load.side_effect = error
    tray._model_ready = False
    tray._loading = True
    worker = threading.Thread(target=tray._load_model_async)
    worker.start()
    worker.join()
    assert tray._loading
    tray.app.processEvents()
    assert tray.state == (State.ERROR if error else State.IDLE)


def test_autostart_failure_reverts_preference(tray, monkeypatch):
    monkeypatch.setattr("gui.autostart.set_autostart", Mock(side_effect=RuntimeError("failed")))
    save = Mock()
    monkeypatch.setattr(Config, "save", save)
    monkeypatch.setattr(tray_app, "themed_msgbox", Mock())
    tray.config.autostart_enabled = True
    tray._toggle_autostart(True)
    assert not tray.config.autostart_enabled
    save.assert_called_once()


def test_failed_listener_start_is_reported(tray):
    tray.hotkey.start.side_effect = RuntimeError("permission denied")
    tray._restore_state()
    assert tray.state == State.ERROR


def test_quit_cleans_up_settings_devices(tray):
    tray.recorder = Mock()
    recorder = tray.recorder
    tray.settings_window = Mock()
    tray._cleanup()
    recorder.stop.assert_called_once()
    tray.settings_window._stop_test_mic.assert_called_once()
    tray.settings_window.hotkey_btn._stop_capture.assert_called_once()


def test_missing_dependencies_reject_startup(tray, monkeypatch):
    monkeypatch.setattr(tray_app, "check_deps", lambda method: ["xclip"])
    monkeypatch.setattr(tray_app, "themed_msgbox", Mock())
    assert tray.start() is False
    assert not tray._loading


def test_startup_starts_background_load(tray, monkeypatch):
    monkeypatch.setattr(tray_app, "check_deps", lambda method: [])
    monkeypatch.setattr(tray_app.threading, "Thread", Mock())
    assert tray.start() is True
    assert tray._loading
