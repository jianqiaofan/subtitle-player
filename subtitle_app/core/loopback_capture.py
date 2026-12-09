"""Windows WASAPI 回环内录。

录的是播放设备正在输出的混音，不经过麦克风。采样率沿用设备混音格式，
样本按 32-bit float 写入 WAV，中间不再压缩。
"""

from __future__ import annotations

import array
import struct
import threading
import uuid
from collections import deque
from dataclasses import dataclass
from pathlib import Path


class LoopbackError(RuntimeError):
    pass


@dataclass(frozen=True)
class LoopbackDevice:
    index: int
    name: str
    sample_rate: int
    channels: int
    is_default: bool = False
    device_id: str = ""

    @property
    def label(self) -> str:
        cleaned = self.name.replace("[Loopback]", "").replace("(loopback)", "").strip()
        suffix = " · 当前默认输出" if self.is_default else ""
        return f"{cleaned}{suffix}"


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
        self.sample_rate = 0
        self.channels = 0
        self.path: Path | None = None
        self._chunk_frames = 1024
        self._device: LoopbackDevice | None = None
        self._writer: FloatWavWriter | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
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

    def start(self, device: LoopbackDevice, directory: Path) -> Path:
        if self.is_running:
            raise LoopbackError("已经在录音")
        _import_soundcard()
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f".capture-{uuid.uuid4().hex}.wav"
        self.path = path
        self.sample_rate = device.sample_rate
        self.channels = device.channels
        self._device = device
        self._writer = FloatWavWriter(path, device.channels, device.sample_rate)
        self._stop.clear()
        with self._lock:
            self._running = True
            self._frames = 0
            self._peak = 0.0
            self._error = ""
            self._live.clear()
            self._overview.clear()
        self._thread = threading.Thread(target=self._loop, name="loopback-capture", daemon=True)
        self._thread.start()
        return path

    def stop(self) -> Path | None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=5)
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
        try:
            soundcard = _import_soundcard()
            microphone = soundcard.get_microphone(id=self._device.device_id, include_loopback=True)
            with microphone.recorder(
                samplerate=self.sample_rate,
                channels=self.channels,
                blocksize=self._chunk_frames,
            ) as recorder:
                while not self._stop.is_set():
                    data = recorder.record(numframes=self._chunk_frames)
                    payload = _float_bytes(data)
                    if not payload:
                        continue
                    writer = self._writer
                    if writer is not None:
                        writer.write(payload)
                    peak = pcm_float_peak(payload)
                    frames = len(payload) // (self.channels * 4)
                    with self._lock:
                        self._frames += frames
                        self._peak = peak
                        self._live.append(peak)
                        self._overview.append(peak)
                        if len(self._overview) > 1200:
                            self._overview[:] = self._overview[::2]
        except Exception as exc:
            with self._lock:
                self._error = str(exc)
        finally:
            self._close_writer()
            with self._lock:
                self._running = False

    def _close_writer(self) -> None:
        writer = self._writer
        self._writer = None
        if writer is not None:
            writer.close()
        with self._lock:
            self._running = False


def list_loopback_devices() -> list[LoopbackDevice]:
    soundcard = _import_soundcard()
    default = soundcard.default_speaker()
    default_id = str(getattr(default, "id", "") or "")
    devices: list[LoopbackDevice] = []
    for index, speaker in enumerate(soundcard.all_speakers()):
        rate, channels = _engine_format(speaker)
        if channels < 1:
            continue
        device_id = str(getattr(speaker, "id", "") or speaker.name)
        devices.append(
            LoopbackDevice(
                index=index,
                name=str(speaker.name),
                sample_rate=rate,
                channels=channels,
                is_default=device_id == default_id,
                device_id=device_id,
            )
        )
    devices.sort(key=lambda item: (not item.is_default, item.name.casefold()))
    return devices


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


def _import_soundcard():
    try:
        import soundcard
    except ImportError as exc:
        raise LoopbackError(
            "没有安装内录组件 soundcard。请在 subtitle_app 目录运行「安装依赖.bat」。"
        ) from exc
    return soundcard


def _engine_format(speaker) -> tuple[int, int]:
    """读取播放设备混音格式。读不到时退回 48000 Hz 和设备声道数。"""
    fallback_channels = int(getattr(speaker, "channels", 2) or 2)
    try:
        import soundcard.mediafoundation as mf

        pointer = speaker._device_ptr()
        store = mf._ffi.new("IPropertyStore **")
        status = pointer[0][0].lpVtbl.OpenPropertyStore(pointer[0], 0, store)
        mf._com.release(pointer)
        mf._com.check_error(status)
        prop = mf._PropVariant()
        key = mf._ffi.new(
            "PROPERTYKEY *",
            [[0xF19F064D, 0x082C, 0x4E27, [0xBC, 0x73, 0x68, 0x82, 0xA1, 0xBB, 0x8E, 0x4C]], 0],
        )
        status = store[0][0].lpVtbl.GetValue(store[0], key, prop.ptr)
        mf._com.release(store)
        mf._com.check_error(status)
        blob = mf._ffi.cast("BLOB_PROPVARIANT *", prop.ptr)
        wave = mf._ffi.cast("WAVEFORMATEX *", blob[0].blob.pBlobData)
        rate = int(wave[0].nSamplesPerSec) or 48000
        channels = int(wave[0].nChannels) or fallback_channels
        return rate, channels
    except Exception:
        return 48000, fallback_channels


def _float_bytes(data) -> bytes:
    import numpy as np

    samples = np.ascontiguousarray(data, dtype=np.float32)
    if samples.size == 0:
        return b""
    return samples.tobytes()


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
