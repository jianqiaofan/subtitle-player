"""听力精听的练习稿、点词时间和一句播完后的去向。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from core.listening import (
    click_seek,
    estimate_words,
    load_transcript,
    next_action,
    peak_level,
    resolve_audio,
    seek_settled,
    sentence_index_at,
    word_index_at,
)


def _script(folder: Path, segments: list[dict], **extra) -> Path:
    payload = {"title": "Test", "segments": segments, **extra}
    path = folder / "lesson.words.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


class LoadTranscriptTests(unittest.TestCase):
    def test_words_and_translation(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = _script(
                Path(folder),
                [
                    {
                        "start": 1.0,
                        "end": 2.5,
                        "text": "Do you have any vacancies?",
                        "translation": "请问你们有空房吗？",
                        "words": [
                            {"text": "Do", "start": 1.0, "end": 1.2},
                            {"text": "you", "start": 1.2, "end": 1.4},
                        ],
                    }
                ],
            )
            transcript = load_transcript(path)
        self.assertEqual(transcript.title, "Test")
        sentence = transcript.sentences[0]
        self.assertEqual(sentence.translation, "请问你们有空房吗？")
        self.assertEqual(sentence.words[1].text, "you")
        self.assertEqual(sentence.index, 1)

    def test_missing_words_are_estimated(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = _script(
                Path(folder),
                [{"start": 0.0, "end": 2.0, "text": "How are you"}],
            )
            transcript = load_transcript(path)
        words = transcript.sentences[0].words
        self.assertEqual([word.text for word in words], ["How", "are", "you"])
        self.assertAlmostEqual(words[0].start, 0.0)
        self.assertAlmostEqual(words[-1].end, 2.0)

    def test_rejects_empty_file(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "empty.json"
            path.write_text("{}", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_transcript(path)

    def test_audio_beside_script(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            audio = root / "lesson.wav"
            audio.write_bytes(b"RIFF")
            path = _script(root, [{"start": 0, "end": 1, "text": "Hi"}], audio="lesson.wav")
            transcript = load_transcript(path)
            self.assertEqual(resolve_audio(path, transcript), audio)

    def test_sentence_end_follows_next_start(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = _script(
                Path(folder),
                [
                    {"start": 0.11, "end": 14.62, "text": "Good morning."},
                    {"start": 16.43, "end": 27.57, "text": "We would begin."},
                    {"start": 27.82, "end": 35.12, "text": "It was named."},
                ],
            )
            transcript = load_transcript(path)
        first, second, last = transcript.sentences
        self.assertEqual(first.end, 16.43)
        self.assertEqual(second.end, 27.82)
        self.assertEqual(last.end, 35.12)
        self.assertEqual(first.start, 0.11)
        self.assertEqual(second.start, 16.43)

    def test_srt_sentence_end_follows_next_start(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "lesson.srt"
            path.write_text(
                "1\n00:00:00,110 --> 00:00:14,620\nGood morning.\n\n"
                "2\n00:00:16,430 --> 00:00:27,570\nWe would begin.\n",
                encoding="utf-8",
            )
            transcript = load_transcript(path)
        self.assertEqual(transcript.sentences[0].end, 16.43)
        self.assertEqual(transcript.sentences[1].end, 27.57)


class SeekTests(unittest.TestCase):
    def test_sentence_origin_ignores_the_word(self) -> None:
        words = estimate_words("Do you have any vacancies", 10.0, 14.0)
        sentence_start = 10.0
        from core.listening import SentenceCue

        sentence = SentenceCue(1, sentence_start, 14.0, "Do you have any vacancies", "", words)
        self.assertEqual(click_seek(sentence, 3, "sentence"), 10.0)

    def test_word_origin_starts_just_before_the_word(self) -> None:
        from core.listening import SentenceCue, WordCue

        words = (
            WordCue("Do", 10.0, 10.3),
            WordCue("you", 10.4, 10.7),
            WordCue("have", 12.0, 12.4),
        )
        sentence = SentenceCue(1, 10.0, 13.0, "Do you have", "", words)
        self.assertAlmostEqual(click_seek(sentence, 2, "word"), 11.94)
        self.assertEqual(click_seek(sentence, 0, "word"), 10.0)

    def test_word_index_follows_playback(self) -> None:
        from core.listening import SentenceCue, WordCue

        sentence = SentenceCue(
            1,
            0.0,
            3.0,
            "Do you",
            "",
            (WordCue("Do", 0.2, 0.6), WordCue("you", 0.8, 1.2)),
        )
        self.assertEqual(word_index_at(sentence, 0.3), 0)
        self.assertEqual(word_index_at(sentence, 1.0), 1)
        self.assertEqual(sentence_index_at((sentence,), 1.0), 0)


class SeekSettleTests(unittest.TestCase):
    def test_mp3_position_still_at_zero_is_not_the_end(self) -> None:
        self.assertFalse(seek_settled(0.0, 2.0, 4.0))
        self.assertTrue(seek_settled(2.1, 2.0, 4.0))
        self.assertTrue(seek_settled(0.0, 0.0, 2.0))


class PlaybackDecisionTests(unittest.TestCase):
    def test_repeat_then_advance(self) -> None:
        self.assertEqual(next_action(1, 2, 0, True, False), "replay")
        self.assertEqual(next_action(2, 2, 0, True, False), "advance")

    def test_gap_before_the_next_sentence(self) -> None:
        self.assertEqual(next_action(1, 1, 2, True, False), "gap")

    def test_shadow_stays_on_the_sentence(self) -> None:
        self.assertEqual(next_action(1, 1, 2, True, True), "stop")
        self.assertEqual(next_action(1, 1, 0, False, False), "stop")

    def test_continuous_keeps_replaying(self) -> None:
        self.assertEqual(next_action(1, 0, 0, True, True), "replay")
        self.assertEqual(next_action(8, 0, 0, True, False), "replay")


class AskAiMessageTests(unittest.TestCase):
    def test_selected_phrase_includes_sentence_and_prompt(self) -> None:
        from core.ask_ai import LISTENING_SYSTEM_PROMPT, build_ask_messages

        messages = build_ask_messages(
            "buggy ride",
            "We would begin from Jackson Town.",
            "这是什么意思？",
            system_prompt=LISTENING_SYSTEM_PROMPT,
        )
        self.assertEqual(messages[0]["role"], "system")
        self.assertIn("听力学习助手", messages[0]["content"])
        self.assertIn("buggy ride", messages[1]["content"])
        self.assertIn("Jackson Town", messages[1]["content"])
        self.assertIn("这是什么意思？", messages[1]["content"])

    def test_off_peak_flash_cost_uses_cache_tokens(self) -> None:
        from datetime import datetime, timezone

        from core.ai_notes import estimate_deepseek_cost

        cost, text = estimate_deepseek_cost(
            "deepseek-v4-flash",
            {
                "prompt_tokens": 1000,
                "completion_tokens": 500,
                "prompt_cache_hit_tokens": 200,
                "prompt_cache_miss_tokens": 800,
            },
            datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc),
        )
        expected = (200 * 0.02 + 800 * 1.0 + 500 * 4.0) / 1_000_000
        self.assertAlmostEqual(cost, expected)
        self.assertIn("空闲价", text)
        self.assertIn("元", text)


class AnswersHtmlTests(unittest.TestCase):
    def test_prefers_html_named_after_the_folder(self) -> None:
        from core.listening_library import ListeningTest, find_answers_html

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "notes.html").write_text("<html></html>", encoding="utf-8")
            named = root / "Hampshire tour.html"
            named.write_text("<html>Hampshire tour</html>", encoding="utf-8")
            self.assertEqual(find_answers_html(root, "Hampshire tour"), named)
            self.assertEqual(ListeningTest("Hampshire tour", root).html(), named)

    def test_missing_html_returns_none(self) -> None:
        from core.listening_library import find_answers_html

        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(find_answers_html(Path(folder), "Hampshire tour"))


class VoiceLevelTests(unittest.TestCase):
    def test_silence_and_a_loud_sample(self) -> None:
        import array

        quiet = array.array("h", [0] * 160)
        loud = array.array("h", [8000, -8000] * 80)
        self.assertLess(peak_level(quiet.tobytes(), "int16"), 0.01)
        self.assertGreater(peak_level(loud.tobytes(), "int16"), 0.2)


if __name__ == "__main__":
    unittest.main()
