"""麦克风录音：录一句，写成 16 位 WAV，并报告峰值电平。"""

from __future__ import annotations

import wave
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtMultimedia import QAudioFormat, QAudioSource, QMediaDevices

from core.listening import peak_level


class MicRecorder(QObject):
    failed = pyqtSignal(str)
    finished = pyqtSignal(str, float)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._source: QAudioSource | None = None
        self._io = None
        self._pcm = bytearray()
        self._format: QAudioFormat | None = None
        self._path: Path | None = None
        self._sample_format = "int16"
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.stop)

    @property
    def recording(self) -> bool:
        return self._source is not None

    def start(self, seconds: float, dest: Path) -> bool:
        if self._source is not None:
            self.stop()
        device = QMediaDevices.defaultAudioInput()
        if device.isNull():
            self.failed.emit("没有找到麦克风。")
            return False
        fmt = QAudioFormat()
        fmt.setSampleRate(16000)
        fmt.setChannelCount(1)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if not device.isFormatSupported(fmt):
            fmt = device.preferredFormat()
        self._format = fmt
        self._sample_format = _sample_format_name(fmt.sampleFormat())
        self._pcm = bytearray()
        self._path = dest
        self._source = QAudioSource(device, fmt, self)
        self._io = self._source.start()
        if self._io is None:
            self._source = None
            self.failed.emit("麦克风打开失败。")
            return False
        self._io.readyRead.connect(self._read)
        self._timer.start(int(max(0.8, seconds) * 1000))
        return True

    def stop(self) -> None:
        if self._source is None or self._path is None or self._format is None:
            return
        self._timer.stop()
        self._read()
        self._source.stop()
        self._source = None
        self._io = None
        pcm = bytes(self._pcm)
        _write_wav(self._path, pcm, self._format)
        peak = peak_level(pcm, self._sample_format, self._format.channelCount())
        self.finished.emit(str(self._path), peak)

    def _read(self) -> None:
        if self._io is None:
            return
        chunk = self._io.readAll()
        if chunk:
            self._pcm.extend(bytes(chunk))


def _sample_format_name(sample_format: QAudioFormat.SampleFormat) -> str:
    mapping = {
        QAudioFormat.SampleFormat.Int16: "int16",
        QAudioFormat.SampleFormat.Int32: "int32",
        QAudioFormat.SampleFormat.Float: "float",
        QAudioFormat.SampleFormat.UInt8: "uint8",
    }
    return mapping.get(sample_format, "int16")


def _write_wav(path: Path, pcm: bytes, fmt: QAudioFormat) -> None:
    sample_format = fmt.sampleFormat()
    channels = max(1, fmt.channelCount())
    rate = fmt.sampleRate() or 16000
    int16 = _pcm_to_int16(pcm, sample_format)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(int16)


def _pcm_to_int16(pcm: bytes, sample_format: QAudioFormat.SampleFormat) -> bytes:
    if sample_format == QAudioFormat.SampleFormat.Int16:
        return pcm[: len(pcm) - (len(pcm) % 2)]
    if sample_format == QAudioFormat.SampleFormat.UInt8:
        import array

        samples = array.array("h", ((byte - 128) << 8 for byte in pcm))
        return samples.tobytes()
    if sample_format == QAudioFormat.SampleFormat.Int32:
        import array
        import struct

        count = len(pcm) // 4
        values = struct.unpack("<" + "i" * count, pcm[: count * 4])
        samples = array.array("h", (max(-32768, min(32767, value >> 16)) for value in values))
        return samples.tobytes()
    if sample_format == QAudioFormat.SampleFormat.Float:
        import array
        import struct

        count = len(pcm) // 4
        values = struct.unpack("<" + "f" * count, pcm[: count * 4])
        samples = array.array(
            "h",
            (max(-32768, min(32767, int(max(-1.0, min(1.0, value)) * 32767))) for value in values),
        )
        return samples.tobytes()
    return b""
