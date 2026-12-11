"""内录 WAV 头和峰值计算。不打开真实播放设备。"""

from __future__ import annotations

import array
import struct
import tempfile
import unittest
from pathlib import Path

from core.loopback_capture import FloatWavWriter, pcm_float_peak, peak_to_db


class FloatWavTests(unittest.TestCase):
    def test_header_is_ieee_float(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "take.wav"
            writer = FloatWavWriter(path, 2, 48000)
            payload = array.array("f", [0.0, 0.25, -0.5, 0.75]).tobytes()
            writer.write(payload)
            writer.close()
            data = path.read_bytes()

        self.assertEqual(data[:4], b"RIFF")
        self.assertEqual(data[8:12], b"WAVE")
        audio_format, channels, rate, _byte_rate, _block, bits = struct.unpack_from("<HHIIHH", data, 20)
        self.assertEqual(audio_format, 3)
        self.assertEqual(channels, 2)
        self.assertEqual(rate, 48000)
        self.assertEqual(bits, 32)
        self.assertEqual(data[36:40], b"data")
        self.assertEqual(struct.unpack_from("<I", data, 40)[0], len(payload))
        self.assertEqual(data[44:], payload)

    def test_peak_uses_the_loudest_sample(self) -> None:
        payload = array.array("f", [0.1, -0.8, 0.2]).tobytes()
        self.assertAlmostEqual(pcm_float_peak(payload), 0.8)
        self.assertLess(peak_to_db(0.0), -90)
        self.assertAlmostEqual(peak_to_db(1.0), 0.0)

    def test_process_loopback_struct_layout(self) -> None:
        import ctypes
        import sys

        from core.process_loopback import AUDIOCLIENT_ACTIVATION_PARAMS, PROPVARIANT

        if sys.platform != "win32":
            self.skipTest("进程回环只在 Windows 上编译参数结构")
        self.assertEqual(ctypes.sizeof(AUDIOCLIENT_ACTIVATION_PARAMS), 12)
        self.assertEqual(ctypes.sizeof(PROPVARIANT), 24)


if __name__ == "__main__":
    unittest.main()
