"""模型加载 + 识别：按预设切换模型，支持热词，cuda 不可用自动回退 cpu。"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import numpy as np

from core.presets import DEFAULT_PRESET, clean_text, get_preset, plan_offline_load

logger = logging.getLogger(__name__)


@dataclass
class RecognizeResult:
    text: str
    raw: str
    duration: float        # 录音时长（秒）
    elapsed: float         # 识别耗时（秒）
    rtf: float


def resolve_device(device: str) -> str:
    """cuda 不可用（CPU 版 PyTorch / 无 GPU）时回退 cpu，避免加载崩溃。"""
    if device.startswith("cuda"):
        try:
            import torch
            if not torch.cuda.is_available():
                logger.warning("cuda 不可用，回退 cpu（CPU 版 PyTorch 或无 GPU）")
                return "cpu"
        except Exception as e:
            logger.warning("torch 检测失败(%s)，回退 cpu", e)
            return "cpu"
    return device


class Recognizer:
    def __init__(self, preset_key: str = DEFAULT_PRESET, device: str = "cpu",
                 custom_model_path: str = "") -> None:
        self.preset = get_preset(preset_key)
        self.device = device
        # 自定义预设用用户填的 ID/路径，否则用预设内置 model_id
        self.model_id = (
            custom_model_path.strip() if self.preset.key == "custom"
            else self.preset.model_id
        )
        self.model = None  # 延迟加载

    def load(self) -> None:
        if self.model is not None:
            return
        if not self.model_id:
            raise ValueError("自定义模型路径为空，请在设置里填 ModelScope ID 或本地模型目录")
        self.device = resolve_device(self.device)

        # 两种模型各用官方接口，保留旧 FunASR 预设与自定义模型契约。
        if self.preset.backend == "qwen3":
            from core.qwen_recognizer import QwenRecognizer
            model = QwenRecognizer(self.model_id, self.device)
            model.load()
            self.model = model
            return

        # 智能离线：主模型+子模型本地全已缓存 → 传本地绝对路径，funasr 跳过联网下载/校验；
        # 任一缺失 → 维持在线（传 ID，首次自动下载）。不可变：拷贝 load_kwargs 再改。
        model_arg = self.model_id
        load_kwargs = dict(self.preset.load_kwargs)
        offline_ok, resolved = plan_offline_load(self.model_id, load_kwargs)
        if offline_ok:
            model_arg = resolved["model"]
            load_kwargs.update(resolved["load_kwargs"])
            logger.info("本地模型已就绪，离线加载（不联网）")
        else:
            logger.info("本地模型不全，在线模式加载（首次会联网下载）")

        from funasr import AutoModel  # 延迟 import 避免启动慢
        logger.info("loading %s on %s ...", model_arg, self.device)
        t0 = time.time()
        self.model = AutoModel(
            model=model_arg,
            device=self.device,
            disable_update=True,
            trust_remote_code=False,
            **load_kwargs,
        )
        logger.info("model loaded in %.1fs", time.time() - t0)

    def recognize(
        self,
        audio: np.ndarray,
        language: str = "zh",
        hotwords: str = "",
        sample_rate: int = 16000,
    ) -> RecognizeResult | None:
        if audio is None or len(audio) == 0:
            return None
        if sample_rate <= 0:
            raise ValueError("sample_rate 必须大于 0")
        if self.model is None:
            self.load()

        if self.preset.backend == "qwen3":
            return self.model.recognize(audio, language, hotwords, sample_rate)

        duration = len(audio) / sample_rate
        t0 = time.time()
        p = self.preset
        try:
            # 按预设能力透传参数：不支持的不传，避免该模型报错
            kwargs = dict(input=audio, cache={}, **p.gen_kwargs)
            # numpy 音频不携带采样率，必须告诉 FunASR 输入的真实采样率。
            kwargs["fs"] = sample_rate
            if p.accepts_language:
                kwargs["language"] = language
            if p.accepts_itn:
                kwargs["use_itn"] = True
            if p.accepts_hotword and hotwords.strip():
                kwargs["hotword"] = hotwords.strip()
            res = self.model.generate(**kwargs)
        except Exception:
            logger.exception("recognize failed")
            raise

        if not res:
            return None
        raw = res[0].get("text", "")
        text = clean_text(raw)
        elapsed = time.time() - t0
        rtf = elapsed / max(duration, 1e-6)
        return RecognizeResult(
            text=text, raw=raw, duration=duration, elapsed=elapsed, rtf=rtf
        )
