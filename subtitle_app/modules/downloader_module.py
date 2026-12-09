from __future__ import annotations

import sys
from pathlib import Path

from modules.base import LaunchContext, ModuleInfo, SubtitleModule


class DownloaderModule(SubtitleModule):
    info = ModuleInfo(
        key="download",
        title="视频下载器",
        summary="下载在线视频到本地，支持队列、失败重试和分页选择。",
        console_title="视频下载器 - 后台",
        order=20,
    )

    def _tool_root(self, ctx: LaunchContext) -> Path:
        return ctx.app_root / "video_downloader"

    def build_command(self, ctx: LaunchContext) -> tuple[list[str], Path]:
        tool_root = self._tool_root(ctx)
        if ctx.frozen:
            return [sys.executable, "--module", "download"], ctx.app_root
        return [sys.executable, str(tool_root / "main.py")], tool_root

    def run_standalone(self, ctx: LaunchContext) -> int | None:
        tool_root = self._tool_root(ctx)
        if str(tool_root) not in sys.path:
            sys.path.insert(0, str(tool_root))
        from app.ui.main_window import MainWindow

        MainWindow().mainloop()
        return 0
