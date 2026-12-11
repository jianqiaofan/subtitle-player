"""Windows 进程回环内录。

录的是各程序送进音频引擎的声音，不经过麦克风，也不绑定播放设备。
采样固定为 48000 Hz、立体声、32-bit float，写入 WAV 时不再重采样。
"""

from __future__ import annotations

import array
import os
import struct
import threading
import uuid
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from core.process_loopback import CAPTURE_CHANNELS, CAPTURE_RATE, ProcessLoopbackError, ProcessLoopbackSession


class LoopbackError(RuntimeError):
    pass


@dataclass(frozen=True)
class CaptureSnapshot:
    running: bool
    seconds: float
    peak: float
    live_peaks: tuple[float, ...]
    overview_peaks: tuple[float, ...]
    frames: int
    error: str


class FloatWavWriter:
    """流式写入 IEEE float WAV。关闭时回填文件头。"""

    def __init__(self, path: Path, channels: int, sample_rate: int) -> None:
        self.path = path
        self.channels = channels
        self.sample_rate = sample_rate
        self._file = path.open("wb")
        self._data_bytes = 0
        self._closed = False
        self._file.write(b"\0" * 44)

    def write(self, data: bytes) -> None:
        if self._closed or not data:
            return
        self._file.write(data)
        self._data_bytes += len(data)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            header = _float_wav_header(self.channels, self.sample_rate, self._data_bytes)
            self._file.seek(0)
            self._file.write(header)
            self._file.flush()
        finally:
            self._file.close()


class LoopbackRecorder:
    def __init__(self) -> None:
        self.sample_rate = CAPTURE_RATE
        self.channels = CAPTURE_CHANNELS
        self.path: Path | None = None
        self._chunk_frames = 1024
        self._writer: FloatWavWriter | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._lock = threading.Lock()
        self._running = False
        self._frames = 0
        self._peak = 0.0
        self._error = ""
        self._live: deque[float] = deque(maxlen=400)
        self._overview: list[float] = []

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running

    def start(self, directory: Path) -> Path:
        if self.is_running:
            raise LoopbackError("已经在录音")
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f".capture-{uuid.uuid4().hex}.wav"
        self.path = path
        self.sample_rate = CAPTURE_RATE
        self.channels = CAPTURE_CHANNELS
        self._writer = FloatWavWriter(path, self.channels, self.sample_rate)
        self._stop.clear()
        self._ready.clear()
        with self._lock:
            self._running = True
            self._frames = 0
            self._peak = 0.0
            self._error = ""
            self._live.clear()
            self._overview.clear()
        self._thread = threading.Thread(target=self._loop, name="loopback-capture", daemon=True)
        self._thread.start()
        if not self._ready.wait(8):
            self.stop()
            self._discard_file()
            raise LoopbackError("内录启动超时。")
        with self._lock:
            error = self._error
            running = self._running
        if error or not running:
            self.stop()
            self._discard_file()
            raise LoopbackError(error or "内录没有启动。")
        return path

    def stop(self) -> Path | None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=8)
        if thread is None or not thread.is_alive():
            self._close_writer()
        return self.path

    def snapshot(self) -> CaptureSnapshot:
        with self._lock:
            rate = self.sample_rate or 1
            return CaptureSnapshot(
                running=self._running,
                seconds=self._frames / rate,
                peak=self._peak,
                live_peaks=tuple(self._live),
                overview_peaks=tuple(self._overview),
                frames=self._frames,
                error=self._error,
            )

    def _loop(self) -> None:
        session: ProcessLoopbackSession | None = None
        try:
            session = ProcessLoopbackSession(os.getpid())
            session.open()
            self._ready.set()
            frame_bytes = self.channels * 4
            while not self._stop.is_set():
                payload = session.read()
                if not payload:
                    continue
                writer = self._writer
                if writer is not None:
                    writer.write(payload)
                self._note_levels(payload, frame_bytes)
        except Exception as exc:
            message = str(exc) or exc.__class__.__name__
            if isinstance(exc, ProcessLoopbackError):
                message = str(exc)
            with self._lock:
                self._error = message
        finally:
            if session is not None:
                session.close()
            self._close_writer()
            self._ready.set()

    def _note_levels(self, payload: bytes, frame_bytes: int) -> None:
        step = self._chunk_frames * frame_bytes
        for offset in range(0, len(payload), step):
            piece = payload[offset : offset + step]
            peak = pcm_float_peak(piece)
            frames = len(piece) // frame_bytes
            with self._lock:
                self._frames += frames
                self._peak = peak
                self._live.append(peak)
                self._overview.append(peak)
                if len(self._overview) > 1200:
                    self._overview[:] = self._overview[::2]

    def _close_writer(self) -> None:
        writer = self._writer
        self._writer = None
        if writer is not None:
            writer.close()
        with self._lock:
            self._running = False

    def _discard_file(self) -> None:
        path = self.path
        self.path = None
        if path is not None:
            path.unlink(missing_ok=True)


def pcm_float_peak(data: bytes) -> float:
    count = len(data) // 4
    if count <= 0:
        return 0.0
    samples = array.array("f")
    samples.frombytes(data[: count * 4])
    peak = 0.0
    for value in samples:
        magnitude = abs(value)
        if magnitude > peak:
            peak = magnitude
    return peak


def peak_to_db(peak: float) -> float:
    if peak <= 1e-8:
        return -96.0
    import math

    return max(-96.0, 20.0 * math.log10(min(peak, 1.0)))


def _float_wav_header(channels: int, sample_rate: int, data_bytes: int) -> bytes:
    bits = 32
    block_align = channels * 4
    byte_rate = sample_rate * block_align
    return struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + data_bytes,
        b"WAVE",
        b"fmt ",
        16,
        3,
        channels,
        sample_rate,
        byte_rate,
        block_align,
        bits,
        b"data",
        data_bytes,
    )
