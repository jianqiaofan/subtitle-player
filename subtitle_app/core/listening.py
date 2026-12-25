"""听力精听的练习稿和时间计算。

练习稿是 JSON。音频另给，或写在 audio 字段里（相对练习稿所在目录）。

{
  "title": "Accommodation enquiry",
  "audio": "accommodation.wav",
  "segments": [
    {
      "start": 0.0,
      "end": 2.4,
      "text": "Great Land hotel. How can I help you?",
      "translation": "大地酒店。请问需要什么帮助？",
      "words": [
        {"text": "Great", "start": 0.12, "end": 0.48}
      ]
    }
  ]
}

没有 words 时，按词长把整句时长摊开，点词仍然能跳到大致位置。
"""

from __future__ import annotations

import array
import json
import struct
from dataclasses import dataclass
from pathlib import Path

from core.app_paths import app_dir

LEAD_IN_SEC = 0.06
# 精听进程只播放这些音频。转写练习稿的 audio 字段也按这个范围决定要不要另存一份。
PLAYABLE_AUDIO_SUFFIXES = (".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac", ".wma")


@dataclass(frozen=True)
class WordCue:
    text: str
    start: float
    end: float


@dataclass(frozen=True)
class SentenceCue:
    index: int
    start: float
    end: float
    text: str
    translation: str
    words: tuple[WordCue, ...]


@dataclass(frozen=True)
class Transcript:
    title: str
    audio: str | None
    sentences: tuple[SentenceCue, ...]


def sample_practice() -> tuple[Path, Path] | None:
    folder = app_dir() / "examples" / "listening"
    audio = folder / "accommodation.wav"
    script = folder / "accommodation.words.json"
    if audio.is_file() and script.is_file():
        return audio, script
    return None


def load_transcript(path: Path) -> Transcript:
    if path.suffix.lower() in (".srt", ".vtt"):
        return _transcript_from_subtitle(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"词时间文件不是有效的 JSON：{exc}") from exc
    if isinstance(data, list):
        raw_segments = data
        title = path.stem
        audio = None
    elif isinstance(data, dict):
        raw_segments = data.get("segments", data.get("sentences"))
        title = str(data.get("title") or path.stem)
        audio_value = data.get("audio")
        audio = audio_value if isinstance(audio_value, str) and audio_value.strip() else None
    else:
        raise ValueError("词时间文件的顶层必须是对象或句子数组。")
    if not isinstance(raw_segments, list) or not raw_segments:
        raise ValueError("词时间文件里没有句子。需要 segments 数组。")

    sentences: list[SentenceCue] = []
    for number, item in enumerate(raw_segments, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"第 {number} 句不是对象。")
        sentences.append(_sentence_from_item(number, item))
    return Transcript(title.strip() or path.stem, audio, _stitch_sentence_ends(sentences))


def _transcript_from_subtitle(path: Path) -> Transcript:
    """SRT / VTT 练习稿：没有词时间，按词长把每句时长摊开。"""
    from core.subtitle import load_subtitle_file

    segments = load_subtitle_file(path)
    sentences = []
    for number, segment in enumerate(segments, start=1):
        text, translation = _split_bilingual(segment.text)
        if not text and not translation:
            continue
        words = estimate_words(text, segment.start, segment.end)
        sentences.append(SentenceCue(number, segment.start, segment.end, text, translation, words))
    if not sentences:
        raise ValueError("字幕文件里没有句子。")
    return Transcript(path.stem, None, _stitch_sentence_ends(sentences))


def _has_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def _split_bilingual(raw: str) -> tuple[str, str]:
    """字幕块里常常原文和译文各占一行：含中文的行算译文，其余按原文。"""
    original: list[str] = []
    translated: list[str] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        (translated if _has_cjk(line) else original).append(line)
    return " ".join(original), " ".join(translated)


def resolve_audio(transcript_path: Path, transcript: Transcript) -> Path | None:
    if transcript.audio:
        candidate = Path(transcript.audio)
        if not candidate.is_absolute():
            candidate = transcript_path.parent / candidate
        if candidate.is_file():
            return candidate
    stem = transcript_path.stem
    if stem.endswith(".words"):
        stem = stem[: -len(".words")]
    for suffix in PLAYABLE_AUDIO_SUFFIXES:
        candidate = transcript_path.with_name(stem + suffix)
        if candidate.is_file():
            return candidate
    return None


