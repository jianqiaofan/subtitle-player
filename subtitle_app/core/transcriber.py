from __future__ import annotations

import json
import os
import shutil
import sys
import unicodedata
from pathlib import Path
from typing import Callable

from core.app_paths import is_frozen
from core.config import AppConfig
from core.listening import PLAYABLE_AUDIO_SUFFIXES
from core.speech_split import detect_speech_regions, slice_audio
from core.subtitle import SubtitleSegment


ProgressCallback = Callable[[str], None]

_model_cache: dict[str, object] = {}
_last_language_mode: str | None = None
_last_inference_device: str | None = None

SAMPLE_RATE = 16000


def _site_packages_dir() -> Path:
    import site

    for entry in site.getsitepackages() + [site.getusersitepackages()]:
        root = Path(entry)
        if (root / "pywhispercpp").is_dir() or any(root.glob("ggml*.dll")):
            return root
    return Path(site.getsitepackages()[-1])


def is_cuda_available() -> bool:
    return any(_site_packages_dir().glob("ggml-cuda*.dll"))


def _cuda_backend_label() -> str:
    if is_cuda_available():
        return "CUDA (GPU)"
    if any(_site_packages_dir().glob("ggml-cpu*.dll")):
        return "CPU"
    return "未知"


def resolve_inference_backend(config: AppConfig) -> tuple[bool, str]:
    """根据配置解析是否启用 GPU，返回 (use_gpu, 日志显示标签)。"""
    if is_frozen():
        return False, "CPU"
    pref = (config.inference_device or "auto").strip().lower()
    cuda_ok = is_cuda_available()

    if pref == "cpu":
        return False, "CPU"
    if pref == "gpu":
        if cuda_ok:
            return True, "CUDA (GPU)"
        return False, "CPU（未检测到 CUDA 版 pywhispercpp，已回退）"
    if cuda_ok:
        return True, "CUDA (GPU)"
    return False, "CPU"


def clear_model_cache() -> None:
    global _last_language_mode, _last_inference_device
    _model_cache.clear()
    _last_language_mode = None
    _last_inference_device = None


def _model_cache_key(config: AppConfig, use_gpu: bool) -> str:
    model_path = config.validate_model()
    preset = _dtw_preset_name(model_path.name) or "n-top"
    return (
        f"{model_path.resolve()}|gpu={use_gpu}|threads={config.resolved_n_threads()}"
        f"|dtw={preset}"
    )


def _setup_windows_dll_paths() -> None:
    if sys.platform != "win32":
        return
    import os
    import site

    candidates: list[Path] = [_site_packages_dir()]
    for entry in site.getsitepackages() + [site.getusersitepackages()]:
        root = Path(entry)
        pkg = root / "pywhispercpp"
        if pkg.is_dir():
            candidates.append(pkg)

    for cuda_root in (
        Path(r"C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA"),
        Path(os.environ.get("CUDA_PATH", "")),
    ):
        if cuda_root.is_dir():
            versions = sorted(cuda_root.glob("v*/bin"), reverse=True)
            candidates.extend(versions[:1])

    seen: set[str] = set()
    for path in candidates:
        if not path.is_dir():
            continue
        key = str(path.resolve())
        if key in seen:
            continue
        seen.add(key)
        try:
            os.add_dll_directory(key)
        except (OSError, AttributeError):
            pass


def get_whisper_model(config: AppConfig, on_log: ProgressCallback | None = None):
    global _last_language_mode, _last_inference_device
    device_pref = (config.inference_device or "auto").strip().lower()
    if _last_language_mode is not None and _last_language_mode != config.language:
        clear_model_cache()
        if on_log:
            on_log("语种模式已变更，重新加载模型...")
    if _last_inference_device is not None and _last_inference_device != device_pref:
        clear_model_cache()
        if on_log:
            on_log("推理设备已变更，重新加载模型...")
    _last_language_mode = config.language
    _last_inference_device = device_pref

    _setup_windows_dll_paths()
    from pywhispercpp.model import Model

    use_gpu, backend_label = resolve_inference_backend(config)
    key = _model_cache_key(config, use_gpu)
    if key in _model_cache:
        return _model_cache[key]

    model_path = config.validate_model()
    if on_log:
        on_log(f"正在加载模型: {model_path.name}")
        on_log(f"推理设备: {backend_label}")
        if device_pref == "gpu" and not use_gpu:
            on_log("提示: 请运行 subtitle_app/安装CUDA推理.bat 编译 CUDA 版 pywhispercpp。")
        on_log(f"推理线程数: {config.resolved_n_threads()}")
        installed = _cuda_backend_label()
        if installed != backend_label.split("（")[0]:
            on_log(f"已安装后端库: {installed}")

    context_params = {"use_gpu": use_gpu, **_dtw_context_params(model_path.name)}
    if use_gpu:
        context_params["flash_attn"] = False

    model = Model(
        str(model_path),
        n_threads=config.resolved_n_threads(),
        context_params=context_params,
    )
    model._word_timing = "dtw"
    _model_cache[key] = model
    if on_log:
        on_log(f"词对齐: {_dtw_label(model_path.name)}")
        on_log("模型加载完成")
    return model


