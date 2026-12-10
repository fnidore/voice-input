"""配置管理：加载 / 保存 / 默认值"""

from __future__ import annotations

import json
import logging
import math
import os
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "voice-input"
CONFIG_FILE = CONFIG_DIR / "config.json"
DATA_DIR = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "voice-input"
LOG_DIR = DATA_DIR / "logs"
HISTORY_FILE = DATA_DIR / "history.json"


def write_json_atomic(target: Path, data) -> None:
    """同目录写临时文件再替换，避免中断保存时截断原文件。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=target.parent, delete=False
        ) as handle:
            temporary = Path(handle.name)
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


@dataclass
class Config:
    # ---- 识别相关 ----
    model_preset: str = "sensevoice"      # 见 core/presets.py PRESETS
    custom_model_path: str = ""           # 当 model_preset=custom：ModelScope ID 或本地目录
    model_device: str = "cuda:0"          # cuda:0 / cpu（cuda 不可用会自动回退 cpu）
    language: str = "zh"                  # auto / zh / en / yue / ja / ko（仅多语种模型）
    hotwords: str = ""                    # 空格分隔的热词列表

    # ---- 录音相关 ----
    input_device_index: int | None = None  # None = 系统默认
    sample_rate: int = 16000

    # ---- 快捷键 ----
    hotkey: str = "f4"                    # pynput Key 名 / 字符 / vk:数字

    # ---- 输入注入 ----
    input_method: str = "paste"           # paste / type
    paste_key: str = "ctrl+v"
    terminal_paste_key: str = "ctrl+shift+v"

    # ---- 提示音 ----
    play_sound: bool = True
    sound_volume: float = 0.5             # 0~1

    # ---- 录音浮窗（胶囊 HUD）----
    show_hud: bool = True                 # 说话时屏幕底部显示状态浮窗

    # ---- 自启动 ----
    autostart_enabled: bool = False

    # ---- 历史记录 ----
    history_max: int = 20

    # ---- 本机常用词库 ----
    learn_vocabulary: bool = True
    use_automatic_hotwords: bool = True

    def save(self, path: Path | None = None) -> None:
        target = path or CONFIG_FILE
        self.validate()
        write_json_atomic(target, asdict(self))
        logger.info("config saved to %s", target)

    def validate(self) -> None:
        """配置文件属于外部输入，拒绝会破坏录音与界面的类型或范围。"""
        defaults = asdict(Config())
        for name, value in asdict(self).items():
            default = defaults[name]
            if name == "input_device_index":
                if value is not None and (type(value) is not int or value < 0):
                    raise ValueError("input_device_index 必须为非负整数或 null")
            elif name == "sound_volume":
                if (
                    type(value) not in (int, float)
                    or not math.isfinite(value)
                    or not 0 <= value <= 1
                ):
                    raise ValueError("sound_volume 必须在 0 到 1 之间")
            elif type(value) is not type(default):
                raise ValueError(f"配置字段 {name} 类型错误")
        if self.sample_rate <= 0 or self.history_max < 0:
            raise ValueError("sample_rate 必须大于 0，history_max 不能小于 0")
        if self.input_method not in ("paste", "type"):
            raise ValueError("input_method 必须为 paste 或 type")
        for name in ("hotkey", "model_device", "paste_key", "terminal_paste_key"):
            if not getattr(self, name).strip():
                raise ValueError(f"配置字段 {name} 不能为空")

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        target = path or CONFIG_FILE
        if not target.exists():
            logger.info("config not found, using defaults")
            cfg = cls()
            cfg.save(target)
            return cfg
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("配置文件顶层必须是 JSON 对象")
            # 忽略新版配置中的未知字段，缺失字段继续使用 dataclass 默认值。
            known = cls.__dataclass_fields__
            cfg = cls(**{k: v for k, v in data.items() if k in known})
            cfg.validate()
            return cfg
        except ValueError as e:
            logger.error("bad config (%s), backing up and using defaults", e)
            target.rename(target.with_suffix(".bad"))
            cfg = cls()
            cfg.save(target)
            return cfg


def ensure_dirs() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
