"""录音停下来之后的剪辑：读 WAV、删掉一段、再把删掉的部分接回去。"""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np

from core.loopback_capture import _float_wav_header


class EditError(ValueError):
    pass


class TakeEditor:
    def __init__(self, samples: np.ndarray, sample_rate: int) -> None:
        array = np.ascontiguousarray(samples, dtype=np.float32)
        if array.ndim == 1:
            array = array.reshape(-1, 1)
        if array.ndim != 2 or array.shape[1] < 1:
            raise EditError("录音数据无效")
        self.samples = array
        self.sample_rate = int(sample_rate)
        self._undo: list[tuple[int, np.ndarray]] = []
        self._redo: list[tuple[int, np.ndarray]] = []

    @property
    def frames(self) -> int:
        return int(self.samples.shape[0])

    @property
    def channels(self) -> int:
        return int(self.samples.shape[1])

    @property
    def seconds(self) -> float:
        if self.sample_rate <= 0:
            return 0.0
        return self.frames / self.sample_rate

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def frame_for_ratio(self, ratio: float) -> int:
        if self.frames <= 0:
            return 0
        clamped = min(1.0, max(0.0, float(ratio)))
        return min(self.frames, int(round(clamped * self.frames)))

    def remove(self, start: int, end: int) -> tuple[int, int]:
        start, end = _clamp_span(self.frames, start, end)
        if end <= start:
            raise EditError("选区是空的")
        if start == 0 and end == self.frames:
            raise EditError("不能把整段录音都移除。要丢掉整段，请点放弃。")
        removed = self.samples[start:end].copy()
        self.samples = np.concatenate((self.samples[:start], self.samples[end:]), axis=0)
        self._undo.append((start, removed))
        self._redo.clear()
        return start, int(removed.shape[0])

    def undo(self) -> tuple[int, int]:
        if not self._undo:
            raise EditError("没有可以撤销的移除")
        start, removed = self._undo.pop()
        self.samples = np.concatenate((self.samples[:start], removed, self.samples[start:]), axis=0)
        self._redo.append((start, removed))
        return start, int(removed.shape[0])

    def redo(self) -> tuple[int, int]:
        if not self._redo:
            raise EditError("没有可以反撤销的移除")
        start, removed = self._redo.pop()
        end = start + int(removed.shape[0])
        self.samples = np.concatenate((self.samples[:start], self.samples[end:]), axis=0)
        self._undo.append((start, removed))
        return start, int(removed.shape[0])

    def envelope(self, buckets: int = 960) -> tuple[float, ...]:
        return peak_envelope(self.samples, buckets)

    def pcm_bytes(self, start: int, end: int, *, as_int16: bool = False) -> bytes:
        chunk = self.samples[start:end]
        if chunk.size == 0:
            return b""
        if as_int16:
            scaled = np.clip(chunk, -1.0, 1.0)
            return np.ascontiguousarray(scaled * 32767.0, dtype=np.int16).tobytes()
        return np.ascontiguousarray(chunk, dtype=np.float32).tobytes()


def map_frame_after_removal(frame: int, start: int, removed: int) -> int:
    if frame >= start + removed:
        return frame - removed
    if frame >= start:
        return start
    return frame


def map_frame_after_restore(frame: int, start: int, restored: int) -> int:
    if frame >= start:
        return frame + restored
    return frame


def peak_envelope(samples: np.ndarray, buckets: int) -> tuple[float, ...]:
    if samples.size == 0:
        return ()
    mono = np.max(np.abs(samples), axis=1) if samples.ndim == 2 else np.abs(samples)
    count = int(mono.shape[0])
    buckets = max(1, min(int(buckets), count))
    edges = np.linspace(0, count, buckets + 1, dtype=np.int64)
    peaks: list[float] = []
    for index in range(buckets):
        left = int(edges[index])
        right = int(edges[index + 1])
        if right <= left:
            peaks.append(0.0)
        else:
            peaks.append(float(mono[left:right].max()))
    return tuple(peaks)


def read_float_wav(path: Path) -> tuple[np.ndarray, int]:
    data = path.read_bytes()
    if len(data) < 44 or data[0:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise EditError("录音文件不是 WAV")
    audio_format = channels = rate = bits = 0
    pcm = b""
    position = 12
    while position + 8 <= len(data):
        tag = data[position : position + 4]
        size = struct.unpack_from("<I", data, position + 4)[0]
        payload = data[position + 8 : position + 8 + size]
        if tag == b"fmt " and len(payload) >= 16:
            audio_format, channels, rate, _byte_rate, _block, bits = struct.unpack_from("<HHIIHH", payload, 0)
        elif tag == b"data":
            pcm = payload
        position += 8 + size + (size & 1)
    if audio_format != 3 or bits != 32 or channels < 1 or rate <= 0:
        raise EditError("只能编辑 32-bit float WAV")
    usable = len(pcm) - (len(pcm) % (channels * 4))
    if usable <= 0:
        raise EditError("录音里没有样本")
    samples = np.frombuffer(pcm[:usable], dtype="<f4").reshape(-1, channels).copy()
    return samples, int(rate)


def write_float_wav(path: Path, samples: np.ndarray, sample_rate: int) -> None:
    array = np.ascontiguousarray(samples, dtype=np.float32)
    if array.ndim != 2:
        raise EditError("录音数据无效")
    payload = array.tobytes()
    header = _float_wav_header(int(array.shape[1]), int(sample_rate), len(payload))
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".partial")
    partial.write_bytes(header + payload)
    partial.replace(path)


def _clamp_span(frames: int, start: int, end: int) -> tuple[int, int]:
    start = max(0, min(int(start), frames))
    end = max(0, min(int(end), frames))
    if end < start:
        start, end = end, start
    return start, end
