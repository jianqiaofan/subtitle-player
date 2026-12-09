"""把 wav / 常见压缩格式读成 float32 样本。压缩格式交给 ffmpeg。"""

from __future__ import annotations

import re
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np

from core.app_paths import ffmpeg_executable
from core.capture_edit import EditError, read_float_wav

_AUDIO_SUFFIXES = {".wav", ".flac", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wma"}


def is_audio_file(path: Path) -> bool:
    return path.suffix.lower() in _AUDIO_SUFFIXES


def load_audio(path: Path) -> tuple[np.ndarray, int]:
    if not path.is_file():
        raise EditError("找不到这个音频文件")
    if path.suffix.lower() == ".wav":
        try:
            return read_float_wav(path)
        except EditError:
            pcm = _read_pcm_wav(path)
            if pcm is not None:
                return pcm
    return _decode_ffmpeg(path)


def _read_pcm_wav(path: Path) -> tuple[np.ndarray, int] | None:
    try:
        with wave.open(str(path), "rb") as handle:
            channels = handle.getnchannels()
            rate = handle.getframerate()
            width = handle.getsampwidth()
            frames = handle.readframes(handle.getnframes())
    except wave.Error:
        return None
    if width == 2:
        data = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 1:
        data = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128) / 128.0
    elif width == 4:
        data = np.frombuffer(frames, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        return None
    if channels < 1 or rate <= 0 or data.size < channels:
        return None
    usable = data.size - data.size % channels
    return data[:usable].reshape(-1, channels).copy(), int(rate)


def _ffmpeg_bin() -> str:
    local = ffmpeg_executable("ffmpeg.exe")
    if local is not None:
        return str(local)
    found = shutil.which("ffmpeg")
    if not found:
        raise EditError("打不开这种格式。请安装 ffmpeg，或改用 WAV。")
    return found


def _decode_ffmpeg(path: Path) -> tuple[np.ndarray, int]:
    exe = _ffmpeg_bin()
    probe = subprocess.run(
        [exe, "-hide_banner", "-i", str(path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    details = probe.stderr or ""
    rate_match = re.search(r"(\d+)\s*Hz", details)
    if "stereo" in details:
        channels = 2
    elif "mono" in details:
        channels = 1
    else:
        channel_match = re.search(r"(\d+)\s+channels", details)
        channels = int(channel_match.group(1)) if channel_match else 0
    if rate_match is None or channels < 1:
        raise EditError("没有从文件里识别出音频流")
    rate = int(rate_match.group(1))
    try:
        raw = subprocess.check_output(
            [
                exe,
                "-v",
                "error",
                "-i",
                str(path),
                "-f",
                "f32le",
                "-acodec",
                "pcm_f32le",
                "-ac",
                str(channels),
                "-ar",
                str(rate),
                "pipe:1",
            ],
            stderr=subprocess.STDOUT,
        )
    except subprocess.CalledProcessError as exc:
        message = exc.output.decode("utf-8", errors="replace").strip() if exc.output else ""
        raise EditError(message or "ffmpeg 解码失败") from exc
    data = np.frombuffer(raw, dtype="<f4")
    usable = data.size - data.size % channels
    if usable <= 0:
        raise EditError("文件里没有可播放的样本")
    return data[:usable].reshape(-1, channels).copy(), rate
