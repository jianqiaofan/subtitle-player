"""保存格式的体积估算和声道混合。"""

from __future__ import annotations

import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

from core.audio_export import estimate_bytes, export_take, render_for_export


class ExportEstimateTests(unittest.TestCase):
    def test_mono_and_16bit_each_cut_wav_in_half(self) -> None:
        stereo32 = estimate_bytes(240, 2, "wav32")
        mono32 = estimate_bytes(240, 1, "wav32")
        stereo16 = estimate_bytes(240, 2, "wav16")
        self.assertAlmostEqual(mono32, stereo32 / 2, delta=stereo32 * 0.01)
        self.assertAlmostEqual(stereo16, stereo32 / 2, delta=stereo32 * 0.01)
        self.assertAlmostEqual(estimate_bytes(240, 1, "wav16"), stereo32 / 4, delta=stereo32 * 0.01)

    def test_compressed_sizes_follow_the_channel_choice(self) -> None:
        self.assertLess(estimate_bytes(240, 2, "flac"), estimate_bytes(240, 2, "wav16"))
        self.assertAlmostEqual(estimate_bytes(240, 1, "mp3") * 2, estimate_bytes(240, 2, "mp3"), delta=4)

    def test_render_mixes_to_mono_at_48k(self) -> None:
        stereo = np.array([[1.0, -1.0], [1.0, 1.0]], dtype=np.float32)
        mixed = render_for_export(stereo, 24000, 1)
        self.assertEqual(mixed.shape[1], 1)
        self.assertEqual(mixed.shape[0], 4)
        self.assertAlmostEqual(float(mixed[0, 0]), 0.0, places=4)

    def test_pcm16_wav_uses_one_channel(self) -> None:
        samples = np.linspace(-1, 1, 480, dtype=np.float32).reshape(-1, 1)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "mono.wav"
            export_take(path, samples, 48000, 1, "wav16")
            with wave.open(str(path), "rb") as handle:
                self.assertEqual(handle.getnchannels(), 1)
                self.assertEqual(handle.getsampwidth(), 2)
                self.assertEqual(handle.getframerate(), 48000)
                self.assertEqual(handle.getnframes(), 480)


if __name__ == "__main__":
    unittest.main()
