"""常用词采集和落盘回归，使用临时词库及虚构词条。"""

import subprocess
from unittest.mock import Mock

import pytest

from core import vocabulary
from core.vocabulary import Vocabulary, VocabularyWord


def test_speech_counts_each_transcript_once_and_seeds_history_only_once(tmp_path):
    path = tmp_path / "vocabulary.json"
    library = Vocabulary(path)
    previous = ["机械臂和 Qwen3-ASR，Qwen3-ASR。"]
    assert library.learn_transcripts([], previous_history=previous)
    assert library.candidates() == []

    library = Vocabulary(path)
    assert not library.learn_transcripts([], previous_history=previous)
    assert library.learn_transcripts(["机械臂调好了，qwen3-asr 已经运行。"])
    assert library.candidates("机械臂") == [VocabularyWord("机械臂", speech_count=2)]
    assert library.candidates("QWEN3") == [VocabularyWord("Qwen3-ASR", speech_count=2)]
    assert library.candidates("已经") == []
    assert "已经运行" not in path.read_text(encoding="utf-8")


def test_pinyin_sync_merges_sources_and_keeps_speech_counts_when_word_is_removed(tmp_path):
    library = Vocabulary(tmp_path / "vocabulary.json")
    assert library.sync_pinyin(["ROS2", "ros2", "点云配准"])
    assert not library.sync_pinyin(["ros2", "ROS2", "点云配准"])
    library.learn_transcripts(["ROS2 运行。", "使用 ros2 查询。"])
    assert library.candidates("ros") == [VocabularyWord("ROS2", 2, True)]

    assert library.sync_pinyin([])
    assert library.candidates() == [VocabularyWord("ROS2", 2)]
    assert Vocabulary(library.path).candidates() == library.candidates()


def test_automatic_hotwords_use_both_sources_and_skip_manual_terms(tmp_path):
    library = Vocabulary(tmp_path / "vocabulary.json")
    library.sync_pinyin(["ROS2", "点云配准", "深度相机"])
    library.learn_transcripts(["ros2", "点云配准", "Qwen3-ASR", "Qwen3-ASR", "SingleHit"])
    library.sync_pinyin(["ROS2", "点云配准", "深度相机", "双臂导航"])

    assert library.automatic_hotwords("ＲＯＳ２") == ["Qwen3-ASR", "点云配准", "双臂导航"]
    assert Vocabulary(library.path).automatic_hotwords("") == [
        "Qwen3-ASR", "ROS2", "点云配准", "双臂导航",
    ]


def test_automatic_hotwords_cap_total_and_reserve_latest_input_words(tmp_path, monkeypatch):
    library = Vocabulary(tmp_path / "vocabulary.json")
    spoken = [f"spoken{index:02}" for index in range(20)]
    library.learn_transcripts([" ".join(spoken)] * 2)
    library.sync_pinyin([])
    typed = []
    for index in range(5):
        monkeypatch.setattr(vocabulary, "time_ns", lambda: index + 1)
        typed.append(f"typed{index}")
        library.sync_pinyin(typed)

    assert library.automatic_hotwords("") == spoken[:12] + typed[:0:-1]
    assert not library.sync_pinyin(typed)


def test_legacy_vocabulary_keeps_existing_words_and_detects_new_input_terms(tmp_path):
    path = tmp_path / "vocabulary.json"
    path.write_text(
        '{"history_seeded": true, "words": [{"text": "ROS2", '
        '"speech_count": 2, "from_pinyin": true}]}',
        encoding="utf-8",
    )
    library = Vocabulary(path)
    assert not library.load_error
    assert library.automatic_hotwords("") == ["ROS2"]
    library.sync_pinyin(["ROS2", "双臂导航"])
    assert Vocabulary(path).automatic_hotwords("") == ["ROS2", "双臂导航"]


def test_corrupt_library_is_not_overwritten(tmp_path):
    path = tmp_path / "vocabulary.json"
    path.write_text('{"history_seeded": true, "words": [null]}', encoding="utf-8")
    before = path.read_bytes()
    library = Vocabulary(path)
    assert library.load_error
    assert not library.sync_pinyin(["机械臂"])
    assert path.read_bytes() == before


def test_write_failure_can_retry_without_counting_a_transcript_twice(tmp_path, monkeypatch):
    library = Vocabulary(tmp_path / "vocabulary.json")
    with monkeypatch.context() as patch:
        patch.setattr(vocabulary, "write_json_atomic", Mock(side_effect=OSError("disk full")))
        with pytest.raises(OSError):
            library.learn_transcripts(["ROS2"], previous_history=["ROS2"])
    assert library.candidates() == []
    assert library.learn_transcripts(["ROS2"], previous_history=["ROS2"])
    assert library.candidates() == [VocabularyWord("ROS2", 2)]


@pytest.fixture
def pinyin_dictionary(tmp_path, monkeypatch):
    monkeypatch.setattr(vocabulary.sys, "platform", "linux")
    monkeypatch.setattr(vocabulary, "DATA_DIR", tmp_path / "voice-input")
    path = tmp_path / "fcitx5" / "pinyin" / "user.dict"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"fixture dictionary")
    monkeypatch.setattr(vocabulary.shutil, "which", lambda _: "/usr/bin/libime_pinyindict")
    return path


def test_fcitx_decoder_only_reads_personal_dictionary_and_reloads_after_replacement(
    pinyin_dictionary, monkeypatch
):
    decoder = Mock(return_value=subprocess.CompletedProcess(
        [], 0, "机械臂 ji'xie'bi 0\n机械臂 ji'xie'bi -1\n单 dan 0\n", ""
    ))
    monkeypatch.setattr(vocabulary.subprocess, "run", decoder)
    snapshot = vocabulary.read_fcitx_pinyin()
    assert snapshot.terms == {"机械臂"}
    assert decoder.call_args.args[0] == ["/usr/bin/libime_pinyindict", "-d", str(pinyin_dictionary), "-"]
    assert vocabulary.read_fcitx_pinyin(snapshot.version).terms is None
    decoder.assert_called_once()

    replacement = pinyin_dictionary.with_suffix(".new")
    replacement.write_bytes(b"new dictionary")
    replacement.replace(pinyin_dictionary)
    updated = vocabulary.read_fcitx_pinyin(snapshot.version)
    assert updated.version != snapshot.version
    assert decoder.call_count == 2


def test_fcitx_decoder_error_is_distinct_from_valid_empty_snapshot(pinyin_dictionary, monkeypatch):
    decoder = Mock(side_effect=subprocess.TimeoutExpired([], 5))
    monkeypatch.setattr(vocabulary.subprocess, "run", decoder)
    result = vocabulary.read_fcitx_pinyin()
    assert result.terms is None
    assert result.version is None
    decoder.side_effect = None
    decoder.return_value = subprocess.CompletedProcess([], 0, "", "")
    assert vocabulary.read_fcitx_pinyin().terms == set()
