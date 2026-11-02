"""Qwen 识别接线离线回归，不下载模型、不连接 GPU。"""

from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock
import sys

import numpy as np
import pytest

from core.qwen_recognizer import QwenRecognizer
from core.recognizer import Recognizer


class FakeInputs(dict):
    def to(self, device, dtype):
        return self


@pytest.fixture
def qwen(monkeypatch):
    # 只模拟张量接口；断言真实输入与生成参数，不依赖机器上的 torch 安装。
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(inference_mode=nullcontext))
    monkeypatch.setitem(sys.modules, "librosa", SimpleNamespace(resample=Mock(return_value=np.zeros(16000))))
    model = QwenRecognizer("Qwen/Qwen3-ASR-1.7B-hf", "cpu")
    model.model = Mock(device="cpu", dtype="float32")
    model.model.generate.return_value = np.ones((1, 5), dtype=int)
    model.processor = Mock()
    model.processor.apply_transcription_request.return_value = FakeInputs(input_ids=np.ones((1, 3), dtype=int))
    model.processor.decode.side_effect = lambda ids, **kwargs: ["你好" if kwargs else "language Chinese<asr_text>你好"]
    return model


def test_qwen_preserves_text_and_passes_hotword_context(qwen):
    audio = np.zeros(16000, dtype=np.float32)
    result = qwen.recognize(audio, "zh", "涛涛鱼 机械臂", 16000)
    call = qwen.processor.apply_transcription_request.call_args.kwargs
    assert call["language"] == "zh"
    assert "涛涛鱼 机械臂" in call["prompt"]
    np.testing.assert_array_equal(call["audio"], audio)
    assert result.text == "你好"
    assert result.duration == 1.0
    assert qwen.model.generate.call_args.kwargs["do_sample"] is False


def test_auto_language_and_resampling(qwen):
    qwen.recognize(np.zeros(48000), "auto", "", 48000)
    call = qwen.processor.apply_transcription_request.call_args.kwargs
    assert call["language"] is None
    assert call["prompt"] is None
    assert len(call["audio"]) == 16000
    assert sys.modules["librosa"].resample.call_args.kwargs == {"orig_sr": 48000, "target_sr": 16000}


def test_long_recording_keeps_all_samples(qwen):
    audio = np.arange(16000 * 53, dtype=np.float32)
    qwen.recognize(audio, "zh", "", 16000)
    segments = [call.kwargs["audio"] for call in qwen.processor.apply_transcription_request.call_args_list]
    assert len(segments) == 3
    assert max(map(len, segments)) <= 25 * 16000
    np.testing.assert_array_equal(np.concatenate(segments), audio)


def test_truncated_output_is_not_returned(qwen):
    qwen.model.generate.return_value = np.ones((1, 515), dtype=int)
    with pytest.raises(RuntimeError, match="长度限制"):
        qwen.recognize(np.zeros(16000), "zh", "", 16000)


def test_public_recognizer_routes_qwen_backend(qwen):
    recognizer = Recognizer("qwen3_asr", "cpu")
    recognizer.model = qwen
    assert recognizer.recognize(np.zeros(16000)).text == "你好"


def test_qwen_load_uses_native_local_model(monkeypatch, tmp_path):
    from core import qwen_recognizer

    processor = Mock()
    model = Mock()
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(bfloat16="bf16", float32="fp32"))
    monkeypatch.setitem(sys.modules, "transformers", SimpleNamespace(
        AutoProcessor=processor, AutoModelForMultimodalLM=model,
    ))
    monkeypatch.setattr(qwen_recognizer, "resolve_local_model_dir", lambda model_id: tmp_path)
    recognizer = QwenRecognizer("Qwen/Qwen3-ASR-1.7B-hf", "cuda:0")
    recognizer.load()
    processor.from_pretrained.assert_called_once_with(str(tmp_path), local_files_only=True)
    assert model.from_pretrained.call_args.kwargs["dtype"] == "bf16"
    assert model.from_pretrained.call_args.kwargs["local_files_only"] is True
