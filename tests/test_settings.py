"""设置保存必须成功落盘后生效，自启开关仅在变化时调用。"""

from unittest.mock import Mock

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("sounddevice")
from PySide6.QtWidgets import QApplication, QMessageBox

from core.config import Config
from core.history import History
from core.vocabulary import Vocabulary
from gui.settings_window import SettingsWindow


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(SettingsWindow, "_probe_actual_device", lambda self: None)
    monkeypatch.setattr("gui.settings_window.Recorder.list_devices", lambda self: [])
    monkeypatch.setattr("gui.settings_window.gpu_runtime.detect_nvidia", lambda: False)
    monkeypatch.setattr(Config, "save", Mock())
    monkeypatch.setattr(QMessageBox, "information", Mock())
    monkeypatch.setattr(QMessageBox, "warning", Mock())
    instance = SettingsWindow(
        Config(), History(path=tmp_path / "history.json"),
        vocabulary=Vocabulary(tmp_path / "vocabulary.json"),
    )
    yield instance
    instance._log_timer.stop()
    instance.close()
    instance.deleteLater()
    app.processEvents()


def test_save_does_not_mutate_original_and_skips_unchanged_autostart(window):
    original = window.config
    autostart = Mock()
    window.autostartToggled.connect(autostart)
    window.hotkey_btn.set_spec("f9")
    window._save()
    assert original.hotkey == "f4"
    assert window.config.hotkey == "f9"
    autostart.assert_not_called()


def test_failed_save_keeps_live_config(window, monkeypatch):
    original = window.config
    changed = Mock()
    window.configChanged.connect(changed)
    monkeypatch.setattr(Config, "save", Mock(side_effect=OSError("disk full")))
    window.hotkey_btn.set_spec("f9")
    window._save()
    assert window.config is original
    changed.assert_not_called()


def test_autostart_change_emitted_once(window):
    changed = Mock()
    window.autostartToggled.connect(changed)
    window.chk_autostart.setChecked(True)
    window._save()
    window._save()
    changed.assert_called_once_with(True)


def test_empty_custom_model_is_rejected(window):
    original = window.config
    window.cmb_preset.setCurrentIndex(window.cmb_preset.findData("custom"))
    window._save()
    assert window.config is original
    Config.save.assert_not_called()


def test_save_includes_hotwords_without_enter(window):
    window.chips_hotwords._input.setText("机械臂 涛涛鱼")
    window._save()
    assert window.config.hotwords == "机械臂 涛涛鱼"


def test_search_and_adopt_local_candidate_only_updates_hotwords_on_save(window):
    window.vocabulary.sync_pinyin(["机械臂", "深度相机"])
    window.vocabulary_search.setText("机械")
    assert window.vocabulary_tree.topLevelItemCount() == 1
    window.vocabulary_tree.topLevelItem(0).setSelected(True)
    assert window.btn_add_candidates.isEnabled()
    window.btn_add_candidates.click()
    assert window.chips_hotwords.words() == ["机械臂"]
    assert window.config.hotwords == ""

    window.chk_learn_vocabulary.setChecked(False)
    window._save()
    assert window.config.hotwords == "机械臂"
    assert not window.config.learn_vocabulary
    assert "自动收集已关闭" in window.lbl_vocabulary_status.text()


def test_automatic_hotwords_preview_and_preference(window):
    window.cmb_preset.setCurrentIndex(window.cmb_preset.findData("qwen3_asr"))
    window.vocabulary.learn_transcripts(["ROS2", "ROS2"])
    window._save()
    assert window.config.hotwords == ""
    assert window.lbl_automatic_hotwords.text() == "自动热词 1 个 · ROS2"

    window.chk_automatic_hotwords.setChecked(False)
    window._save()
    assert not window.config.use_automatic_hotwords
    assert window.lbl_automatic_hotwords.text() == "自动热词已关闭"


def test_mic_test_stops_when_window_hides(window, monkeypatch):
    recorder = Mock()
    monkeypatch.setattr("gui.settings_window.Recorder", Mock(return_value=recorder))
    window.show()
    window._test_mic()
    assert not window.btn_test_mic.isEnabled()
    window.hide()
    recorder.stop.assert_called_once()
    assert window.recorder_for_levels is None
    assert window.btn_test_mic.isEnabled()


def test_mic_test_failure_is_visible(window, monkeypatch):
    recorder = Mock()
    recorder.start.return_value = False
    monkeypatch.setattr("gui.settings_window.Recorder", Mock(return_value=recorder))
    window._test_mic()
    assert window.recorder_for_levels is None
    QMessageBox.warning.assert_called_once()
