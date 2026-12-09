"""缩放锚点、刻度和峰值金字塔。"""

from __future__ import annotations

import unittest

import numpy as np

from core.audio_document import ViewState, choose_tick, format_tick, viewport_pixels
from core.audio_peaks import PeakPyramid


class ViewMathTests(unittest.TestCase):
    def test_zoom_keeps_the_anchor_under_the_cursor(self) -> None:
        view = ViewState(start=10.0, px_per_sec=100.0)
        view.zoom(50, 2.0, width=1000, duration=100, min_pps=1, max_pps=10000)
        self.assertAlmostEqual(view.time_at(50), 10.5, places=5)
        self.assertAlmostEqual(view.px_per_sec, 200.0)

    def test_fit_shows_the_whole_file(self) -> None:
        view = ViewState()
        view.fit(500, 10)
        self.assertAlmostEqual(view.start, 0.0)
        self.assertAlmostEqual(view.visible(500), 10.0)

    def test_ticks_get_finer_when_zoomed_in(self) -> None:
        coarse = choose_tick(20)
        fine = choose_tick(2000)
        self.assertGreater(coarse, fine)
        self.assertIn(".", format_tick(1.25, 0.01))
        self.assertEqual(format_tick(65, 1), "1:05")

    def test_minimap_viewport_tracks_the_view(self) -> None:
        left, right = viewport_pixels(2.5, 2.5, 10, 100)
        self.assertAlmostEqual(left, 25)
        self.assertAlmostEqual(right, 50)


class PeakTests(unittest.TestCase):
    def test_pyramid_preserves_the_loudest_sample(self) -> None:
        samples = np.zeros((800, 1), dtype=np.float32)
        samples[250, 0] = 0.8
        samples[700, 0] = -0.5
        pyramid = PeakPyramid.build(samples)
        mins, maxs, _rms = pyramid.columns(samples, 0, 800, 8)
        self.assertAlmostEqual(float(maxs.max()), 0.8, places=4)
        self.assertAlmostEqual(float(mins.min()), -0.5, places=4)


class MarkerTests(unittest.TestCase):
    def test_markers_slide_closed_and_back(self) -> None:
        from core.audio_document import Marker, shift_markers, unshift_markers

        markers = [Marker("前", 0.2), Marker("中", 0.5), Marker("后", 1.4)]
        shifted = shift_markers(markers, 0.4, 0.6)
        self.assertEqual([item.name for item in shifted], ["前", "后"])
        self.assertAlmostEqual(shifted[1].time, 0.8)
        restored = unshift_markers(shifted, 0.4, 0.6)
        self.assertEqual([(item.name, round(item.time, 5)) for item in restored], [("前", 0.2), ("后", 1.4)])


if __name__ == "__main__":
    unittest.main()
