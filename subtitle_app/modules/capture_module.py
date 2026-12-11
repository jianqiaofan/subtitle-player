from __future__ import annotations

import sys
from pathlib import Path

from modules.base import LaunchContext, ModuleInfo, SubtitleModule


class CaptureModule(SubtitleModule):
    info = ModuleInfo(
        key="capture",
        title="音频抓取",
        summary="无损内录各程序正在播放的声音，不跟随播放设备。看波形，录完再选择保存位置。",
        console_title="音频抓取 - 后台",
        order=40,
    )

    def build_command(self, ctx: LaunchContext) -> tuple[list[str], Path]:
        if ctx.frozen:
            argv = [sys.executable, "--module", "capture"]
        else:
            argv = [sys.executable, str(ctx.app_root / "main.py"), "--module", "capture"]
        return argv, ctx.app_root

    def create_window(self, ctx: LaunchContext):
        from gui.capture_window import CaptureWindow

        return CaptureWindow()
