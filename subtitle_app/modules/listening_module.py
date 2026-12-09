from __future__ import annotations

import sys
from pathlib import Path

from modules.base import LaunchContext, ModuleInfo, SubtitleModule


class ListeningModule(SubtitleModule):
    info = ModuleInfo(
        key="listening",
        title="听力精听",
        summary="全文泛听和跟读。打开音频和带词时间的练习文件，点句、点词播放，并跟读对比。",
        console_title="听力精听 - 后台",
        order=15,
    )

    def build_command(self, ctx: LaunchContext) -> tuple[list[str], Path]:
        if ctx.frozen:
            argv = [sys.executable, "--module", "listening"]
        else:
            argv = [sys.executable, str(ctx.app_root / "main.py"), "--module", "listening"]
        for path in ctx.initial_files:
            argv.append(str(path))
        return argv, ctx.app_root

    def create_window(self, ctx: LaunchContext):
        from gui.listening_window import ListeningWindow

        window = ListeningWindow()
        if ctx.initial_files:
            window.open_paths(ctx.initial_files)
        return window