def _build_transcribe_kwargs(config: AppConfig) -> dict:
    """根据语种设置构建 whisper 转写参数（每次显式设置，避免参数残留）。"""
    lang = config.language
    if lang == "auto":
        params = {
            "language": "",
            "detect_language": False,
            "translate": False,
        }
    else:
        params = {
            "language": lang,
            "detect_language": False,
            "translate": False,
        }
    # 句级解码同时保留 token 时间。更准的位置在加载模型时用 DTW 算。
    params["token_timestamps"] = True
    return params


def _language_mode_label(config: AppConfig) -> str:
    labels = {
        "mixed": "原文混排（多语言，按片段识别原文）",
        "auto": "自动检测",
    }
    return labels.get(config.language, config.language)


def _segments_from_raw(raw_segments, time_offset_sec: float = 0.0) -> list[SubtitleSegment]:
    offset_ms = round(time_offset_sec * 1000)
    segments: list[SubtitleSegment] = []
    for seg in raw_segments:
        text = (seg.text or "").strip()
        if not text:
            continue
        segments.append(
            SubtitleSegment(
                0,
                (seg.t0 * 10 + offset_ms) / 1000.0,
                (seg.t1 * 10 + offset_ms) / 1000.0,
                text,
            )
        )
    return segments


def _dtw_preset_name(filename: str) -> str | None:
    """按文件名选择 whisper.cpp 的对齐头。认不出时返回 None，改用最上面几层。"""
    if "最小" in filename:
        return "WHISPER_AHEADS_TINY"
    if "中等" in filename:
        return "WHISPER_AHEADS_MEDIUM"
    if "最大" in filename:
        return "WHISPER_AHEADS_LARGE_V3"
    folded = filename.lower().replace("_", "-")
    for needle, preset in (
        ("large-v3-turbo", "WHISPER_AHEADS_LARGE_V3_TURBO"),
        ("large-v3", "WHISPER_AHEADS_LARGE_V3"),
        ("large-v2", "WHISPER_AHEADS_LARGE_V2"),
        ("large-v1", "WHISPER_AHEADS_LARGE_V1"),
        ("medium.en", "WHISPER_AHEADS_MEDIUM_EN"),
        ("medium-en", "WHISPER_AHEADS_MEDIUM_EN"),
        ("medium", "WHISPER_AHEADS_MEDIUM"),
        ("small.en", "WHISPER_AHEADS_SMALL_EN"),
        ("small-en", "WHISPER_AHEADS_SMALL_EN"),
        ("small", "WHISPER_AHEADS_SMALL"),
        ("base.en", "WHISPER_AHEADS_BASE_EN"),
        ("base-en", "WHISPER_AHEADS_BASE_EN"),
        ("base", "WHISPER_AHEADS_BASE"),
        ("tiny.en", "WHISPER_AHEADS_TINY_EN"),
        ("tiny-en", "WHISPER_AHEADS_TINY_EN"),
        ("tiny", "WHISPER_AHEADS_TINY"),
    ):
        if needle in folded:
            return preset
    return None