def click_seek(sentence: SentenceCue, word_index: int | None, origin: str) -> float:
    """origin 为 sentence 时从句首起播；为 word 时从该词起播，并向前让出一点辅音。"""
    if (
        origin == "word"
        and word_index is not None
        and 0 <= word_index < len(sentence.words)
    ):
        word = sentence.words[word_index]
        start = word.start - LEAD_IN_SEC
        return min(max(sentence.start, start), sentence.end)
    return sentence.start


def word_index_at(sentence: SentenceCue, seconds: float) -> int | None:
    if not sentence.words:
        return None
    for index, word in enumerate(sentence.words):
        if word.start - 0.03 <= seconds < word.end:
            return index
    last = None
    for index, word in enumerate(sentence.words):
        if word.start <= seconds + 0.03:
            last = index
    return last


def sentence_index_at(sentences: tuple[SentenceCue, ...] | list[SentenceCue], seconds: float) -> int:
    if not sentences:
        return -1
    for index, sentence in enumerate(sentences):
        if sentence.start <= seconds < sentence.end:
            return index
    for index, sentence in enumerate(sentences):
        if seconds < sentence.start:
            return max(0, index - 1)
    return len(sentences) - 1


def seek_settled(position: float, start: float, end: float, tolerance: float = 0.45) -> bool:
    """播放位置已经落到这句话里。MP3 的跳转会晚一拍，未落稳时不能当成播完。"""
    return start - tolerance <= position < end


def next_action(
    plays_completed: int,
    repeats: int,
    gap_sec: float,
    has_next: bool,
    lock_sentence: bool,
) -> str:
    """一句播完后的去向：replay、gap、advance、stop。repeats 小于 1 表示一直重播。"""
    if repeats < 1 or plays_completed < repeats:
        return "replay"
    if lock_sentence or not has_next:
        return "stop"
    if gap_sec > 0:
        return "gap"
    return "advance"


def estimate_words(text: str, start: float, end: float) -> tuple[WordCue, ...]:
    tokens = [token for token in text.split() if token.strip()]
    if not tokens:
        return ()
    weights = [max(1, sum(ch.isalnum() for ch in token)) for token in tokens]
    total = sum(weights) or 1
    span = max(0.0, end - start)
    cursor = start
    words: list[WordCue] = []
    for token, weight in zip(tokens, weights):
        duration = span * weight / total
        words.append(WordCue(token, cursor, cursor + duration))
        cursor += duration
    if words:
        last = words[-1]
        words[-1] = WordCue(last.text, last.start, end)
    return tuple(words)


def peak_level(pcm: bytes, sample_format: str, channels: int = 1) -> float:
    """返回 0 到 1 的峰值。没有采样时返回 0。"""
    channels = max(1, channels)
    values = _normalized_samples(pcm, sample_format)
    if not values:
        return 0.0
    # 多声道交错存储，峰值看所有采样。
    _ = channels
    return max(abs(value) for value in values)


def retimed_sentence(sentence: SentenceCue, start: float, end: float) -> SentenceCue:
    """把一句的起止时间改掉，词时间按新旧区间同比缩放。"""
    start = max(0.0, float(start))
    end = max(start + 0.05, float(end))
    words = _rescale_words(sentence, start, end)
    return SentenceCue(sentence.index, start, end, sentence.text, sentence.translation, words)


def apply_time_overrides(
    transcript: Transcript,
    overrides: dict[int, tuple[float, float]],
) -> Transcript:
    """套用本机改过的句子时间。改过结束时间的句子不再拉到下一句开头。"""
    if not overrides:
        return transcript
    locked_ends: set[int] = set()
    sentences: list[SentenceCue] = []
    for sentence in transcript.sentences:
        item = overrides.get(sentence.index)
        if item is None:
            sentences.append(sentence)
            continue
        start, end = item
        if end <= start:
            sentences.append(sentence)
            continue
        sentences.append(retimed_sentence(sentence, start, end))
        locked_ends.add(sentence.index)
    stitched: list[SentenceCue] = []
    for index, sentence in enumerate(sentences):
        if sentence.index in locked_ends or index + 1 >= len(sentences):
            stitched.append(sentence)
            continue
        next_start = sentences[index + 1].start
        end = next_start if next_start > sentence.start else sentence.end
        if abs(end - sentence.end) < 1e-6:
            stitched.append(sentence)
        else:
            stitched.append(retimed_sentence(sentence, sentence.start, end))
    return Transcript(transcript.title, transcript.audio, tuple(stitched))


