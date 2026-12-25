"""听力精听每条音频的最近播放时间：本地记录，按相对时间显示。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from core.app_paths import listening_cache_dir

PLAYBACK_FILE = "listening-playback.json"
SHANGHAI = "Asia/Shanghai"
MAX_AGE_DAYS = 100


def playback_path(root: Path | None = None) -> Path:
    return (root or listening_cache_dir()) / PLAYBACK_FILE


def load_playback(root: Path | None = None) -> dict[str, int]:
    """读取 {试题键: 最近播放毫秒时间戳}，按本地时区日期比较并忽略过期记录。"""
    path = playback_path(root)
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    rows = payload.get("played_at") if isinstance(payload, dict) else None
    if not isinstance(rows, dict):
        return {}
    now = datetime.now().astimezone()
    result: dict[str, int] = {}
    for key, value in rows.items():
        if not isinstance(key, str) or not key or not isinstance(value, (int, float)):
            continue
        stamp = int(value)
        if stamp > 0 and _within_limit(stamp, now):
            result[key] = stamp
    return result


def save_playback(records: dict[str, int], root: Path | None = None) -> None:
    """只保留三个月内的记录，原子写入。"""
    folder = root or listening_cache_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / PLAYBACK_FILE
    now = datetime.now().astimezone()
    kept = {key: int(stamp) for key, stamp in records.items() if _within_limit(int(stamp), now)}
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps({"version": 1, "played_at": kept}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def mark_played(key: str, root: Path | None = None, at_ms: int | None = None) -> None:
    records = load_playback(root)
    records[key] = int(at_ms if at_ms is not None else datetime.now().timestamp() * 1000)
    save_playback(records, root)


def test_key(collection: str, test_name: str) -> str:
    return f"{collection}/{test_name}"


def format_last_played(at_ms: int, now_ms: int | None = None) -> str:
    """今天显示几分钟/几小时前，昨天起显示 N 天前，超过一个月显示 N 月前。"""
    now = datetime.fromtimestamp(
        (int(now_ms) if now_ms is not None else datetime.now().timestamp() * 1000) / 1000
    ).astimezone()
    moment = datetime.fromtimestamp(int(at_ms) / 1000).astimezone()
    delta = now - moment
    if delta < timedelta(0):
        return ""
    minutes = int(delta.total_seconds() // 60)
    if minutes < 1:
        return "刚刚播放"
    today = now.date()
    played_day = moment.date()
    day_diff = (today - played_day).days
    if day_diff <= 0:
        if minutes < 60:
            return f"{minutes}分钟前播放"
        return f"{minutes // 60}小时前播放"
    months = _months_between(played_day, today)
    if months >= 1:
        return f"{months}月前播放"
    return f"{day_diff}天前播放"


def display_last_played(at_ms: int | None, now_ms: int | None = None) -> str:
    if at_ms is None:
        return ""
    return format_last_played(at_ms, now_ms)


def _within_limit(at_ms: int, now: datetime) -> bool:
    moment = datetime.fromtimestamp(int(at_ms) / 1000).astimezone()
    delta = now - moment
    return timedelta(0) <= delta <= timedelta(days=MAX_AGE_DAYS)


def _months_between(earlier, later) -> int:
    """按自然月计算已满月数：1 月 15 日 -> 2 月 14 日算 0 个月，到 2 月 15 日算 1 个月。"""
    months = (later.year - earlier.year) * 12 + (later.month - earlier.month)
    if later.day < earlier.day:
        months -= 1
    return max(0, months)
