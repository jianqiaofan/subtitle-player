"""听力精听最近播放时间的记录与显示。"""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from core.listening_playback import (
    display_last_played,
    format_last_played,
    load_playback,
    mark_played,
    save_playback,
    test_key,
)


def _ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


class FormatLastPlayedTests(unittest.TestCase):
    def test_today_minutes_and_hours(self) -> None:
        now = datetime(2026, 12, 24, 22, 0, 0).astimezone()
        self.assertEqual(format_last_played(_ms(now - timedelta(minutes=5)), _ms(now)), "5分钟前播放")
        self.assertEqual(format_last_played(_ms(now - timedelta(hours=3)), _ms(now)), "3小时前播放")
        self.assertEqual(format_last_played(_ms(now), _ms(now)), "刚刚播放")

    def test_past_days(self) -> None:
        now = datetime(2026, 12, 24, 22, 0, 0).astimezone()
        self.assertEqual(format_last_played(_ms(now - timedelta(days=1)), _ms(now)), "1天前播放")
        self.assertEqual(format_last_played(_ms(now - timedelta(days=2)), _ms(now)), "2天前播放")

    def test_months_and_limit(self) -> None:
        now = datetime(2026, 12, 24, 22, 0, 0).astimezone()
        self.assertEqual(format_last_played(_ms(datetime(2026, 11, 20, 10, 0, 0).astimezone()), _ms(now)), "1月前播放")
        self.assertEqual(format_last_played(_ms(datetime(2026, 10, 20, 10, 0, 0).astimezone()), _ms(now)), "2月前播放")
        self.assertEqual(format_last_played(_ms(datetime(2026, 9, 20, 10, 0, 0).astimezone()), _ms(now)), "3月前播放")
        self.assertEqual(format_last_played(_ms(datetime(2026, 9, 1, 10, 0, 0).astimezone()), _ms(now)), "3月前播放")
        self.assertEqual(display_last_played(None), "")


class PlaybackStorageTests(unittest.TestCase):
    def test_mark_played_and_prune_old_records(self) -> None:
        with TemporaryDirectory() as folder:
            root = Path(folder)
            now = datetime.now().astimezone()
            key = test_key("雅思机经听力 Part3", "Absence of workplace")
            mark_played(key, root, _ms(now - timedelta(minutes=10)))
            save_playback(
                {
                    key: _ms(now - timedelta(minutes=10)),
                    "old/test": _ms(now - timedelta(days=120)),
                },
                root,
            )
            records = load_playback(root)
            self.assertIn(key, records)
            self.assertNotIn("old/test", records)
            self.assertEqual(records[key], _ms(now - timedelta(minutes=10)))


if __name__ == "__main__":
    unittest.main()
