"""core.inject 跨平台文字注入层测试。

设计目标：
- Linux 后端保留原有 xdotool/xclip 行为（回归保护）。
- Windows / macOS 后端用 pyperclip 写剪贴板 + pynput 模拟粘贴键。
- 公共接口（inject_via_paste / inject_via_type / check_deps 等）跨平台一致。
"""

from __future__ import annotations

import sys
import types
from unittest.mock import Mock

import pytest

from core import inject
from core.inject import linux as linux_backend
from core.inject import macos as mac_backend
from core.inject import windows as win_backend


# --------------------------------------------------------------------------- #
# 平台分发
# --------------------------------------------------------------------------- #
class TestBackendSelection:
    def test_linux(self):
        assert inject._select_backend("linux") is linux_backend

    def test_linux2(self):
        assert inject._select_backend("linux2") is linux_backend

    def test_windows(self):
        assert inject._select_backend("win32") is win_backend

    def test_macos(self):
        assert inject._select_backend("darwin") is mac_backend

    def test_unknown_defaults_to_linux(self):
        assert inject._select_backend("freebsd14") is linux_backend


# --------------------------------------------------------------------------- #
# 公共接口存在且可调用
# --------------------------------------------------------------------------- #
class TestPublicApi:
    @pytest.mark.parametrize(
        "name",
        [
            "inject_via_paste",
            "inject_via_type",
            "check_deps",
            "is_terminal_window",
            "detect_active_window_class",
            "get_backend_name",
        ],
    )
    def test_export_is_callable(self, name):
        assert callable(getattr(inject, name))


# --------------------------------------------------------------------------- #
# Linux 后端：保留 xclip/xdotool 行为
# --------------------------------------------------------------------------- #
class TestLinuxBackend:
    def _patch_subprocess(self, monkeypatch):
        calls = []

        def fake_run(cmd, *a, **k):
            calls.append(cmd)

            class R:
                returncode = 0
                stdout = ""  # detect(text=True) 返回空串 -> 非终端

            r = R()
            # 真实的 `xclip -selection clipboard -o` 不带 text=True，返回 bytes，
            # 让 mock 也返回 bytes，覆盖剪贴板备份/恢复的 bytes 代码路径。
            if "xclip" in cmd and "-o" in cmd:
                r.stdout = b"original-clipboard"
            return r

        monkeypatch.setattr(linux_backend.subprocess, "run", fake_run)
        return calls

    def test_paste_writes_clipboard_and_presses_key(self, monkeypatch):
        calls = self._patch_subprocess(monkeypatch)
        linux_backend.inject_via_paste("你好", "ctrl+v", "ctrl+shift+v")
        assert any("xclip" in str(c) for c in calls), "应写入 xclip 剪贴板"
        assert any("xdotool" in str(c) for c in calls), "应用 xdotool 模拟粘贴键"

    def test_paste_empty_is_noop(self, monkeypatch):
        calls = self._patch_subprocess(monkeypatch)
        linux_backend.inject_via_paste("", "ctrl+v", "ctrl+shift+v")
        assert calls == []

    def test_type_uses_xdotool_type(self, monkeypatch):
        calls = self._patch_subprocess(monkeypatch)
        linux_backend.inject_via_type("abc")
        assert any("xdotool" in str(c) and "type" in str(c) for c in calls)

    def test_check_deps_reports_missing(self, monkeypatch):
        # which 全部返回非 0 -> 全部缺失
        def fake_run(cmd, *a, **k):
            class R:
                returncode = 1
                stdout = ""

            return R()

        monkeypatch.setattr(linux_backend.subprocess, "run", fake_run)
        missing = linux_backend.check_deps("paste")
        assert "xdotool" in missing
        assert "xclip" in missing


# --------------------------------------------------------------------------- #
# Windows / macOS 后端：pyperclip + pynput
# --------------------------------------------------------------------------- #
def _install_fake_clipboard_and_keyboard(monkeypatch):
    """注入假的 pyperclip 与 pynput，返回 (state) 供断言。"""
    state = {"copies": [], "pressed": []}

    fake_pyperclip = types.SimpleNamespace(
        copy=lambda t: state["copies"].append(t),
        paste=lambda: "",
    )
    monkeypatch.setitem(sys.modules, "pyperclip", fake_pyperclip)

    class FakeController:
        def press(self, k):
            state["pressed"].append(("press", k))

        def release(self, k):
            state["pressed"].append(("release", k))

        def type(self, t):
            state["pressed"].append(("type", t))

    fake_key = types.SimpleNamespace(ctrl="KEY_CTRL", cmd="KEY_CMD", shift="KEY_SHIFT")
    fake_keyboard = types.SimpleNamespace(Controller=FakeController, Key=fake_key)
    fake_pynput = types.SimpleNamespace(keyboard=fake_keyboard)
    monkeypatch.setitem(sys.modules, "pynput", fake_pynput)
    monkeypatch.setitem(sys.modules, "pynput.keyboard", fake_keyboard)
    return state


