"""转写练习稿：词时间拼接、音频引用，以及精听能读的 JSON。"""

from __future__ import annotations

import json
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core.audio import extract_audio
from core.config import AppConfig
from core.listening import click_seek, load_transcript
from core.subtitle import SubtitleSegment, segments_to_srt
from core.transcriber import (
    _capture_sentences,
    _dtw_label,
    _dtw_preset_name,
    practice_audio_reference,
    words_from_tokens,
    write_words_file,
)


class RawSegment:
    def __init__(self, t0: int, t1: int, text: str) -> None:
        self.t0 = t0
        self.t1 = t1
        self.text = text


class WordAssemblyTests(unittest.TestCase):
    def test_english_words_subwords_and_punctuation(self) -> None:
        words = words_from_tokens(
            [
                ("[_BEG_]", -1, -1),
                ("<|en|>", -1, -1),
                (" Great", 16, 65),
                (" Land", 65, 111),
                (" hotel", 111, 200),
                (".", 200, 220),
                (" How", 348, 380),
                (" play", 400, 440),
                ("ing", 440, 480),
                (" you?", 483, 511),
            ],
            0.0,
            0.0,
            5.116,
        )
        self.assertIsNotNone(words)
        assert words is not None
        self.assertEqual(
            [word["text"] for word in words],
            ["Great", "Land", "hotel.", "How", "playing", "you?"],
        )
        self.assertEqual(words[0]["start"], 0.16)
        self.assertEqual(words[0]["end"], 0.65)
        self.assertEqual(words[2]["text"], "hotel.")
        self.assertEqual(words[2]["end"], 2.2)
        self.assertEqual(words[-1]["start"], 4.83)
        for previous, word in zip(words, words[1:]):
            self.assertLessEqual(previous["end"], word["start"])
            self.assertGreaterEqual(word["start"], 0.0)
            self.assertLessEqual(word["end"], 5.116)

    def test_spaced_punctuation_sticks_to_the_previous_word(self) -> None:
        words = words_from_tokens(
            [(" Hello", 10, 40), (" !", 40, 55)],
            0.0,
            0.0,
            2.0,
        )
        self.assertEqual(words, [{"text": "Hello!", "start": 0.1, "end": 0.55}])

    def test_opening_punctuation_sticks_to_the_next_word(self) -> None:
        words = words_from_tokens(
            [('"', 0, 5), (" Hello", 10, 40)],
            0.0,
            0.0,
            2.0,
        )
        self.assertEqual(words, [{"text": '"Hello', "start": 0.1, "end": 0.4}])

    def test_cjk_tokens_keep_their_own_times(self) -> None:
        words = words_from_tokens(
            [("你", 10, 20), ("好", 20, 40), ("，", 40, 45), ("世界", 50, 80)],
            0.0,
            0.0,
            2.0,
        )
        self.assertEqual(
            words,
            [
                {"text": "你", "start": 0.1, "end": 0.2},
                {"text": "好，", "start": 0.2, "end": 0.45},
                {"text": "世界", "start": 0.5, "end": 0.8},
            ],
        )

    def test_invalid_token_time_drops_the_word_list(self) -> None:
        words = words_from_tokens(
            [(" Hello", 10, 20), (" there", -1, 30)],
            0.0,
            0.0,
            2.0,
        )
        self.assertIsNone(words)

    def test_overlapping_tokens_keep_the_later_start(self) -> None:
        words = words_from_tokens(
            [(" Hello", 10, 50), (" world", 30, 80)],
            0.0,
            0.0,
            2.0,
        )
        assert words is not None
        self.assertEqual(words[0], {"text": "Hello", "start": 0.1, "end": 0.3})
        self.assertEqual(words[1], {"text": "world", "start": 0.3, "end": 0.8})

    def test_identical_starts_shift_only_ten_milliseconds(self) -> None:
        words = words_from_tokens(
            [(" my", 1100, 1100), (" friends", 1100, 1130)],
            0.0,
            10.0,
            12.0,
        )
        assert words is not None
        self.assertEqual(words[0], {"text": "my", "start": 11.0, "end": 11.0})
        self.assertEqual(words[1]["start"], 11.01)
        self.assertGreater(words[1]["end"], words[1]["start"])

    def test_model_filename_selects_the_dtw_preset(self) -> None:
        self.assertEqual(_dtw_preset_name("win系统模型中等.bin"), "WHISPER_AHEADS_MEDIUM")
        self.assertEqual(_dtw_preset_name("win系统模型最小.bin"), "WHISPER_AHEADS_TINY")
        self.assertEqual(_dtw_preset_name("win系统模型最大.bin"), "WHISPER_AHEADS_LARGE_V3")
        self.assertEqual(_dtw_preset_name("ggml-large-v3-turbo.bin"), "WHISPER_AHEADS_LARGE_V3_TURBO")
        self.assertEqual(_dtw_preset_name("ggml-medium.en.bin"), "WHISPER_AHEADS_MEDIUM_EN")
        self.assertIsNone(_dtw_preset_name("custom.bin"))
        self.assertEqual(_dtw_label("win系统模型中等.bin"), "DTW，中等模型")

    def test_region_offset_is_added_before_clamping(self) -> None:
        raw = [RawSegment(0, 100, " Hello"), RawSegment(0, 10, "   ")]
        tokens = [("[_TT_0]", -1, -1), (" Hello", 10, 40)]
        with patch("core.transcriber.read_segment_tokens", return_value=tokens):
            segments, sentences = _capture_sentences(
                SimpleNamespace(_ctx=object()),
                raw,
                5.0,
            )
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0].text, "Hello")
        self.assertAlmostEqual(segments[0].start, 5.0)
        sentence = sentences[0]
        self.assertEqual(sentence["text"], "Hello")
        self.assertNotIn("translation", sentence)
        self.assertEqual(sentence["words"], [{"text": "Hello", "start": 5.1, "end": 5.4}])
        word = sentence["words"][0]
        self.assertLessEqual(sentence["start"], word["start"])
        self.assertLessEqual(word["end"], sentence["end"])


