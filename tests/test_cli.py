"""CLI 的粘贴复用、设备回退及录音清理均以替身验证。"""

import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

pytest.importorskip("sounddevice")
import main


def test_cli_paste_uses_shared_backend(monkeypatch):
    paste = Mock()
    monkeypatch.setattr(main, "inject_via_paste", paste)
    main.type_text_paste("你好", "shift+Insert", "ctrl+v", verbose=False)
    paste.assert_called_once_with("你好", "shift+Insert", "ctrl+v")


def test_cli_load_uses_resolved_device(monkeypatch):
    model = Mock()
    monkeypatch.setitem(sys.modules, "funasr", SimpleNamespace(AutoModel=model))
    monkeypatch.setattr(main, "resolve_device", lambda device: "cpu")
    main.load_model("cuda:0")
    assert model.call_args.kwargs["device"] == "cpu"


def test_cli_start_failure_releases_stream(monkeypatch):
    stream = Mock()
    stream.start.side_effect = RuntimeError("mic busy")
    monkeypatch.setattr(main.sd, "InputStream", Mock(return_value=stream))
    app = main.VoiceInput(Mock(), "a")
    app.start_recording()
    stream.close.assert_called_once()
    assert app.stream is None
    assert not app.recording


def test_cli_stop_failure_still_releases_stream():
    app = main.VoiceInput(Mock(), "a")
    stream = Mock()
    stream.stop.side_effect = RuntimeError("device lost")
    app.stream = stream
    app.recording = True
    app.stop_recording()
    stream.close.assert_called_once()
    assert not app.processing


def test_gui_start_failure_does_not_enter_event_loop(monkeypatch):
    pytest.importorskip("PySide6")
    import voice_input_gui

    app = Mock()
    tray = Mock()
    tray.start.return_value = False
    monkeypatch.setattr(voice_input_gui, "QApplication", Mock(return_value=app))
    monkeypatch.setattr(voice_input_gui, "ensure_dirs", Mock())
    monkeypatch.setattr(voice_input_gui, "setup_logging", Mock())
    monkeypatch.setattr(voice_input_gui, "activate_gpu_runtime", Mock())
    monkeypatch.setattr(voice_input_gui, "acquire_single_instance_lock", Mock(return_value=object()))
    monkeypatch.setattr(voice_input_gui, "_wait_for_tray", Mock(return_value=True))
    monkeypatch.setattr(voice_input_gui, "_install_signal_handlers", Mock())
    monkeypatch.setattr(voice_input_gui.Config, "load", Mock(return_value=voice_input_gui.Config()))
    monkeypatch.setattr("gui.tray_app.TrayApp", Mock(return_value=tray))
    assert voice_input_gui.main() == 1
    app.exec.assert_not_called()
    tray._cleanup.assert_called_once()
