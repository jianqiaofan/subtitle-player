"""wav2vec 强制对齐里不需要加载模型的部分。"""

from __future__ import annotations

import unittest

import torch

from core.forced_align import (
    display_words,
    normalize_roman,
    romanize_word,
    viterbi_token_frames,
    word_times_from_frames,
)


class AlignTextTests(unittest.TestCase):
    def test_existing_words_keep_punctuation(self) -> None:
        sentence = {
            "text": "How can I help you?",
            "words": [
                {"text": "How", "start": 0, "end": 0.2},
                {"text": "you?", "start": 0.4, "end": 0.6},
            ],
        }
        self.assertEqual(display_words(sentence), ["How", "you?"])

    def test_chinese_without_words_splits_into_characters(self) -> None:
        self.assertEqual(display_words({"text": "你好", "start": 0, "end": 1}), ["你", "好"])

    def test_romanize_english_and_chinese(self) -> None:
        self.assertEqual(normalize_roman("You?"), "you")
        self.assertEqual(romanize_word("you?", "en"), "you")
        self.assertEqual(romanize_word("你好", "zh"), "nihao")


class ViterbiTests(unittest.TestCase):
    def test_tokens_land_on_their_peaks(self) -> None:
        emission = torch.full((5, 3), -20.0)
        emission[0, 0] = 0
        emission[1, 1] = 0
        emission[2, 0] = 0
        emission[3, 2] = 0
        emission[4, 0] = 0
        frames = viterbi_token_frames(emission, [1, 2], blank_id=0)
        self.assertEqual(frames, [1, 3])

    def test_word_times_follow_character_frames(self) -> None:
        words = word_times_from_frames(
            ["How", "you?"],
            [(0, 3), (3, 6)],
            [2, 3, 4, 10, 11, 12],
            frame_sec=0.02,
            offset_sec=1.0,
            sentence_start=1.0,
            sentence_end=2.0,
        )
        assert words is not None
        self.assertEqual(words[0]["text"], "How")
        self.assertAlmostEqual(words[0]["start"], 1.04)
        self.assertAlmostEqual(words[1]["start"], 1.2)
        self.assertLessEqual(words[0]["end"], words[1]["start"])
        self.assertLessEqual(words[1]["end"], 2.0)