def _dtw_label(filename: str) -> str:
    preset = _dtw_preset_name(filename)
    labels = {
        "WHISPER_AHEADS_TINY": "DTW，最小模型",
        "WHISPER_AHEADS_TINY_EN": "DTW，英文最小模型",
        "WHISPER_AHEADS_BASE": "DTW，base 模型",
        "WHISPER_AHEADS_BASE_EN": "DTW，英文 base 模型",
        "WHISPER_AHEADS_SMALL": "DTW，small 模型",
        "WHISPER_AHEADS_SMALL_EN": "DTW，英文 small 模型",
        "WHISPER_AHEADS_MEDIUM": "DTW，中等模型",
        "WHISPER_AHEADS_MEDIUM_EN": "DTW，英文中等模型",
        "WHISPER_AHEADS_LARGE_V1": "DTW，large-v1",
        "WHISPER_AHEADS_LARGE_V2": "DTW，large-v2",
        "WHISPER_AHEADS_LARGE_V3": "DTW，最大模型",
        "WHISPER_AHEADS_LARGE_V3_TURBO": "DTW，large-v3-turbo",
    }
    return labels.get(preset or "", "DTW，按模型上层自动选择对齐头")


def _dtw_context_params(filename: str) -> dict:
    import _pywhispercpp as pw

    preset = _dtw_preset_name(filename)
    if preset is None:
        return {
            "dtw_token_timestamps": True,
            "dtw_aheads_preset": pw.WHISPER_AHEADS_N_TOP_MOST,
            "dtw_n_top": 4,
        }
    return {
        "dtw_token_timestamps": True,
        "dtw_aheads_preset": getattr(pw, preset),
    }


def _round_sec(value: float) -> float:
    rounded = round(float(value), 3)
    if rounded == 0:
        return 0.0
    return rounded


def _token_text(value) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value or "")


def _is_special_token(text: str) -> bool:
    stripped = text.lstrip()
    return stripped.startswith("[_") or stripped.startswith("<|")


