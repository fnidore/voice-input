"""配置与历史的外部输入校验和原子保存回归。"""

import json
from pathlib import Path

import pytest

from core.config import Config
from core.history import History, HistoryItem


@pytest.mark.parametrize("data", [[], None, {"history_max": -1}, {"sample_rate": 0},
                                    {"show_hud": "false"}, {"sound_volume": 2},
                                    {"input_device_index": -2}, {"input_method": "bad"}])
def test_invalid_config_is_backed_up(tmp_path, data):
    path = tmp_path / "config.json"
    original = json.dumps(data)
    path.write_text(original)
    assert Config.load(path) == Config()
    assert path.with_suffix(".bad").read_text() == original


def test_partial_config_preserves_known_values(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"hotkey": "f9", "future_field": true}')
    assert Config.load(path).hotkey == "f9"


def test_failed_save_does_not_truncate_original(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    Config(hotkey="f9").save(path)
    original = path.read_bytes()

    def fail_replace(self, target):
        raise OSError("replace failed")

    monkeypatch.setattr(Path, "replace", fail_replace)
    with pytest.raises(OSError, match="replace failed"):
        Config(hotkey="f4").save(path)
    assert path.read_bytes() == original
    assert list(tmp_path.iterdir()) == [path]


def test_history_creates_custom_parent_and_keeps_limit(tmp_path):
    path = tmp_path / "nested" / "history.json"
    history = History(max_items=2, path=path)
    for index in range(3):
        history.add(HistoryItem(str(index), 1.0, 0.1, float(index), "zh"))
    restored = History(max_items=2, path=path)
    assert [item.text for item in restored.recent()] == ["1", "2"]
    restored.clear()
    assert json.loads(path.read_text()) == []
