"""动态生成青绿色声波托盘图标。

三/多态：idle 待机 / recording 录音 / processing 识别中 / error 错误 / paused 暂停。
造型：青绿色圆角磁贴 + 白色声波 + 右上角状态点。

保存为 PNG 文件后用 QIcon(filepath) 创建
—— GNOME AppIndicator 必须文件路径才能稳定显示。

公开 API 与旧版一致：icon_idle/recording/processing/error/paused + regenerate_all。
"""

from __future__ import annotations

import os
from pathlib import Path

from PIL import Image, ImageDraw
from PySide6.QtGui import QIcon

try:
    from .style import PALETTE
except Exception:  # 允许脱离包单测
    PALETTE = {"rec": "#ef6c54", "proc": "#e8a13a", "error": "#e0584f", "idle": "#99a0b0",
               "surface": "#ffffff", "border_2": "#dde0e7", "bg": "#f1f4f8"}

ICON_SIZE = 256

CACHE_DIR = Path(
    os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")
) / "voice-input" / "icons" / "wave-v2"


def _rgb(hex_str: str) -> tuple[int, int, int]:
    h = hex_str.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


# 青绿色品牌磁贴
TILE_FILL = (22, 104, 92)      # 青绿
TILE_EDGE = (67, 144, 124)     # 柔和边缘

# 状态点颜色
COLORS = {
    "idle":       _rgb(PALETTE["idle"]),    # 灰
    "recording":  _rgb(PALETTE["rec"]),     # 珊瑚
    "processing": _rgb(PALETTE["proc"]),    # 琥珀
    "error":      _rgb(PALETTE["error"]),   # 红
    "paused":     (192, 197, 208),          # 浅灰
}
# 哪些状态显示右上角状态点
DOT_STATES = {"recording", "processing", "error"}


def _draw_wave(d: ImageDraw.ImageDraw) -> None:
    """五段声波轮廓，缩小到系统托盘尺寸仍保持清晰。"""
    width = 17
    for x, top, bottom in ((67, 112, 147), (97, 83, 177), (127, 65, 190),
                           (157, 95, 165), (187, 116, 145)):
        d.rounded_rectangle(
            (x - width // 2, top, x + width // 2, bottom),
            radius=width // 2,
            fill=(246, 251, 246, 255),
        )


def _draw_icon(state: str) -> Image.Image:
    status_color = COLORS[state]
    img = Image.new("RGBA", (ICON_SIZE, ICON_SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    pad = max(2, round(ICON_SIZE * 0.045))
    radius = round(ICON_SIZE * 0.27)
    # 青绿色圆角磁贴
    d.rounded_rectangle(
        (pad, pad, ICON_SIZE - pad, ICON_SIZE - pad), radius=radius,
        fill=TILE_FILL + (255,), outline=TILE_EDGE + (255,),
        width=max(1, round(ICON_SIZE * 0.012)),
    )

    _draw_wave(d)
    if state == "paused":
        # 暂停用两条短竖线，避免只依赖颜色区分状态。
        d.rounded_rectangle((186, 36, 193, 60), radius=2, fill=(255, 255, 255, 255))
        d.rounded_rectangle((199, 36, 206, 60), radius=2, fill=(255, 255, 255, 255))

    # 右上角状态点（带磁贴底色的描边环，像“突出”在角上）
    if state in DOT_STATES:
        cx, cy = round(ICON_SIZE * 0.78), round(ICON_SIZE * 0.22)
        r = round(ICON_SIZE * 0.105)
        ring = max(2, round(ICON_SIZE * 0.03))
        d.ellipse((cx - r - ring, cy - r - ring, cx + r + ring, cy + r + ring),
                  fill=TILE_FILL + (255,))
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=status_color + (255,))
        # error 状态：点内画白色感叹号
        if state == "error":
            lw = max(2, round(ICON_SIZE * 0.022))
            d.line((cx, cy - round(r * 0.42), cx, cy + round(r * 0.12)),
                   fill=(255, 255, 255, 255), width=lw)
            dot = max(1, round(lw * 0.6))
            dy = cy + round(r * 0.46)
            d.ellipse((cx - dot, dy - dot, cx + dot, dy + dot), fill=(255, 255, 255, 255))

    return img


_ICON_CACHE: dict[str, QIcon] = {}


def _get_icon(state: str) -> QIcon:
    if state in _ICON_CACHE:
        return _ICON_CACHE[state]
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = CACHE_DIR / f"voice-input-{state}.png"
    _draw_icon(state).save(path, format="PNG")
    ic = QIcon(str(path))
    _ICON_CACHE[state] = ic
    return ic


def icon_idle() -> QIcon:
    return _get_icon("idle")


def icon_recording() -> QIcon:
    return _get_icon("recording")


def icon_processing() -> QIcon:
    return _get_icon("processing")


def icon_error() -> QIcon:
    return _get_icon("error")


def icon_paused() -> QIcon:
    return _get_icon("paused")


def regenerate_all() -> None:
    """强制重新生成所有图标（调试用）。"""
    _ICON_CACHE.clear()
    for state in COLORS:
        _get_icon(state)