def _write_pcm_wav(path: Path, rate: int) -> None:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"\x00\x00" * rate)


class PracticeFileTests(unittest.TestCase):
    def test_ready_wav_is_transcribed_in_place(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            media = root / "talk.wav"
            _write_pcm_wav(media, 16000)
            extracted = extract_audio(media, root / "work")
            self.assertEqual(extracted, media)
            self.assertFalse((root / "work" / "talk.wav").exists())
    def test_words_path_matches_subtitle_stem(self) -> None:
        config = AppConfig()
        config.language = "en"
        config.output_format = "vtt"
        media = Path("D:/media/对话.mp4")
        self.assertEqual(config.build_output_path(media).name, "对话_英文.vtt")
        self.assertEqual(config.build_words_output_path(media).name, "对话_英文.words.json")
        self.assertEqual(
            config.build_words_output_path(media).parent,
            config.build_output_path(media).parent,
        )

    def test_playable_audio_is_referenced_not_copied(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            media = root / "talk.mp3"
            media.write_bytes(b"mp3")
            extracted = root / "temp" / "talk.wav"
            extracted.parent.mkdir()
            extracted.write_bytes(b"temp-wav")
            words = root / "out" / "talk_英文.words.json"
            words.parent.mkdir()
            ref = practice_audio_reference(media, extracted, words)
            self.assertEqual(ref, "../talk.mp3")
            self.assertFalse((words.parent / "talk_英文.wav").exists())
            self.assertEqual(extracted.read_bytes(), b"temp-wav")

    def test_wav_source_keeps_its_own_name(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            media = root / "talk.wav"
            media.write_bytes(b"original")
            extracted = root / "extracted.wav"
            extracted.write_bytes(b"extracted")
            words = root / "talk_英文.words.json"
            ref = practice_audio_reference(media, extracted, words)
            self.assertEqual(ref, "talk.wav")
            self.assertFalse((root / "talk_英文.wav").exists())

    def test_video_source_copies_a_wav_beside_the_draft(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            media = root / "talk.mp4"
            media.write_bytes(b"mp4")
            extracted = root / "work" / "talk.wav"
            extracted.parent.mkdir()
            extracted.write_bytes(b"RIFF-audio")
            words = root / "talk_英文.words.json"
            ref = practice_audio_reference(media, extracted, words)
            copied = root / "talk_英文.wav"
            self.assertEqual(ref, "talk_英文.wav")
            self.assertEqual(copied.read_bytes(), b"RIFF-audio")
            self.assertTrue(extracted.is_file())

    def test_written_draft_opens_in_the_listening_loader(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            audio = root / "talk.wav"
            audio.write_bytes(b"RIFF")
            sentences = [
                {
                    "start": 1.0,
                    "end": 2.0,
                    "text": "How are you?",
                    "words": [
                        {"text": "How", "start": 1.0, "end": 1.3},
                        {"text": "are", "start": 1.3, "end": 1.6},
                        {"text": "you?", "start": 1.6, "end": 2.0},
                    ],
                }
            ]
            path = write_words_file(root / "talk_英文.words.json", "talk", "talk.wav", sentences)
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(list(payload), ["title", "audio", "segments"])
            self.assertNotIn("translation", payload["segments"][0])
            transcript = load_transcript(path)
            self.assertEqual(transcript.audio, "talk.wav")
            sentence = transcript.sentences[0]
            self.assertEqual(click_seek(sentence, 2, "word"), 1.54)
            self.assertEqual(click_seek(sentence, 2, "sentence"), 1.0)
            srt = segments_to_srt([SubtitleSegment(1, 1.0, 2.0, "How are you?")])
            self.assertNotIn("words", srt)
            self.assertIn("How are you?", srt)
