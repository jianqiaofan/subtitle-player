from __future__ import annotations

import sys
from pathlib import Path

from modules.base import LaunchContext, ModuleInfo, SubtitleModule

_MEDIA_SUFFIXES = frozenset(
    {".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".wmv", ".flv"}
)


class PlayerModule(SubtitleModule):
    info = ModuleInfo(
        key="player",
        title="字幕播放器",
        summary="播放视频，逐句编辑字幕、打标签、翻译、做笔记。",
        console_title="字幕播放器 - 后台",
        order=10,
        file_suffixes=_MEDIA_SUFFIXES,
    )

    def build_command(self, ctx: LaunchContext) -> tuple[list[str], Path]:
        if ctx.frozen:
            argv = [sys.executable, "--module", "player"]
        else:
            argv = [sys.executable, str(ctx.app_root / "main.py"), "--module", "player"]
        for path in ctx.initial_files:
            argv.append(str(path))
        return argv, ctx.app_root

    def create_window(self, ctx: LaunchContext):
        from gui.player_window import PlayerWindow

        return PlayerWindow()
