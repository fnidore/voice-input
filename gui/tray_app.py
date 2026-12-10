"""托盘应用：状态机 + 串起 core 模块"""

from __future__ import annotations

import logging
import subprocess
import threading
import time
from dataclasses import replace
from enum import Enum

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from core import sound
from core.audio import Recorder
from core.config import Config
from core.history import History, HistoryItem
from core.hotkey import HotkeyListener
from core.inject import (
    check_deps,
    inject_via_paste,
    inject_via_type,
)
from core.presets import get_preset
from core.recognizer import Recognizer
from core.vocabulary import PinyinSnapshot, Vocabulary, read_fcitx_pinyin

from .floating_window import ActivationReason, FloatingStatusWindow
from .icons import (
    icon_error,
    icon_idle,
    icon_paused,
    icon_processing,
    icon_recording,
)
from .recording_hud import RecordingHUD
from .settings_window import SettingsWindow
from .style import themed_msgbox

logger = logging.getLogger(__name__)


def _notify(title: str, body: str, critical: bool = False) -> None:
    """用 notify-send 发桌面通知，避免 QSystemTrayIcon.showMessage 触发 GNOME
    AppIndicator 把托盘图标 fallback 成蓝色信息感叹号。"""
    try:
        subprocess.Popen(
            [
                "notify-send",
                "-a", "Voice Input",
                "-u", "critical" if critical else "normal",
                "-i", "audio-input-microphone",
                title,
                body,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception as e:
        logger.debug("notify-send failed: %s", e)


class State(Enum):
    INIT = "init"
    IDLE = "idle"
    RECORDING = "recording"
    PROCESSING = "processing"
    ERROR = "error"
    PAUSED = "paused"


class TrayApp(QObject):

    levelChanged = Signal(float)
    stateChanged = Signal(object)   # State
    recognized = Signal(object)     # HistoryItem
    hotkeyPressed = Signal()
    hotkeyReleased = Signal()
    modelLoaded = Signal(str)
    processingFinished = Signal(object, str)
    _pinyinRead = Signal(object)

    def __init__(
        self,
        app: QApplication,
        config: Config,
        use_floating: bool = False,
    ) -> None:
        super().__init__()
        self.app = app
        self.config = config
        self.use_floating = use_floating
        self.history = History(max_items=config.history_max)
        self.vocabulary = Vocabulary()
        self._pinyin_version: tuple[int, int, int, int] | None = None
        self._pinyin_status = "等待检查输入法词库"
        self._pinyin_reading = False
        self._pinyin_timer = QTimer(self)
        self._pinyin_timer.setInterval(60_000)
        self._pinyin_timer.timeout.connect(self._sync_pinyin_async)
        self._pinyinRead.connect(self._finish_pinyin_sync, Qt.QueuedConnection)
        self.recognizer = Recognizer(preset_key=config.model_preset, device=config.model_device,
                                     custom_model_path=config.custom_model_path)
        self.recorder: Recorder | None = None
        self.hotkey = HotkeyListener(
            on_press=self.hotkeyPressed.emit,
            on_release=self.hotkeyReleased.emit,
        )
        self.state = State.INIT
        self._paused = False
        self._loading = False
        self._processing = False
        self._closing = False
        self._model_ready = False
        self._reload_pending = False
        self._cancel_injection = threading.Event()
        self._recording_config: Config | None = None
        # 所有状态切换与 QWidget 操作均由 Qt 主线程执行。
        self.hotkeyPressed.connect(self._on_hotkey_press, Qt.QueuedConnection)
        self.hotkeyReleased.connect(self._on_hotkey_release, Qt.QueuedConnection)
        self.modelLoaded.connect(self._on_model_loaded)
        self.processingFinished.connect(self._on_processing_finished)
        self.app.aboutToQuit.connect(self._cleanup)

        # 根据托盘可用性选择 UI backend（两者接口一致）
        if use_floating:
            logger.info("UI backend = FloatingStatusWindow (no system tray)")
            self.tray = FloatingStatusWindow()
        else:
            logger.info("UI backend = QSystemTrayIcon")
            self.tray = QSystemTrayIcon(icon_idle())

        self.tray.setIcon(icon_idle())
        self.tray.setToolTip("Voice Input · 初始化中...")
        self.menu = QMenu()
        self._build_menu()
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._on_tray_activated)

        # 录音胶囊 HUD（屏幕底部居中弹出；设置里可开关 show_hud）
        self.hud = RecordingHUD()
        self.stateChanged.connect(self._update_hud)
        self.levelChanged.connect(self.hud.on_level)
        self.recognized.connect(self._hud_recognized)

        self.settings_window: SettingsWindow | None = None
        self.recognized.connect(self._on_recognized)
        self.stateChanged.connect(self._on_state_changed)

    # ---------- 启动 ----------
    def start(self) -> bool:
        missing = check_deps(self.config.input_method)
        if missing:
            themed_msgbox(
                "critical",
                "缺少系统依赖",
                f"缺少: {', '.join(missing)}\n请先运行: sudo apt install -y {' '.join(missing)}",
            )
            return False
        self.tray.show()
        self._update_vocabulary_collection()
        # 模型加载放后台
        self._reload_model()
        return True

    def _load_model_async(self) -> None:
        try:
            self.recognizer.load()
        except Exception as e:
            logger.exception("model load failed")
            self.modelLoaded.emit(str(e) or type(e).__name__)
            return
        self.modelLoaded.emit("")

    def _on_model_loaded(self, error: str) -> None:
        self._loading = False
        if self._closing:
            return
        self._model_ready = not error
        if error:
            self.tray.setToolTip(f"Voice Input · 模型加载失败: {error}")
            _notify("模型加载失败", error, critical=True)
        self._restore_state()
        if not error and self.state == State.IDLE:
            _notify("Voice Input 就绪", f"按住 [{self.hotkey.description}] 说话")

    def _restore_state(self) -> None:
        """任务完成后保留暂停意图，并在空闲时应用待加载的模型配置。"""
        if self._closing:
            return
        if self.recorder is not None:
            self._set_state(State.RECORDING)
            return
        if self._reload_pending and not self._loading and not self._processing:
            self._reload_model()
            return
        if self._paused:
            self._set_state(State.PAUSED)
        elif self._loading:
            self._set_state(State.INIT)
        elif not self._model_ready:
            self._set_state(State.ERROR)
        elif self._processing:
            self._set_state(State.PROCESSING)
        else:
            try:
                self.hotkey.set_hotkey(self.config.hotkey)
                self.hotkey.start()
            except Exception as e:
                logger.exception("hotkey start failed")
                self._set_state(State.ERROR)
                _notify("快捷键监听失败", str(e), critical=True)
                return
            self.hud.set_hotkey_label(self.hotkey.description)
            self._set_state(State.IDLE)

    # ---------- 菜单 ----------
    def _build_menu(self) -> None:
        self.act_state = QAction("状态: 初始化中", self.menu)
        self.act_state.setEnabled(False)
        self.menu.addAction(self.act_state)
        self.menu.addSeparator()

        self.act_pause = QAction("暂停监听", self.menu)
        self.act_pause.setCheckable(True)
        self.act_pause.triggered.connect(self._toggle_pause)
        self.menu.addAction(self.act_pause)

        act_settings = QAction("设置...", self.menu)
        act_settings.triggered.connect(self.show_settings)
        self.menu.addAction(act_settings)

        act_reload = QAction("重新加载模型", self.menu)
        act_reload.triggered.connect(self._reload_model)
        self.menu.addAction(act_reload)

        self.menu.addSeparator()
        act_quit = QAction("退出", self.menu)
        act_quit.triggered.connect(self.quit)
        self.menu.addAction(act_quit)

    def _on_tray_activated(self, reason) -> None:
        # 兼容 QSystemTrayIcon.ActivationReason 和 FloatingStatusWindow 的 IntEnum
        if reason == QSystemTrayIcon.DoubleClick or reason == ActivationReason.DoubleClick:
            self.show_settings()

    def show_settings(self) -> None:
        if self.settings_window is None:
            self.settings_window = SettingsWindow(
                self.config, self.history, vocabulary=self.vocabulary
            )
            self.settings_window.configChanged.connect(self._apply_config)
            self.settings_window.autostartToggled.connect(self._toggle_autostart)
            self.settings_window.hudResetRequested.connect(self.hud.reset_position)
            self.recognized.connect(lambda _: self.settings_window.refresh_history())
        self.settings_window.refresh_vocabulary(self._pinyin_status)
        self.settings_window.show()
        self.settings_window.raise_()
        self.settings_window.activateWindow()

    def _toggle_pause(self, checked: bool) -> None:
        self._paused = checked
        if checked:
            self.hotkey.stop()
            # 暂停丢弃当前录音；尚未下发的识别文字也不再注入。
            self._cancel_injection.set()
            if self.recorder is not None:
                self.recorder.stop()
                self.recorder = None
                self._recording_config = None
            self.act_pause.setText("继续监听")
        else:
            self.act_pause.setText("暂停监听")
        self._restore_state()

    def _reload_model(self) -> None:
        if self._closing:
            return
        if self._loading or self._processing or self.recorder is not None:
            self._reload_pending = True
            return
        self._reload_pending = False
        self._loading = True
        self._model_ready = False
        self.hotkey.stop()
        self.recognizer = Recognizer(preset_key=self.config.model_preset, device=self.config.model_device,
                                     custom_model_path=self.config.custom_model_path)
        self._set_state(State.PAUSED if self._paused else State.INIT)
        self.tray.setToolTip("Voice Input · 加载模型中...")
        threading.Thread(target=self._load_model_async, daemon=True).start()

    def _toggle_autostart(self, enabled: bool) -> None:
        from .autostart import set_autostart  # 延迟 import
        try:
            set_autostart(enabled)
            _notify(
                "开机自启",
                "已启用（登录后自动启动）" if enabled else "已禁用",
            )
        except Exception as e:
            # 系统没有应用自启变更，恢复显示和配置，允许用户修正后重试。
            self.config.autostart_enabled = not enabled
            if self.settings_window is not None:
                self.settings_window.chk_autostart.setChecked(not enabled)
            try:
                self.config.save()
            except OSError:
                logger.exception("failed to persist reverted autostart preference")
            themed_msgbox("critical", "自启配置失败", str(e))

    def _apply_config(self, cfg: Config) -> None:
        old = self.config
        self.config = cfg
        # 当前录音仍用启动时的配置，快捷键在松开旧按键后才切换。
        if self.recorder is None:
            self.hotkey.set_hotkey(cfg.hotkey)
        self.hud.set_hotkey_label(self.hotkey.description)
        self._update_hud(self.state)
        if old.learn_vocabulary != cfg.learn_vocabulary:
            self._update_vocabulary_collection()
        if (old.model_preset, old.model_device, old.custom_model_path) != (
            cfg.model_preset, cfg.model_device, cfg.custom_model_path
        ):
            self._reload_model()

    def quit(self) -> None:
        self._cleanup()
        self.app.quit()

    def _cleanup(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._pinyin_timer.stop()
        self._cancel_injection.set()
        try:
            self.hotkey.stop()
        except Exception:
            logger.exception("hotkey shutdown failed")
        if self.recorder is not None:
            try:
                self.recorder.stop()
            except Exception:
                logger.exception("recorder shutdown failed")
            self.recorder = None
        if self.settings_window is not None:
            self.settings_window._stop_test_mic()
            self.settings_window.hotkey_btn._stop_capture()
        self.hud.hide()
        self.tray.hide()

    # ---------- 本机词库 ----------
    def _update_vocabulary_collection(self) -> None:
        if self.config.learn_vocabulary and not self.vocabulary.load_error:
            self._learn_transcripts([], self.history.recent())
            self._pinyin_timer.start()
            self._sync_pinyin_async()
        else:
            self._pinyin_timer.stop()
        self._refresh_vocabulary_view()

    def _learn_transcripts(self, items: list[HistoryItem], previous_history: list[HistoryItem]) -> None:
        try:
            changed = self.vocabulary.learn_transcripts(
                (item.text for item in items),
                previous_history=(item.text for item in previous_history),
            )
        except (ImportError, OSError):
            logger.warning("无法保存语音候选词", exc_info=True)
            return
        if changed:
            self._refresh_vocabulary_view()

    def _sync_pinyin_async(self) -> None:
        if self._closing or self._pinyin_reading or not self.config.learn_vocabulary:
            return
        # 只把文件版本传给后台线程，解码结果交回主线程与语音计数合并。
        version = self._pinyin_version
        self._pinyin_reading = True

        def read() -> None:
            self._pinyinRead.emit(read_fcitx_pinyin(version))

        threading.Thread(target=read, daemon=True).start()

    def _finish_pinyin_sync(self, result: PinyinSnapshot) -> None:
        self._pinyin_reading = False
        if self._closing or not self.config.learn_vocabulary:
            return
        status_changed = self._pinyin_status != result.status
        self._pinyin_status = result.status
        changed = False
        if result.terms is not None:
            try:
                changed = self.vocabulary.sync_pinyin(result.terms)
                self._pinyin_version = result.version
            except OSError:
                self._pinyin_status = "无法保存本机词库，下次自动重试"
                status_changed = True
                logger.warning("无法保存输入法候选词", exc_info=True)
        if changed or status_changed:
            self._refresh_vocabulary_view()

    def _refresh_vocabulary_view(self) -> None:
        if self.settings_window is not None:
            self.settings_window.refresh_vocabulary(self._pinyin_status)

    # ---------- 录音浮窗 ----------
    def _update_hud(self, s: State) -> None:
        if self.config.show_hud:
            self.hud.set_app_state(s.value)
        elif self.hud.isVisible():
            self.hud.set_app_state("idle")   # 关闭开关后立刻淡出

    def _hud_recognized(self, _item) -> None:
        if self.config.show_hud:
            self.hud.on_recognized()

    # ---------- 状态机 ----------
    def _set_state(self, s: State) -> None:
        self.state = s
        self.stateChanged.emit(s)

    def _on_state_changed(self, s: State) -> None:
        labels = {
            State.INIT: ("状态: 初始化中", icon_idle()),
            State.IDLE: ("状态: 待机", icon_idle()),
            State.RECORDING: ("状态: 录音中", icon_recording()),
            State.PROCESSING: ("状态: 识别中", icon_processing()),
            State.ERROR: ("状态: 错误", icon_error()),
            State.PAUSED: ("状态: 已暂停", icon_paused()),
        }
        text, ico = labels.get(s, ("状态: ?", icon_idle()))
        self.act_state.setText(text)
        self.tray.setIcon(ico)
        self.tray.setToolTip(f"Voice Input · {text}（快捷键 {self.config.hotkey}）")

    # ---------- 快捷键 -> 录音 ----------
    def _on_hotkey_press(self) -> None:
        if self._closing or self.state != State.IDLE:
            return
        self._recording_config = replace(self.config)
        self._cancel_injection.clear()
        self.recorder = Recorder(
            sample_rate=self.config.sample_rate,
            input_device=self.config.input_device_index,
            on_level=lambda v: self.levelChanged.emit(v),
        )
        if not self.recorder.start():
            logger.error("recorder failed to start")
            self.recorder = None
            self._set_state(State.ERROR)
            QTimer.singleShot(2000, self._restore_state)
            return
        self._set_state(State.RECORDING)
        if self.config.play_sound:
            sound.play_start(self.config.sound_volume)

    def _on_hotkey_release(self) -> None:
        if self.state != State.RECORDING:
            return
        if self.recorder is None:
            return
        audio = self.recorder.stop()
        self.recorder = None
        cfg = self._recording_config
        self._recording_config = None
        if cfg.play_sound:
            sound.play_stop(cfg.sound_volume)

        if audio is None or len(audio) == 0:
            self._restore_state()
            return
        duration = len(audio) / cfg.sample_rate
        if duration < 0.25:
            logger.info("audio too short: %.2fs, skip", duration)
            self._restore_state()
            return

        # 在主线程按最新词库挑词，连同本次录音配置交给识别线程。
        if cfg.use_automatic_hotwords and get_preset(cfg.model_preset).accepts_hotword:
            automatic = self.vocabulary.automatic_hotwords(cfg.hotwords)
            if automatic:
                cfg = replace(cfg, hotwords=" ".join([*cfg.hotwords.split(), *automatic]))

        self._processing = True
        self._set_state(State.PROCESSING)
        threading.Thread(
            target=self._recognize_and_inject,
            args=(audio, cfg),
            daemon=True,
        ).start()

    def _recognize_and_inject(self, audio, cfg: Config) -> None:
        item = None
        error = ""
        try:
            res = self.recognizer.recognize(
                audio,
                language=cfg.language,
                hotwords=cfg.hotwords,
                sample_rate=cfg.sample_rate,
            )
            if res is None or not res.text:
                logger.info("empty recognition result")
                return
            logger.info(
                "recognized [%.2fs RTF=%.2f]: %r", res.duration, res.rtf, res.text
            )
            # 注入文字
            time.sleep(0.05)
            if self._cancel_injection.is_set():
                return
            if cfg.input_method == "type":
                inject_via_type(res.text)
            else:
                inject_via_paste(
                    res.text,
                    paste_key=cfg.paste_key,
                    terminal_paste_key=cfg.terminal_paste_key,
                )
            # 记录历史
            item = HistoryItem(
                text=res.text,
                duration=res.duration,
                rtf=res.rtf,
                ts=time.time(),
                language=cfg.language,
            )
        except Exception as e:
            error = str(e) or type(e).__name__
            logger.exception("recognition or text injection failed")
        finally:
            self.processingFinished.emit(item, error)

    def _on_processing_finished(self, item: HistoryItem | None, error: str) -> None:
        self._processing = False
        if self._closing:
            return
        if item is not None:
            previous_history = self.history.recent()
            self.history.add(item)
            if self.config.learn_vocabulary and not self.vocabulary.load_error:
                self._learn_transcripts([item], previous_history)
        if error:
            _notify("识别或文字输入失败", error, critical=True)
        self._restore_state()
        if error and not self._paused and not self._loading:
            self._set_state(State.ERROR)
            QTimer.singleShot(2000, self._restore_state)
        elif item is not None and not self._cancel_injection.is_set():
            self.recognized.emit(item)

    def _on_recognized(self, item: HistoryItem) -> None:
        # 在托盘 tooltip 显示最近一句（截断）
        snippet = item.text[:40] + ("..." if len(item.text) > 40 else "")
        self.tray.setToolTip(
            f"Voice Input · 待机（按住 {self.hotkey.description}）\n上次: {snippet}"
        )
