"""通过流替身检查录音首帧、失败清理和重复启停。"""

from unittest.mock import Mock

import numpy as np
import pytest

pytest.importorskip("sounddevice")
from core.audio import Recorder


def test_first_callback_during_start_is_kept(monkeypatch):
    recorder = Recorder()
    stream = Mock()
    frame = np.array([[0.25], [0.5]], dtype=np.float32)
    stream.start.side_effect = lambda: recorder._callback(frame, 2, None, None)
    monkeypatch.setattr("core.audio.sd.InputStream", Mock(return_value=stream))
    assert recorder.start()
    assert recorder.start() is False
    np.testing.assert_array_equal(recorder.stop(), frame[:, 0])
    stream.close.assert_called_once()
    assert recorder.stop() is None


def test_start_failure_closes_created_stream(monkeypatch):
    stream = Mock()
    stream.start.side_effect = RuntimeError("device busy")
    monkeypatch.setattr("core.audio.sd.InputStream", Mock(return_value=stream))
    recorder = Recorder()
    assert recorder.start() is False
    stream.close.assert_called_once()
    assert not recorder._running
    assert recorder._stream is None


def test_stop_failure_still_closes_stream(monkeypatch):
    stream = Mock()
    stream.stop.side_effect = RuntimeError("device disconnected")
    monkeypatch.setattr("core.audio.sd.InputStream", Mock(return_value=stream))
    recorder = Recorder()
    assert recorder.start()
    recorder.stop()
    stream.close.assert_called_once()


def test_audio_callback_copies_frame_and_reports_peak(monkeypatch):
    stream = Mock()
    monkeypatch.setattr("core.audio.sd.InputStream", Mock(return_value=stream))
    levels = []
    recorder = Recorder(on_level=levels.append)
    recorder.start()
    frame = np.array([[-0.75], [0.25]], dtype=np.float32)
    recorder._callback(frame, 2, None, None)
    frame[:] = 0
    np.testing.assert_array_equal(recorder.stop(), [-0.75, 0.25])
    assert levels == [0.75]
    recorder._callback(frame, 2, None, None)
    assert recorder._chunks == []
