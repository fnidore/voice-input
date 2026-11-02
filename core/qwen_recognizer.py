"""Qwen3-ASR 原生 Transformers 后端，音频与推理均留在本机。"""

from __future__ import annotations

import logging
import time

import numpy as np

from core.presets import resolve_local_model_dir
from core.recognizer import RecognizeResult

logger = logging.getLogger(__name__)


class QwenRecognizer:
    def __init__(self, model_id: str, device: str) -> None:
        self.model_id = model_id
        self.device = device
        self.model = None
        self.processor = None

    def load(self) -> None:
        import torch
        try:
            from transformers import AutoModelForMultimodalLM, AutoProcessor
        except ImportError as error:
            raise RuntimeError("Qwen3-ASR 需要 transformers>=5.13，请安装项目最新依赖。") from error

        # 优先直接使用缓存，首次下载采用国内 ModelScope 官方模型仓库。
        local_dir = resolve_local_model_dir(self.model_id)
        if local_dir is None:
            from modelscope import snapshot_download
            local_dir = snapshot_download(self.model_id)
        path = str(local_dir)
        dtype = torch.bfloat16 if self.device.startswith("cuda") else torch.float32
        logger.info("loading Qwen3-ASR from %s on %s", path, self.device)
        self.processor = AutoProcessor.from_pretrained(path, local_files_only=True)
        self.model = AutoModelForMultimodalLM.from_pretrained(
            path,
            dtype=dtype,
            local_files_only=True,
            attn_implementation="sdpa",
        ).to(self.device).eval()
        logger.info("Qwen3-ASR loaded on %s", self.device)

    def recognize(
        self,
        audio: np.ndarray,
        language: str,
        hotwords: str,
        sample_rate: int,
    ) -> RecognizeResult:
        import torch
        import librosa

        started = time.perf_counter()
        duration = len(audio) / sample_rate
        # numpy 数据没有采样率元信息，统一重采样后再交给 16 kHz 前端。
        samples = np.asarray(audio, dtype=np.float32)
        if sample_rate != 16000:
            samples = librosa.resample(samples, orig_sr=sample_rate, target_sr=16000)

        # 分段限制单次注意力与 KV 缓存占用；短句不切段，长句保留全部音频。
        texts = []
        raws = []
        chunk_samples = 25 * 16000
        prompt = f"相关词汇：{hotwords.strip()}" if hotwords.strip() else None
        # 均分长录音，避免最后一段只剩几毫秒，缺少上下文却仍触发生成。
        chunk_count = max(1, (len(samples) + chunk_samples - 1) // chunk_samples)
        for segment in np.array_split(samples, chunk_count):
            inputs = self.processor.apply_transcription_request(
                audio=segment,
                language=None if language == "auto" else language,
                prompt=prompt,
            ).to(self.model.device, self.model.dtype)
            with torch.inference_mode():
                output = self.model.generate(
                    **inputs,
                    max_new_tokens=512,
                    do_sample=False,
                )
            generated = output[:, inputs["input_ids"].shape[1]:]
            # 达到生成上限属于不完整结果，不能把截断文本直接发到输入框。
            if generated.shape[1] >= 512:
                raise RuntimeError("识别结果超过单段长度限制，请分成较短的句子录音。")
            raws.append(self.processor.decode(generated)[0])
            texts.append(self.processor.decode(generated, return_format="transcription_only")[0].strip())

        elapsed = time.perf_counter() - started
        return RecognizeResult(
            text=" ".join(text for text in texts if text),
            raw="\n".join(raws),
            duration=duration,
            elapsed=elapsed,
            rtf=elapsed / max(duration, 1e-6),
        )
