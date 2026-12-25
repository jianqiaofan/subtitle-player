"""本机句子时间覆盖：窗口范围、套用后的起止、以及重新打开仍然有效。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from core.listening import apply_time_overrides, load_transcript, sentence_edit_window
from core.listening_timestamps import (
    has_unsynced_overrides,
    load_overrides,
    load_transcript_with_overrides,
    mark_overrides_synced,
    override_key,
    password_allows_online_save,
    save_override,
    write_transcript_times,
)


def _script(folder: Path) -> Path:
    path = folder / "lesson.words.json"
    path.write_text(
        json.dumps(
            {
                "title": "Test",
                "segments": [
                    {"start": 1.0, "end": 3.0, "text": "First sentence."},
                    {"start": 4.0, "end": 6.0, "text": "Second sentence."},
                    {"start": 7.0, "end": 9.0, "text": "Third sentence."},
                ],
            }
        ),
        encoding="utf-8",
    )
    return path


class EditWindowTests(unittest.TestCase):
    def test_adds_half_duration_on_each_side(self) -> None:
        start, end = sentence_edit_window(10.0, 14.0, audio_duration=40.0)
        self.assertAlmostEqual(start, 8.0)
        self.assertAlmostEqual(end, 16.0)

    def test_clamps_to_audio_bounds(self) -> None:
        start, end = sentence_edit_window(0.4, 2.4, audio_duration=3.0)
        self.assertAlmostEqual(start, 0.0)
        self.assertAlmostEqual(end, 3.0)


class OverrideApplyTests(unittest.TestCase):
    def test_saved_end_is_kept_instead_of_next_start(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            transcript = load_transcript(_script(Path(folder)))
        self.assertEqual(transcript.sentences[0].end, 4.0)
        updated = apply_time_overrides(transcript, {1: (0.8, 3.6)})
        first, second = updated.sentences[0], updated.sentences[1]
        self.assertAlmostEqual(first.start, 0.8)
        self.assertAlmostEqual(first.end, 3.6)
        self.assertAlmostEqual(second.start, 4.0)

    def test_next_start_override_moves_previous_stitched_end(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            transcript = load_transcript(_script(Path(folder)))
        updated = apply_time_overrides(transcript, {2: (3.5, 6.2)})
        self.assertAlmostEqual(updated.sentences[0].end, 3.5)
        self.assertAlmostEqual(updated.sentences[1].start, 3.5)
        self.assertAlmostEqual(updated.sentences[1].end, 6.2)


class OverrideStoreTests(unittest.TestCase):
    def test_roundtrip_and_reload(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            script = _script(root)
            key = override_key(script, root)
            save_override(key, 1, 0.75, 3.25, root)
            self.assertEqual(load_overrides(key, root)[1], (0.75, 3.25))
            transcript = load_transcript_with_overrides(script, root)
        self.assertAlmostEqual(transcript.sentences[0].start, 0.75)
        self.assertAlmostEqual(transcript.sentences[0].end, 3.25)

    def test_unsynced_until_marked_and_new_edit_shows_again(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            script = _script(root)
            key = override_key(script, root)
            self.assertFalse(has_unsynced_overrides(script, root))
            save_override(key, 1, 0.75, 3.25, root)
            self.assertTrue(has_unsynced_overrides(script, root))
            mark_overrides_synced(script, root)
            self.assertFalse(has_unsynced_overrides(script, root))
            self.assertEqual(load_overrides(key, root)[1], (0.75, 3.25))
            save_override(key, 2, 3.8, 6.1, root)
            self.assertTrue(has_unsynced_overrides(script, root))


class OnlineSaveTests(unittest.TestCase):
    def test_only_exact_password_allows_online_save(self) -> None:
        self.assertTrue(password_allows_online_save("123456"))
        self.assertFalse(password_allows_online_save("123456 "))
        self.assertFalse(password_allows_online_save(""))
        self.assertFalse(password_allows_online_save("654321"))

    def test_write_srt_keeps_bilingual_text(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "lesson.srt"
            path.write_text(
                "1\n00:00:01,000 --> 00:00:03,000\nHello there.\n你好。\n\n"
                "2\n00:00:04,000 --> 00:00:06,000\nNext line.\n下一句。\n",
                encoding="utf-8",
            )
            transcript = load_transcript_with_overrides(path, Path(folder))
            sentences = list(transcript.sentences)
            first = sentences[0]
            sentences[0] = type(first)(
                first.index, 0.8, 3.4, first.text, first.translation, first.words
            )
            write_transcript_times(path, tuple(sentences))
            text = path.read_text(encoding="utf-8")
        self.assertIn("00:00:00,800 --> 00:00:03,400", text)
        self.assertIn("Hello there.", text)
        self.assertIn("你好。", text)
        self.assertIn("Next line.", text)


if __name__ == "__main__":
    unittest.main()
