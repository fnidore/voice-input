"""本机常用词库，合并拼音个人词条和语音转写的词频。"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterable
from dataclasses import asdict, dataclass, replace
from functools import lru_cache
from itertools import chain
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time_ns
from unicodedata import normalize

from .config import DATA_DIR, write_json_atomic

logger = logging.getLogger(__name__)

_HAN = r"\u3400-\u9fff"
_WORD = re.compile(rf"[A-Za-z0-9{_HAN}][A-Za-z0-9{_HAN}._+#-]{{1,23}}")
_SPEECH_RUN = re.compile(rf"[{_HAN}]+|[A-Za-z0-9][A-Za-z0-9._+#-]*")
_STOP_WORDS = frozenset(
    "这个 那个 这些 那些 我们 你们 他们 它们 自己 什么 怎么 这样 那样 一个 两个 "
    "一样 一下 可以 需要 可能 应该 已经 还是 就是 然后 所以 因为 的话 现在 "
    "没有 不是 但是 如果 非常 比较 今天 昨天 明天 时候 觉得 知道 真的 "
    "的 了 在 是 我 你 他 她 它 有 和 跟 与 但 就 都 也 又 把 给 用 对 啊 呢 吗 嗯 这 那 "
    "a an and are as at be by for from in is it of on or so that the this to was with".split()
)
_AUTOMATIC_HOTWORDS_LIMIT = 16
_RECENT_PINYIN_LIMIT = 4


@dataclass(frozen=True)
class VocabularyWord:
    text: str
    speech_count: int = 0
    from_pinyin: bool = False
    # 自动同步首次看见新增词条的时间，纳秒。初始导入的词条没有新增时间。
    pinyin_learned_ns: int = 0


class Vocabulary:
    """由 GUI 主线程更新，同一词条可同时来自输入法和转写。"""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path if path is not None else DATA_DIR / "vocabulary.json"
        self._words: dict[str, VocabularyWord] = {}
        self._history_seeded = False
        self._pinyin_synced = False
        self.load_error = False
        self._load()

    def candidates(self, query: str = "") -> list[VocabularyWord]:
        # 至少两次转写都出现的词才进入候选，输入法个人词条可直接查看。
        query = normalize("NFKC", query.strip()).casefold()
        matches = [
            word for key, word in self._words.items()
            if query in key and (word.from_pinyin or word.speech_count >= 2)
        ]
        return sorted(matches, key=lambda word: (-word.speech_count, word.text.casefold()))

    def automatic_hotwords(self, manual_hotwords: str) -> list[str]:
        """按转写频次和输入法新增时间，为下一次识别挑选有限数量的词。"""
        manual_keys = {normalize("NFKC", word).casefold() for word in manual_hotwords.split()}
        spoken = []
        recent_pinyin = []
        for key, word in self._words.items():
            if key in manual_keys or key in _STOP_WORDS:
                continue
            # 纯语音候选需出现两次。输入法中已有的词再说过一次就可入选。
            if word.speech_count >= 2 or (word.from_pinyin and word.speech_count):
                spoken.append(word)
            elif word.from_pinyin and word.pinyin_learned_ns:
                recent_pinyin.append(word)

        spoken.sort(key=lambda word: (-word.speech_count, not word.from_pinyin, word.text.casefold()))
        recent_pinyin.sort(key=lambda word: (-word.pinyin_learned_ns, word.text.casefold()))
        # 给刚打过的新词留少量位置，避免整份拼音词库挤占识别上下文。
        recent_pinyin = recent_pinyin[:_RECENT_PINYIN_LIMIT]
        spoken = spoken[:_AUTOMATIC_HOTWORDS_LIMIT - len(recent_pinyin)]
        return [word.text for word in chain(spoken, recent_pinyin)]

    def learn_transcripts(
        self, texts: Iterable[str], *, previous_history: Iterable[str] = ()
    ) -> bool:
        # 首次启动从现有历史补录一次，避免把同一批转写反复计数。
        if not self._history_seeded:
            texts = chain(previous_history, texts)
        words = self._words.copy()
        # 输入法的中文词组可以跨多个分词片段，按转写原文核对完整词组。
        pinyin_phrases = {
            key: word.text for key, word in words.items()
            if word.from_pinyin and not key.isascii() and key not in _STOP_WORDS
        }
        for text in texts:
            normalized = normalize("NFKC", text)
            terms = _transcript_terms(normalized)
            folded = normalized.casefold()
            for key, term in pinyin_phrases.items():
                if key in folded:
                    terms.setdefault(key, term)
            for key, term in terms.items():
                word = words.get(key, VocabularyWord(term))
                words[key] = replace(word, speech_count=word.speech_count + 1)
        return self._save(words, history_seeded=True, pinyin_synced=self._pinyin_synced)

    def sync_pinyin(self, terms: Iterable[str]) -> bool:
        # 输入法移除的词不再标为输入法来源，保留已有语音计数。
        incoming = {}
        for term in sorted(terms):
            incoming.setdefault(term.casefold(), term)
        words = self._words.copy()
        for key, word in self._words.items():
            if not word.from_pinyin or key in incoming:
                continue
            if word.speech_count:
                words[key] = replace(word, from_pinyin=False, pinyin_learned_ns=0)
            else:
                del words[key]

        # 已有个人词库没有打字次数。只有后续同步真正新增的词才记入最近新增。
        learned_ns = time_ns() if self._pinyin_synced else 0
        for key, term in incoming.items():
            word = words.get(key, VocabularyWord(term))
            if not word.from_pinyin:
                words[key] = replace(word, from_pinyin=True, pinyin_learned_ns=learned_ns)
        return self._save(words, history_seeded=self._history_seeded, pinyin_synced=True)

    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("词库必须是 JSON 对象")
            seeded = raw["history_seeded"]
            entries = raw["words"]
            if type(seeded) is not bool or not isinstance(entries, list):
                raise ValueError("词库结构无效")

            words = {}
            for entry in entries:
                word = VocabularyWord(**entry)
                if (
                    not isinstance(word.text, str)
                    or not _is_word(word.text)
                    or type(word.speech_count) is not int
                    or word.speech_count < 0
                    or type(word.from_pinyin) is not bool
                    or type(word.pinyin_learned_ns) is not int
                    or word.pinyin_learned_ns < 0
                ):
                    raise ValueError("词条结构无效")
                words[word.text.casefold()] = word

            # 旧词库有输入法来源的词时，沿用原来的同步基线。
            pinyin_synced = raw.get("pinyin_synced", any(word.from_pinyin for word in words.values()))
            if type(pinyin_synced) is not bool:
                raise ValueError("输入法同步状态无效")
        except FileNotFoundError:
            return
        except (OSError, KeyError, TypeError, ValueError):
            # 读取失败时保护原文件，避免空词库自动覆盖已有数据。
            self.load_error = True
            logger.warning("无法读取本机常用词库，已停止写入")
            return

        self._history_seeded = seeded
        self._pinyin_synced = pinyin_synced
        self._words = words

    def _save(
        self, words: dict[str, VocabularyWord], *, history_seeded: bool, pinyin_synced: bool
    ) -> bool:
        if self.load_error:
            return False
        if (
            words == self._words
            and history_seeded == self._history_seeded
            and pinyin_synced == self._pinyin_synced
        ):
            return False
        write_json_atomic(self.path, {
            "history_seeded": history_seeded,
            "pinyin_synced": pinyin_synced,
            "words": [asdict(word) for word in words.values()],
        })
        self._words = words
        self._history_seeded = history_seeded
        self._pinyin_synced = pinyin_synced
        return True


@dataclass(frozen=True)
class PinyinSnapshot:
    status: str
    version: tuple[int, int, int, int] | None = None
    terms: frozenset[str] | None = None


def read_fcitx_pinyin(previous_version: tuple[int, int, int, int] | None = None) -> PinyinSnapshot:
    """只读 Fcitx5 拼音个人词典，词典未变时跳过解码。"""
    if not sys.platform.startswith("linux"):
        return PinyinSnapshot("当前系统仅收集语音候选词")
    path = DATA_DIR.parent / "fcitx5" / "pinyin" / "user.dict"
    try:
        info = path.stat()
    except FileNotFoundError:
        return PinyinSnapshot("等待 Fcitx5 拼音个人词库")
    except OSError:
        return PinyinSnapshot("无法读取 Fcitx5 拼音个人词库")

    version = (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size)
    if version == previous_version:
        return PinyinSnapshot("Fcitx5 拼音个人词库已同步", version)
    decoder = shutil.which("libime_pinyindict")
    if not decoder:
        return PinyinSnapshot("缺少 libime_pinyindict（Ubuntu/Debian 的 libime-bin）")

    # 打包版恢复系统库搜索路径，让系统解码工具使用自己的依赖。
    env = os.environ.copy()
    if getattr(sys, "frozen", False):
        if "LD_LIBRARY_PATH_ORIG" in env:
            env["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH_ORIG"]
        else:
            env.pop("LD_LIBRARY_PATH", None)
    try:
        decoded = subprocess.run(
            [decoder, "-d", str(path), "-"],
            check=True,
            capture_output=True,
            encoding="utf-8",
            timeout=5,
            env=env,
        ).stdout
    except (OSError, UnicodeError, subprocess.SubprocessError):
        # 解码结果和错误输出可能包含个人数据，只在设置页显示固定状态。
        return PinyinSnapshot("Fcitx5 拼音个人词库解码失败，下次自动重试")

    terms = set()
    for line in decoded.splitlines():
        fields = line.split()
        if len(fields) != 3:
            continue
        term = normalize("NFKC", fields[0])
        if _is_word(term):
            terms.add(term)
    return PinyinSnapshot("Fcitx5 拼音个人词库已同步", version, frozenset(terms))


@lru_cache(maxsize=1)
def _speech_tokenizer():
    from jieba import Tokenizer

    # 分词器只在内存复用，避免读写跨进程共享的临时词典缓存。
    tokenizer = Tokenizer()
    with TemporaryDirectory(prefix="voice-input-jieba-") as cache_dir:
        tokenizer.tmp_dir = cache_dir
        tokenizer.initialize()
    return tokenizer


def _transcript_terms(text: str) -> dict[str, str]:
    terms: dict[str, str] = {}
    for match in _SPEECH_RUN.finditer(text):
        run = match.group()
        if run.isascii():
            term = run.rstrip("._-")
            if _is_word(term) and term.casefold() not in _STOP_WORDS:
                terms.setdefault(term.casefold(), term)
            continue

        # 中文先分词，再补上可能被拆开的词尾，如「机械」和「臂」。
        tokens = list(_speech_tokenizer().cut(run))
        for index, token in enumerate(tokens):
            if token in _STOP_WORDS:
                continue
            if _is_word(token):
                terms.setdefault(token, token)
            if index == 0 or len(token) != 1:
                continue
            previous = tokens[index - 1]
            if previous not in _STOP_WORDS and _is_word(previous + token):
                terms.setdefault(previous + token, previous + token)
    return terms


def _is_word(text: str) -> bool:
    return bool(_WORD.fullmatch(text)) and any(char.isalpha() for char in text)
