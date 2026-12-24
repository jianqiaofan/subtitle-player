"""逐句精听波形：按采样 min/max 画真实振幅，静音处接近中线。"""

from __future__ import annotations

import unittest

import numpy as np

from gui.listening.waveform import sentence_envelope, track_peak


class SentenceEnvelopeTests(unittest.TestCase):
    def test_minmax_follows_sample_amplitude(self) -> None:
        rate = 16000
        samples = np.zeros(rate, dtype=np.float32)
        samples[4000:8000] = 0.4
        samples[4000:8000:2] = -0.25
        mins, maxs = sentence_envelope(samples, rate, 0.0, 1.0, columns=16)
        self.assertEqual(mins.size, 16)
        self.assertEqual(maxs.size, 16)
        loud = 6
        silent = 12
        self.assertGreater(float(maxs[loud]), 0.8)
        self.assertLess(float(mins[loud]), -0.4)
        self.assertLess(max(abs(float(mins[silent])), abs(float(maxs[silent]))), 0.05)

    def test_quiet_passage_stays_smaller_than_loud_passage(self) -> None:
        rate = 16000
        samples = np.zeros(rate * 2, dtype=np.float32)
        samples[0:rate] = 0.15
        samples[rate:] = 0.6
        mins, maxs = sentence_envelope(samples, rate, 0.0, 2.0, columns=20)
        quiet = float(np.max(np.abs(np.concatenate([mins[:8], maxs[:8]]))))
        loud = float(np.max(np.abs(np.concatenate([mins[12:], maxs[12:]]))))
        self.assertGreater(loud, quiet * 2)
        self.assertAlmostEqual(track_peak(samples), 0.6, places=5)

    def test_empty_audio_returns_no_columns(self) -> None:
        mins, maxs = sentence_envelope(None, 16000, 0.0, 1.0, columns=16)
        self.assertEqual(mins.size, 0)
        self.assertEqual(maxs.size, 0)


if __name__ == "__main__":
    unittest.main()
