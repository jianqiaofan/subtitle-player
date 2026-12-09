"""停录后的选区删除和回滚。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np

from core.capture_edit import (
    EditError,
    TakeEditor,
    map_frame_after_removal,
    map_frame_after_restore,
    read_float_wav,
    write_float_wav,
)


class TakeEditTests(unittest.TestCase):
    def _tone(self) -> TakeEditor:
        frames = np.arange(10, dtype=np.float32).reshape(-1, 1)
        stereo = np.concatenate((frames, frames + 100), axis=1)
        return TakeEditor(stereo, 10)

    def test_remove_middle_closes_the_gap(self) -> None:
        editor = self._tone()
        editor.remove(3, 6)
        self.assertEqual(editor.frames, 7)
        self.assertTrue(np.array_equal(editor.samples[:, 0], np.array([0, 1, 2, 6, 7, 8, 9], dtype=np.float32)))
        self.assertTrue(np.array_equal(editor.samples[:, 1], np.array([100, 101, 102, 106, 107, 108, 109], dtype=np.float32)))

    def test_each_removal_can_be_undone_in_order(self) -> None:
        editor = self._tone()
        original = editor.samples.copy()
        editor.remove(0, 2)
        editor.remove(1, 3)
        self.assertEqual(editor.undo()[0], 1)
        self.assertEqual(editor.undo()[0], 0)
        self.assertTrue(np.array_equal(editor.samples, original))
        self.assertFalse(editor.can_undo())
        self.assertTrue(editor.can_redo())
        editor.redo()
        editor.redo()
        self.assertFalse(editor.can_redo())
        self.assertEqual(editor.frames, 6)

    def test_a_new_cut_drops_redo(self) -> None:
        editor = self._tone()
        editor.remove(0, 2)
        editor.undo()
        editor.remove(4, 6)
        self.assertFalse(editor.can_redo())

    def test_refuse_deleting_the_whole_take(self) -> None:
        editor = self._tone()
        with self.assertRaises(EditError):
            editor.remove(0, editor.frames)
        self.assertEqual(editor.frames, 10)
        self.assertFalse(editor.can_undo())

    def test_playhead_follows_the_cut(self) -> None:
        self.assertEqual(map_frame_after_removal(8, 3, 3), 5)
        self.assertEqual(map_frame_after_removal(4, 3, 3), 3)
        self.assertEqual(map_frame_after_removal(2, 3, 3), 2)
        self.assertEqual(map_frame_after_restore(5, 3, 3), 8)
        self.assertEqual(map_frame_after_restore(2, 3, 3), 2)

    def test_wav_roundtrip_keeps_samples(self) -> None:
        editor = self._tone()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "take.wav"
            write_float_wav(path, editor.samples, editor.sample_rate)
            samples, rate = read_float_wav(path)
        self.assertEqual(rate, 10)
        self.assertTrue(np.allclose(samples, editor.samples))


if __name__ == "__main__":
    unittest.main()
