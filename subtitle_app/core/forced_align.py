"""用 wav2vec CTC 把已经听写好的词再对齐一次。

文字保持 Whisper 的结果，只替换每个词的起止时间。模型是 MMS-300M 的强制对齐检查点，
词表是罗马字母，所以中文等文字会先用 uroman 转写再对齐。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

import numpy as np

from core.app_paths import models_dir
from core.transcriber import _fit_words

ALIGN_MODEL_ID = "MahmoudAshraf/mms-300m-1130-forced-aligner"
SAMPLE_RATE = 16000
_PAD_SEC = 0.12

_UROMAN_CODES = {
    "en": "eng",
    "zh": "zho",
    "ja": "jpn",
    "ko": "kor",
    "fr": "fra",
    "de": "deu",
    "es": "spa",
    "ru": "rus",
}

_model = None
_tokenizer = None
_blank_id = 0
_device = None
_uroman = None


def prepare_wav2vec_aligner(on_log: Callable[[str], None] | None = None) -> None:
    """加载对齐模型。同一个进程里只加载一次。"""
    global _model, _tokenizer, _blank_id, _device
    if _model is not None:
        return
    try:
        import torch
        from transformers import AutoTokenizer, Wav2Vec2ForCTC
    except ImportError as exc:
        raise RuntimeError(
            "缺少 wav2vec 对齐依赖。请安装 torch、transformers 和 uroman 后再勾选这个选项。"
        ) from exc

    if on_log:
        on_log("正在加载 wav2vec 对齐模型（首次会下载约 1.3GB）...")
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    cache_dir = models_dir() / "wav2vec"
    cache_dir.mkdir(parents=True, exist_ok=True)
    _device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    _tokenizer = AutoTokenizer.from_pretrained(ALIGN_MODEL_ID, cache_dir=cache_dir)
    blank = _tokenizer.pad_token_id
    _blank_id = int(blank if blank is not None else 0)
    try:
        _model = _load_model(torch, Wav2Vec2ForCTC, cache_dir, _device)
    except RuntimeError as exc:
        if _device.type != "cuda" or "out of memory" not in str(exc).lower():
            raise
        if on_log:
            on_log("显存不够，wav2vec 改用 CPU。")
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        _device = torch.device("cpu")
        _model = _load_model(torch, Wav2Vec2ForCTC, cache_dir, _device)
    if on_log:
        on_log(f"wav2vec 对齐设备: {'CUDA' if _device.type == 'cuda' else 'CPU'}")


def align_sentences(
    audio_path: Path,
    sentences: list[dict],
    language: str = "en",
    on_log: Callable[[str], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
) -> list[dict]:
    """按句把词时间换成 wav2vec 的结果。某一句失败时保留原来的词时间。"""
    prepare_wav2vec_aligner(on_log)
    audio, sample_rate = _read_wav(audio_path)
    if sample_rate != SAMPLE_RATE:
        audio = _resample(audio, sample_rate, SAMPLE_RATE)
    aligned = 0
    for index, sentence in enumerate(sentences, start=1):
        if is_cancelled and is_cancelled():
            if on_log:
                on_log("wav2vec 对齐已取消。")
            break
        try:
            words = _align_sentence(audio, sentence, language)
        except Exception as exc:
            if on_log:
                on_log(f"第 {index} 句对齐失败，保留原来的词时间：{exc}")
            continue
        if words:
            sentence["words"] = words
            aligned += 1
    if on_log:
        on_log(f"wav2vec 对齐: {aligned}/{len(sentences)} 句")
    return sentences


def display_words(sentence: dict) -> list[str]:
    existing = sentence.get("words") or []
    texts = [str(word.get("text") or "").strip() for word in existing]
    texts = [text for text in texts if text]
    if texts:
        return texts
    raw = str(sentence.get("text") or "").strip()
    parts = [part for part in raw.split() if part]
    if len(parts) > 1:
        return parts
    if raw and _has_cjk(raw):
        return [ch for ch in raw if not ch.isspace()]
    return parts


def normalize_roman(text: str) -> str:
    return "".join(ch for ch in text.lower() if ("a" <= ch <= "z") or ch == "'")


def romanize_word(word: str, language: str) -> str:
    global _uroman
    if _uroman is None:
        from uroman import Uroman

        _uroman = Uroman()
    code = _UROMAN_CODES.get(language)
    roman = _uroman.romanize_string(word, lcode=code) if code else _uroman.romanize_string(word)
    return normalize_roman(roman)


def viterbi_token_frames(log_probs, tokens: list[int], blank_id: int) -> list[int] | None:
    """每个 token 被发出的帧号。对不上时返回 None。"""
    import torch

    if not tokens:
        return []
    emission = log_probs if isinstance(log_probs, torch.Tensor) else torch.tensor(log_probs)
    emission = emission.detach().float().cpu()
    token_tensor = torch.tensor(tokens, dtype=torch.long)
    num_frame, _num_class = emission.shape
    num_tokens = len(tokens)
    if num_frame < num_tokens:
        return None

    trellis = torch.full((num_frame + 1, num_tokens + 1), float("-inf"))
    trellis[0, 0] = 0.0
    blank_scores = emission[:, blank_id]
    token_scores = emission[:, token_tensor]
    for frame in range(num_frame):
        stay = trellis[frame, 1:] + blank_scores[frame]
        change = trellis[frame, :-1] + token_scores[frame]
        trellis[frame + 1, 1:] = torch.maximum(stay, change)
        trellis[frame + 1, 0] = trellis[frame, 0] + blank_scores[frame]
    if not torch.isfinite(trellis[-1, -1]):
        return None

    frames = [-1] * num_tokens
    frame = num_frame
    index = num_tokens
    while frame > 0 and index > 0:
        stay = trellis[frame - 1, index] + blank_scores[frame - 1]
        change = trellis[frame - 1, index - 1] + token_scores[frame - 1, index - 1]
        if change >= stay and torch.isfinite(trellis[frame - 1, index - 1]):
            index -= 1
            frames[index] = frame - 1
        frame -= 1
    if any(item < 0 for item in frames):
        return None
    return frames


def word_times_from_frames(
    words: list[str],
    token_ranges: list[tuple[int, int] | None],
    token_frames: list[int],
    frame_sec: float,
    offset_sec: float,
    sentence_start: float,
    sentence_end: float,
) -> list[dict] | None:
    """把每个词对应的字符帧收成词时间，没有字母的词插在前后词之间。"""
    count = len(words)
    starts: list[float | None] = [None] * count
    ends: list[float | None] = [None] * count
    for index, token_range in enumerate(token_ranges):
        if token_range is None:
            continue
        first, last = token_range
        starts[index] = offset_sec + token_frames[first] * frame_sec
        ends[index] = offset_sec + (token_frames[last - 1] + 1) * frame_sec
    next_start: float | None = None
    for index in range(count - 1, -1, -1):
        if starts[index] is None:
            continue
        if next_start is not None and ends[index] is not None and ends[index] < next_start:
            ends[index] = next_start
        next_start = starts[index]
    for index in range(count):
        if starts[index] is not None:
            continue
        left = ends[index - 1] if index > 0 and ends[index - 1] is not None else sentence_start
        right = sentence_end
        for later in range(index + 1, count):
            if starts[later] is not None:
                right = starts[later]
                break
        starts[index] = left
        ends[index] = right
    drafted = [
        {"text": words[index], "start": starts[index], "end": ends[index]}
        for index in range(count)
        if starts[index] is not None and ends[index] is not None
    ]
    return _fit_words(drafted, sentence_start, sentence_end)


def _align_sentence(audio: np.ndarray, sentence: dict, language: str) -> list[dict] | None:
    words = display_words(sentence)
    if not words:
        return None
    try:
        sentence_start = float(sentence["start"])
        sentence_end = float(sentence["end"])
    except (KeyError, TypeError, ValueError):
        return None
    if sentence_end < sentence_start:
        return None

    vocab = _tokenizer.get_vocab()
    token_ids: list[int] = []
    ranges: list[tuple[int, int] | None] = []
    for word in words:
        roman = romanize_word(word, language)
        ids = [vocab[ch] for ch in roman if ch in vocab]
        if not ids:
            ranges.append(None)
            continue
        start = len(token_ids)
        token_ids.extend(ids)
        ranges.append((start, len(token_ids)))
    if not token_ids:
        return None

    slice_start = max(0.0, sentence_start - _PAD_SEC)
    slice_end = min(len(audio) / SAMPLE_RATE, sentence_end + _PAD_SEC)
    sample_start = int(slice_start * SAMPLE_RATE)
    sample_end = max(sample_start + 1, int(slice_end * SAMPLE_RATE))
    chunk = audio[sample_start:sample_end]
    log_probs = _emission(chunk)
    frames = viterbi_token_frames(log_probs, token_ids, _blank_id)
    if not frames:
        return None
    frame_sec = (len(chunk) / SAMPLE_RATE) / log_probs.shape[0]
    return word_times_from_frames(
        words,
        ranges,
        frames,
        frame_sec,
        slice_start,
        sentence_start,
        sentence_end,
    )


def _emission(chunk: np.ndarray):
    import torch

    waveform = torch.from_numpy(np.ascontiguousarray(chunk)).unsqueeze(0).to(_device)
    with torch.inference_mode():
        logits = _model(waveform).logits[0]
        return torch.log_softmax(logits, dim=-1)


def _load_model(torch, model_cls, cache_dir: Path, device):
    model = model_cls.from_pretrained(ALIGN_MODEL_ID, cache_dir=cache_dir)
    model.to(device)
    model.eval()
    return model


def _read_wav(path: Path) -> tuple[np.ndarray, int]:
    import wave

    with wave.open(str(path), "rb") as handle:
        rate = handle.getframerate()
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        frames = handle.readframes(handle.getnframes())
    if width != 2:
        raise RuntimeError("wav2vec 对齐需要 16-bit PCM 音频。")
    audio = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    return np.ascontiguousarray(audio), rate


def _resample(audio: np.ndarray, orig_rate: int, target_rate: int) -> np.ndarray:
    if orig_rate == target_rate or len(audio) == 0:
        return audio
    new_length = int(round(len(audio) * target_rate / orig_rate))
    old_x = np.linspace(0.0, 1.0, num=len(audio), endpoint=False)
    new_x = np.linspace(0.0, 1.0, num=max(1, new_length), endpoint=False)
    return np.interp(new_x, old_x, audio).astype(np.float32)


def _has_cjk(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if (
            0x3400 <= code <= 0x9FFF
            or 0x3040 <= code <= 0x30FF
            or 0xAC00 <= code <= 0xD7AF
        ):
            return True
    return False
