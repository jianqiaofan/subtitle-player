from __future__ import annotations

from pathlib import Path

from modules.base import LaunchContext, LaunchResult, ModuleInfo, ModuleRegistry
from modules.capture_module import CaptureModule
from modules.downloader_module import DownloaderModule
from modules.listening_module import ListeningModule
from modules.player_module import PlayerModule
from modules.transcribe_module import TranscribeModule

REGISTRY = ModuleRegistry(
    [PlayerModule(), ListeningModule(), DownloaderModule(), TranscribeModule(), CaptureModule()]
)


def launch_context(initial_files: list[Path] | None = None) -> LaunchContext:
    from core.app_paths import app_dir, is_frozen

    return LaunchContext(app_dir(), is_frozen(), list(initial_files or []))


__all__ = [
    "REGISTRY",
    "LaunchContext",
    "LaunchResult",
    "ModuleInfo",
    "ModuleRegistry",
    "launch_context",
]