def sentence_edit_window(start: float, end: float, audio_duration: float = 0.0) -> tuple[float, float]:
    """以当前句为中心，前后各加半倍句长，并夹在音频范围内。"""
    duration = max(0.05, end - start)
    pad = duration * 0.5
    win_start = max(0.0, start - pad)
    win_end = end + pad
    if audio_duration > 0:
        win_end = min(audio_duration, win_end)
        if win_end <= win_start:
            win_end = min(audio_duration, win_start + 0.05)
    return win_start, max(win_start + 0.05, win_end)


def _rescale_words(sentence: SentenceCue, start: float, end: float) -> tuple[WordCue, ...]:
    if not sentence.words:
        return estimate_words(sentence.text, start, end) if sentence.text else ()
    old_span = sentence.end - sentence.start
    new_span = end - start
    if old_span <= 1e-6:
        return estimate_words(sentence.text, start, end) if sentence.text else sentence.words
    words: list[WordCue] = []
    for word in sentence.words:
        left = start + (word.start - sentence.start) / old_span * new_span
        right = start + (word.end - sentence.start) / old_span * new_span
        words.append(WordCue(word.text, left, max(left, right)))
    if words:
        last = words[-1]
        words[-1] = WordCue(last.text, last.start, end)
    return tuple(words)


def _stitch_sentence_ends(sentences: list[SentenceCue]) -> tuple[SentenceCue, ...]:
    """上一句播到下一句开始。字幕结束时间偏早时，句尾的话还能播完。最后一句保持原结束时间。"""
    if len(sentences) < 2:
        return tuple(sentences)
    stitched: list[SentenceCue] = []
    for index, sentence in enumerate(sentences[:-1]):
        next_start = sentences[index + 1].start
        end = next_start if next_start > sentence.start else sentence.end
        stitched.append(
            SentenceCue(
                sentence.index,
                sentence.start,
                end,
                sentence.text,
                sentence.translation,
                sentence.words,
            )
        )
    stitched.append(sentences[-1])
    return tuple(stitched)


def _sentence_from_item(number: int, item: dict) -> SentenceCue:
    try:
        start = float(item["start"])
        end = float(item["end"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"第 {number} 句缺少有效的 start / end。") from exc
    if end < start:
        raise ValueError(f"第 {number} 句的结束时间早于开始时间。")
    text = str(item.get("text") or "").strip()
    translation = str(item.get("translation") or item.get("cn") or "").strip()
    words = _words_from_item(number, item.get("words"))
    if not words and text:
        words = estimate_words(text, start, end)
    return SentenceCue(number, start, end, text, translation, words)


def _words_from_item(number: int, raw) -> tuple[WordCue, ...]:
    if not raw:
        return ()
    if not isinstance(raw, list):
        raise ValueError(f"第 {number} 句的 words 必须是数组。")
    words: list[WordCue] = []
    for word in raw:
        if not isinstance(word, dict):
            raise ValueError(f"第 {number} 句里有无法识别的词。")
        text = str(word.get("text") or "").strip()
        if not text:
            continue
        try:
            start = float(word["start"])
            end = float(word.get("end", start))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"第 {number} 句的词「{text}」缺少时间。") from exc
        if end < start:
            end = start
        words.append(WordCue(text, start, end))
    return tuple(words)


def _normalized_samples(pcm: bytes, sample_format: str) -> list[float]:
    kind = sample_format.lower()
    if kind == "int16":
        usable = pcm[: len(pcm) - (len(pcm) % 2)]
        if not usable:
            return []
        samples = array.array("h")
        samples.frombytes(usable)
        return [sample / 32768.0 for sample in samples]
    if kind == "int32":
        count = len(pcm) // 4
        if count == 0:
            return []
        samples = struct.unpack("<" + "i" * count, pcm[: count * 4])
        return [sample / 2147483648.0 for sample in samples]
    if kind == "float":
        count = len(pcm) // 4
        if count == 0:
            return []
        samples = struct.unpack("<" + "f" * count, pcm[: count * 4])
        return [float(sample) for sample in samples]
    if kind == "uint8":
        return [(byte - 128) / 128.0 for byte in pcm]
    return []