class TestWindowsBackend:
    def test_paste_copies_text_and_presses_ctrl(self, monkeypatch):
        state = _install_fake_clipboard_and_keyboard(monkeypatch)
        win_backend.inject_via_paste("你好世界")
        assert "你好世界" in state["copies"]
        # Ctrl+V：修饰键先按后放，主键 v 夹在中间
        assert state["pressed"] == [
            ("press", "KEY_CTRL"),
            ("press", "v"),
            ("release", "v"),
            ("release", "KEY_CTRL"),
        ]

    def test_paste_empty_is_noop(self, monkeypatch):
        state = _install_fake_clipboard_and_keyboard(monkeypatch)
        win_backend.inject_via_paste("")
        assert state["copies"] == []
        assert state["pressed"] == []

    def test_check_deps_is_empty(self, monkeypatch):
        # Windows 不依赖外部命令行工具（mock pyperclip/pynput 模拟已安装，
        # 避免在 headless Linux CI 上真实 import pynput 触发 X 连接失败）
        _install_fake_clipboard_and_keyboard(monkeypatch)
        assert win_backend.check_deps("paste") == []

    def test_is_terminal_window_false(self):
        assert win_backend.is_terminal_window() is False


class TestMacosBackend:
    def test_paste_copies_text_and_presses_cmd(self, monkeypatch):
        state = _install_fake_clipboard_and_keyboard(monkeypatch)
        mac_backend.inject_via_paste("hello")
        assert "hello" in state["copies"]
        # macOS 用 Cmd+V（配置默认 ctrl+v 被转换为 cmd+v）
        assert state["pressed"] == [
            ("press", "KEY_CMD"),
            ("press", "v"),
            ("release", "v"),
            ("release", "KEY_CMD"),
        ]

    def test_check_deps_is_empty(self, monkeypatch):
        _install_fake_clipboard_and_keyboard(monkeypatch)
        assert mac_backend.check_deps("paste") == []


def test_linux_failed_paste_raises_and_restores_own_clipboard(monkeypatch):
    import subprocess

    monkeypatch.setattr(linux_backend.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(linux_backend, "detect_active_window_class", lambda: "editor")
    values = {"clipboard": b"original", "primary": b"selection"}

    def run(cmd, **kwargs):
        if cmd[0] == "xdotool":
            assert kwargs["check"] is True
            raise subprocess.CalledProcessError(1, cmd)
        selection = cmd[2]
        if "-o" in cmd:
            return subprocess.CompletedProcess(cmd, 0, values[selection])
        values[selection] = kwargs["input"]
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(linux_backend.subprocess, "run", run)
    with pytest.raises(subprocess.CalledProcessError):
        linux_backend.inject_via_paste("hello")
    assert values["clipboard"] == b"original"
    assert values["primary"] == b"selection"


def test_linux_type_handles_leading_options_as_text(monkeypatch):
    run = Mock()
    monkeypatch.setattr(linux_backend.subprocess, "run", run)
    linux_backend.inject_via_type("--help")
    assert run.call_args.args[0][-2:] == ["--", "--help"]
    assert run.call_args.kwargs["check"] is True


def test_invalid_combo_does_not_touch_clipboard(monkeypatch):
    state = _install_fake_clipboard_and_keyboard(monkeypatch)
    with pytest.raises(ValueError, match="主键"):
        win_backend.inject_via_paste("hello", "ctrl+shift")
    assert state["copies"] == []
    assert state["pressed"] == []


def test_failed_main_key_releases_modifiers_and_restores_clipboard(monkeypatch):
    from core.inject import _pynput_common

    state = _install_fake_clipboard_and_keyboard(monkeypatch)
    monkeypatch.setattr(_pynput_common.time, "sleep", lambda seconds: None)
    clipboard = {"text": "original"}
    sys.modules["pyperclip"].paste = lambda: clipboard["text"]
    sys.modules["pyperclip"].copy = lambda text: clipboard.update(text=text)

    class Controller:
        def press(self, key):
            if key == "v":
                raise RuntimeError("key rejected")
            state["pressed"].append(("press", key))

        def release(self, key):
            state["pressed"].append(("release", key))

    sys.modules["pynput.keyboard"].Controller = Controller
    with pytest.raises(RuntimeError, match="key rejected"):
        win_backend.inject_via_paste("hello")
    assert state["pressed"] == [("press", "KEY_CTRL"), ("release", "KEY_CTRL")]
    assert clipboard["text"] == "original"
