"""逐句精听里用户改过的句子时间。默认只写本机；同步线上要另做密码确认。"""

from __future__ import annotations

import json
from pathlib import Path

from core.app_paths import listening_cache_dir
from core.listening import SentenceCue, Transcript, apply_time_overrides, load_transcript
from core.subtitle import load_subtitle_file, write_subtitle_file

TIMESTAMP_FILE = "listening-timestamps.json"
ONLINE_SAVE_PASSWORD = "123456"


def timestamps_path(root: Path | None = None) -> Path:
    return (root or listening_cache_dir()) / TIMESTAMP_FILE


def override_key(script: Path, root: Path | None = None) -> str:
    """云端缓存用 分类/试题名；其它练习稿用绝对路径。"""
    cache = (root or listening_cache_dir()).resolve()
    folder = script.resolve().parent
    try:
        relative = folder.relative_to(cache)
    except ValueError:
        return str(script.resolve())
    text = relative.as_posix().strip("/")
    return text or str(script.resolve())


def load_overrides(key: str, root: Path | None = None) -> dict[int, tuple[float, float]]:
    payload = _read_payload(root)
    tests = payload.get("tests")
    if not isinstance(tests, dict):
        return {}
    rows = tests.get(key)
    if not isinstance(rows, dict):
        return {}
    result: dict[int, tuple[float, float]] = {}
    for raw_index, item in rows.items():
        try:
            index = int(raw_index)
        except (TypeError, ValueError):
            continue
        parsed = _parse_span(item)
        if parsed is None or index < 1:
            continue
        result[index] = parsed
    return result


def save_override(
    key: str,
    index: int,
    start: float,
    end: float,
    root: Path | None = None,
) -> None:
    if not key or index < 1 or end <= start:
        raise ValueError("句子时间无效")
    payload = _read_payload(root)
    tests = payload.setdefault("tests", {})
    if not isinstance(tests, dict):
        tests = {}
        payload["tests"] = tests
    rows = tests.get(key)
    if not isinstance(rows, dict):
        rows = {}
        tests[key] = rows
    rows[str(index)] = {"start": round(float(start), 3), "end": round(float(end), 3)}
    synced = payload.get("synced")
    if not isinstance(synced, dict):
        synced = {}
        payload["synced"] = synced
    synced[key] = False
    _write_payload(payload, root)


def load_transcript_with_overrides(script: Path, root: Path | None = None) -> Transcript:
    transcript = load_transcript(script)
    overrides = load_overrides(override_key(script, root), root)
    return apply_time_overrides(transcript, overrides)


def password_allows_online_save(password: str) -> bool:
    return (password or "") == ONLINE_SAVE_PASSWORD


def has_overrides(script: Path, root: Path | None = None) -> bool:
    return bool(load_overrides(override_key(script, root), root))


def has_unsynced_overrides(script: Path, root: Path | None = None) -> bool:
    """本地改过时间，并且这些修改还没有同步到线上。"""
    key = override_key(script, root)
    if not load_overrides(key, root):
        return False
    synced = _read_payload(root).get("synced")
    return not (isinstance(synced, dict) and synced.get(key) is True)


def mark_overrides_synced(script: Path, root: Path | None = None) -> None:
    key = override_key(script, root)
    if not key:
        return
    payload = _read_payload(root)
    synced = payload.get("synced")
    if not isinstance(synced, dict):
        synced = {}
        payload["synced"] = synced
    synced[key] = True
    _write_payload(payload, root)


def write_transcript_times(script: Path, sentences: tuple[SentenceCue, ...]) -> None:
    """把当前句子起止时间写回练习稿，保留原文和译文。"""
    if not sentences:
        raise ValueError("没有可写回的句子时间")
    suffix = script.suffix.lower()
    if suffix in {".srt", ".vtt"}:
        _write_subtitle_times(script, sentences)
        return
    if suffix == ".json":
        _write_json_times(script, sentences)
        return
    raise ValueError("只能把时间写回 SRT / VTT / JSON 练习稿")


def _write_subtitle_times(script: Path, sentences: tuple[SentenceCue, ...]) -> None:
    segments = load_subtitle_file(script)
    by_index = {sentence.index: sentence for sentence in sentences}
    changed = False
    for number, segment in enumerate(segments, start=1):
        sentence = by_index.get(number)
        if sentence is None:
            continue
        if abs(segment.start - sentence.start) > 1e-4 or abs(segment.end - sentence.end) > 1e-4:
            segment.start = sentence.start
            segment.end = sentence.end
            changed = True
    if not changed:
        return
    fmt = "vtt" if script.suffix.lower() == ".vtt" else "srt"
    write_subtitle_file(segments, script, fmt)


def _write_json_times(script: Path, sentences: tuple[SentenceCue, ...]) -> None:
    data = json.loads(script.read_text(encoding="utf-8"))
    if isinstance(data, list):
        raw_segments = data
    elif isinstance(data, dict):
        raw_segments = data.get("segments", data.get("sentences"))
    else:
        raise ValueError("词时间文件的顶层必须是对象或句子数组。")
    if not isinstance(raw_segments, list):
        raise ValueError("词时间文件里没有句子。需要 segments 数组。")
    by_index = {sentence.index: sentence for sentence in sentences}
    for number, item in enumerate(raw_segments, start=1):
        if not isinstance(item, dict):
            continue
        sentence = by_index.get(number)
        if sentence is None:
            continue
        item["start"] = round(sentence.start, 3)
        item["end"] = round(sentence.end, 3)
        words = item.get("words")
        if isinstance(words, list) and sentence.words:
            for raw_word, word in zip(words, sentence.words):
                if isinstance(raw_word, dict):
                    raw_word["start"] = round(word.start, 3)
                    raw_word["end"] = round(word.end, 3)
    script.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _parse_span(item: object) -> tuple[float, float] | None:
    if not isinstance(item, dict):
        return None
    try:
        start = float(item["start"])
        end = float(item["end"])
    except (KeyError, TypeError, ValueError):
        return None
    if end <= start:
        return None
    return start, end


def _read_payload(root: Path | None = None) -> dict:
    path = timestamps_path(root)
    if not path.is_file():
        return {"version": 1, "tests": {}}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"version": 1, "tests": {}}
    if not isinstance(payload, dict):
        return {"version": 1, "tests": {}}
    payload.setdefault("version", 1)
    payload.setdefault("tests", {})
    payload.setdefault("synced", {})
    return payload


def _write_payload(payload: dict, root: Path | None = None) -> None:
    folder = root or listening_cache_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = timestamps_path(root)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