def _is_only_punctuation(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return True
    return all(unicodedata.category(ch).startswith("P") or ch.isspace() for ch in stripped)


def _has_cjk(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if (
            0x3400 <= code <= 0x9FFF
            or 0x3040 <= code <= 0x30FF
            or 0xAC00 <= code <= 0xD7AF
            or 0xF900 <= code <= 0xFAFF
        ):
            return True
    return False


def _token_seconds(ticks: int, time_offset_sec: float) -> float:
    """whisper 的 t0/t1 单位是 10 毫秒，再加分片起点，和句级时间同一套偏移。"""
    offset_ms = round(time_offset_sec * 1000)
    return (ticks * 10 + offset_ms) / 1000.0


def words_from_tokens(
    tokens: list[tuple[str, int, int]],
    time_offset_sec: float,
    sentence_start: float,
    sentence_end: float,
) -> list[dict] | None:
    """把 token 拼成可点的词。任一内容 token 没有有效时间时，整句不写 words。"""
    pieces: list[tuple[str, bool, float, float]] = []
    for raw_text, t0, t1 in tokens:
        text = _token_text(raw_text)
        if _is_special_token(text):
            continue
        if t0 < 0 or t1 < 0:
            return None
        start = _token_seconds(t0, time_offset_sec)
        end = _token_seconds(max(t0, t1), time_offset_sec)
        pieces.append((text, bool(text[:1].isspace()), start, end))

    words: list[dict] = []
    pending = ""
    for raw, starts_new_word, start, end in pieces:
        body = raw.lstrip()
        if not body:
            continue
        if _is_only_punctuation(body):
            if words:
                words[-1]["text"] += body
                words[-1]["end"] = max(words[-1]["end"], end)
            else:
                pending += body
            continue
        # 前导空格新开一词；没有空格的中日韩 token 各自保留时间，不并成整句。
        script_break = bool(words) and (_has_cjk(body) or _has_cjk(words[-1]["text"]))
        if starts_new_word or not words or script_break:
            words.append({"text": pending + body, "start": start, "end": end})
            pending = ""
        else:
            words[-1]["text"] += body
            words[-1]["end"] = max(words[-1]["end"], end)
    if pending and words:
        words[-1]["text"] += pending
    return _fit_words(words, sentence_start, sentence_end)


def _fit_words(words: list[dict], sentence_start: float, sentence_end: float) -> list[dict] | None:
    sent_start = _round_sec(sentence_start)
    sent_end = _round_sec(sentence_end)
    if sent_end < sent_start:
        sent_end = sent_start
    fitted: list[dict] = []
    for word in words:
        text = str(word.get("text") or "").strip()
        if not text:
            continue
        if _is_only_punctuation(text):
            if fitted:
                fitted[-1]["text"] += text
            continue
        start = _round_sec(word["start"])
        end = _round_sec(word["end"])
        start = min(max(start, sent_start), sent_end)
        end = min(max(end, start), sent_end)
        if start > sent_end:
            continue
        fitted.append({"text": text, "start": start, "end": end})
    # 重叠时保留后一个词自己的起点，前一个词收到这个起点为止。
    # 两个词起点相同时只把后一个往后让 10 毫秒，避免再钉成零长度。
    for index in range(1, len(fitted)):
        previous = fitted[index - 1]
        current = fitted[index]
        if current["start"] < previous["start"] + 0.01:
            current["start"] = min(previous["start"] + 0.01, sent_end)
        if current["start"] < previous["end"]:
            previous["end"] = current["start"]
        if previous["end"] < previous["start"]:
            previous["end"] = previous["start"]
        if current["end"] < current["start"]:
            current["end"] = current["start"]
        if current["end"] > sent_end:
            current["end"] = sent_end
    return fitted or None


def read_segment_tokens(
    ctx,
    segment_index: int,
    use_dtw: bool = False,
) -> list[tuple[str, int, int]]:
    """立刻从当前上下文读走 token。下一次 transcribe() 会覆盖这些数据。"""
    import _pywhispercpp as pw

    count = int(pw.whisper_full_n_tokens(ctx, segment_index))
    tokens: list[tuple[str, int, int]] = []
    for token_index in range(count):
        text = pw.whisper_full_get_token_text(ctx, segment_index, token_index)
        data = pw.whisper_full_get_token_data(ctx, segment_index, token_index)
        t0 = int(data.t0)
        t1 = int(data.t1)
        if use_dtw:
            t_dtw = int(getattr(data, "t_dtw", -1))
            if t_dtw >= 0:
                t0 = t_dtw
                if t1 < t0:
                    t1 = t0
        tokens.append((_token_text(text), t0, t1))
    return tokens


def _capture_sentences(
    model,
    raw_segments,
    time_offset_sec: float = 0.0,
    on_log: ProgressCallback | None = None,
) -> tuple[list[SubtitleSegment], list[dict]]:
    segments = _segments_from_raw(raw_segments, time_offset_sec)
    sentences: list[dict] = []
    ctx = getattr(model, "_ctx", None)
    read_failed = False
    kept = 0
    for index, seg in enumerate(raw_segments):
        if not (seg.text or "").strip():
            continue
        if kept >= len(segments):
            break
        segment = segments[kept]
        kept += 1
        tokens = None
        if ctx is not None and not read_failed:
            try:
                tokens = read_segment_tokens(
                    ctx,
                    index,
                    use_dtw=getattr(model, "_word_timing", "") == "dtw",
                )
            except Exception as exc:
                read_failed = True
                if on_log:
                    on_log(f"读取词时间失败，后续句子不写 words：{exc}")
        sentence = {
            "start": _round_sec(segment.start),
            "end": _round_sec(segment.end),
            "text": segment.text,
        }
        if sentence["end"] < sentence["start"]:
            sentence["end"] = sentence["start"]
        if tokens is not None:
            words = words_from_tokens(
                tokens,
                time_offset_sec,
                sentence["start"],
                sentence["end"],
            )
            if words:
                sentence["words"] = words
        sentences.append(sentence)
    return segments, sentences


def _companion_wav(words_path: Path) -> Path:
    name = words_path.name
    suffix = ".words.json"
    if name.endswith(suffix):
        stem = name[: -len(suffix)]
    else:
        stem = words_path.stem
    return words_path.with_name(f"{stem}.wav")


def _relative_audio_ref(audio: Path, folder: Path) -> str:
    try:
        relative = os.path.relpath(audio.resolve(), folder.resolve())
    except ValueError:
        return str(audio.resolve())
    return Path(relative).as_posix()


def practice_audio_reference(media_path: Path, extracted_audio: Path, words_path: Path) -> str:
    """可播放的源音频只写相对路径。视频则把转写用的 wav 拷到练习稿旁边。"""
    if media_path.suffix.lower() in PLAYABLE_AUDIO_SUFFIXES:
        return _relative_audio_ref(media_path, words_path.parent)
    if not extracted_audio.is_file():
        raise RuntimeError(f"找不到可复制的音频：{extracted_audio}")
    dest = _companion_wav(words_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if extracted_audio.resolve() != dest.resolve():
        shutil.copy2(extracted_audio, dest)
    return dest.name


def write_words_file(path: Path, title: str, audio: str, sentences: list[dict]) -> Path:
    if not sentences:
        raise RuntimeError("没有可写入练习稿的句子。")
    payload = {
        "title": title.strip() or path.stem,
        "audio": audio,
        "segments": sentences,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def transcribe_mixed(
    model,
    audio_path: Path,
    on_log: ProgressCallback | None = None,
) -> tuple[list[SubtitleSegment], list[dict]]:
    """原文混排：按语音停顿断点分片，每片自动检测语种后转写原文。"""
    audio = model._load_audio(str(audio_path))
    duration_sec = len(audio) / SAMPLE_RATE

    regions = detect_speech_regions(
        audio,
        wav_path=str(audio_path),
        sample_rate=SAMPLE_RATE,
    )

    if on_log:
        on_log(
            f"原文混排：音频时长 {_fmt_time(duration_sec)}，"
            f"按语音停顿切分为 {len(regions)} 段"
        )

    merged: list[SubtitleSegment] = []
    sentences: list[dict] = []

    for chunk_index, region in enumerate(regions, start=1):
        chunk = slice_audio(audio, region, SAMPLE_RATE)
        if chunk.size < int(0.5 * SAMPLE_RATE):
            continue

        (detected_lang, probability), _ = model.auto_detect_language(chunk)

        if on_log:
            on_log(
                f"分片 {chunk_index}/{len(regions)} "
                f"[{_fmt_time(region.start_sec)} → {_fmt_time(region.end_sec)}] "
                f"时长 {region.duration_sec:.1f}s | 语种: {detected_lang} ({float(probability):.0%})"
            )

        raw_segments = model.transcribe(
            chunk,
            language=detected_lang,
            detect_language=False,
            translate=False,
            token_timestamps=True,
        )
        # 下一次 transcribe() 会覆盖 model._ctx，词时间必须在这里读走。
        time_offset_sec = region.start_sec
        chunk_segments, chunk_sentences = _capture_sentences(
            model,
            raw_segments,
            time_offset_sec,
            on_log,
        )
        merged.extend(chunk_segments)
        sentences.extend(chunk_sentences)

        if on_log:
            on_log(f"  本分片字幕 {len(raw_segments)} 条")

    indexed = [
        SubtitleSegment(index, seg.start, seg.end, seg.text)
        for index, seg in enumerate(merged, start=1)
    ]
    return indexed, sentences


def transcribe(
    audio_path: Path,
    config: AppConfig,
    on_log: ProgressCallback | None = None,
) -> tuple[list[SubtitleSegment], list[dict]]:
    model = get_whisper_model(config, on_log)

    if on_log:
        on_log(f"语种模式: {_language_mode_label(config)}")
        on_log(f"开始转写: {audio_path.name}")

    if config.language == "mixed":
        segments, sentences = transcribe_mixed(model, audio_path, on_log)
        if on_log:
            on_log(f"合并后片段数: {len(segments)}")
    else:
        kwargs = _build_transcribe_kwargs(config)
        if on_log:
            on_log(f"转写参数: {kwargs}")

        raw_segments = model.transcribe(str(audio_path), **kwargs)
        if on_log:
            on_log(f"原始片段数: {len(raw_segments)}")

        segments, sentences = _capture_sentences(model, raw_segments, 0.0, on_log)
        for index, seg in enumerate(segments, start=1):
            seg.index = index
            if on_log:
                on_log(f"[{_fmt_time(seg.start)}] {seg.text}")

    if not segments:
        size_kb = audio_path.stat().st_size / 1024 if audio_path.exists() else 0
        raise RuntimeError(
            f"未识别到任何语音内容。"
            f"（音频文件 {size_kb:.0f} KB）。"
            f"请检查视频是否有声音，或尝试切换为「自动检测」/固定语种。"
        )
    if on_log:
        ready = sum(1 for sentence in sentences if sentence.get("words"))
        on_log(f"词时间: {ready}/{len(sentences)} 句")
    return segments, sentences


def _fmt_time(seconds: float) -> str:
    minutes, rem = divmod(int(seconds), 60)
    return f"{minutes:02d}:{rem:02d}"
