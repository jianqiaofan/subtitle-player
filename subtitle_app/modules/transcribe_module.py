from __future__ import annotations

import sys
from pathlib import Path

from modules.base import LaunchContext, ModuleInfo, SubtitleModule

_MEDIA_SUFFIXES = frozenset(
    {".mp4", ".mkv", ".avi", ".mov", ".mp3", ".wav", ".flac", ".m4a", ".webm", ".aac", ".ogg"}
)


class TranscribeModule(SubtitleModule):
    info = ModuleInfo(
        key="transcribe",
        title="音视频转字幕",
        summary="用本地 Whisper 模型把音视频批量转成 SRT/VTT/TXT。",
        console_title="转写工具 - 后台",
        order=30,
        file_suffixes=_MEDIA_SUFFIXES,
    )

    def build_command(self, ctx: LaunchContext) -> tuple[list[str], Path]:
        if ctx.frozen:
            argv = [sys.executable, "--module", "transcribe"]
        else:
            argv = [sys.executable, str(ctx.app_root / "main.py"), "--module", "transcribe"]
        argv += [str(p) for p in ctx.initial_files]
        return argv, ctx.app_root

    def create_window(self, ctx: LaunchContext):
        from gui.main_window import TranscribeWindow

        return TranscribeWindow(initial_files=ctx.initial_files or None)
