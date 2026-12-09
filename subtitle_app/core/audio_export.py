"""把内录样本存成用户选择的声道和格式。输出统一是 48 kHz。"""

from __future__ import annotations

import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np

from core.app_paths import ffmpeg_executable
from core.capture_edit import EditError, write_float_wav

TARGET_RATE = 48000
_FLAC_OF_PCM16 = 0.6
_MP3_KBPS = {1: 96, 2: 192}


def estimate_bytes(seconds: float, channels: int, kind: str) -> int:
    """按时长估算保存后的字节数。WAV 是精确值，FLAC 和 MP3 是经验值。"""
    seconds = max(0.0, float(seconds))
    channels = 1 if int(channels) <= 1 else 2
    frames = int(round(seconds * TARGET_RATE))
    if kind == "wav32":
        return 44 + frames * channels * 4
    if kind == "wav16":
        return 44 + frames * channels * 2
    if kind == "flac":
        return int((44 + frames * channels * 2) * _FLAC_OF_PCM16)
    if kind == "mp3":
        return int(seconds * _MP3_KBPS[channels] * 1000 / 8)
    raise EditError("不认识的保存格式")


def render_for_export(samples: np.ndarray, sample_rate: int, channels: int) -> np.ndarray:
    """混成目标声道，并线性重采样到 48 kHz。"""
    data = np.ascontiguousarray(samples, dtype=np.float32)
    if data.ndim == 1:
        data = data[:, None]
    if data.ndim != 2 or data.shape[0] <= 0 or data.shape[1] <= 0 or sample_rate <= 0:
        raise EditError("没有可以保存的声音")
    wanted = 1 if int(channels) <= 1 else 2
    if data.shape[1] != wanted:
        if wanted == 1:
            data = np.mean(data, axis=1, dtype=np.float32)[:, None]
        else:
            data = np.repeat(data[:, :1], wanted, axis=1)
    if int(sample_rate) == TARGET_RATE:
        return np.ascontiguousarray(data, dtype=np.float32)
    frames = data.shape[0]
    dst_frames = max(1, int(round(frames * TARGET_RATE / int(sample_rate))))
    if frames == 1:
        return np.repeat(data, dst_frames, axis=0)
    position = np.linspace(0, frames - 1, dst_frames, dtype=np.float64)
    left = np.floor(position).astype(np.int64)
    right = np.clip(left + 1, 0, frames - 1)
    frac = (position - left).astype(np.float32)[:, None]
    mixed = data[left] * (1.0 - frac) + data[right] * frac
    return np.ascontiguousarray(mixed, dtype=np.float32)


def export_take(path: Path, samples: np.ndarray, sample_rate: int, channels: int, kind: str) -> None:
    rendered = render_for_export(samples, sample_rate, channels)
    path.parent.mkdir(parents=True, exist_ok=True)
    if kind == "wav32":
        write_float_wav(path, rendered, TARGET_RATE)
        return
    if kind == "wav16":
        _write_pcm16(path, rendered, TARGET_RATE)
        return
    if kind == "flac":
        _encode(rendered, path, ["-c:a", "flac"])
        return
    if kind == "mp3":
        bitrate = f"{_MP3_KBPS[1 if rendered.shape[1] == 1 else 2]}k"
        _encode(rendered, path, ["-c:a", "libmp3lame", "-b:a", bitrate])
        return
    raise EditError("不认识的保存格式")


def _write_pcm16(path: Path, samples: np.ndarray, sample_rate: int) -> None:
    pcm = np.ascontiguousarray(np.clip(samples, -1.0, 1.0) * 32767.0, dtype="<i2")
    partial = path.with_name(path.name + ".partial")
    with wave.open(str(partial), "wb") as handle:
        handle.setnchannels(int(samples.shape[1]))
        handle.setsampwidth(2)
        handle.setframerate(int(sample_rate))
        handle.writeframes(pcm.tobytes())
    partial.replace(path)


def _ffmpeg_bin() -> str:
    local = ffmpeg_executable("ffmpeg.exe")
    if local is not None:
        return str(local)
    found = shutil.which("ffmpeg")
    if not found:
        raise EditError("保存这种格式需要 ffmpeg。请先安装，或改存 WAV。")
    return found


def _encode(samples: np.ndarray, path: Path, codec: list[str]) -> None:
    exe = _ffmpeg_bin()
    if path.exists():
        path.unlink()
    command = [
        exe,
        "-y",
        "-f",
        "f32le",
        "-ar",
        str(TARGET_RATE),
        "-ac",
        str(int(samples.shape[1])),
        "-i",
        "pipe:0",
        *codec,
        str(path),
    ]
    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    assert process.stdin is not None
    view = np.ascontiguousarray(samples, dtype="<f4")
    try:
        step = TARGET_RATE
        for start in range(0, view.shape[0], step):
            process.stdin.write(np.ascontiguousarray(view[start : start + step]).tobytes())
        process.stdin.close()
    except BrokenPipeError:
        process.stdin.close()
    error = process.stderr.read().decode("utf-8", "replace") if process.stderr is not None else ""
    code = process.wait()
    if code != 0 or not path.is_file() or path.stat().st_size <= 0:
        path.unlink(missing_ok=True)
        detail = error.strip().splitlines()
        tail = detail[-1] if detail else "ffmpeg 没有写出文件"
        raise EditError(f"保存失败：{tail}")
