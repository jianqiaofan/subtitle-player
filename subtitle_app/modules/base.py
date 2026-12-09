"""功能模块的统一接口与注册表。

上层（Home 界面、播放器菜单、main.py）只通过 ModuleRegistry 与模块交互，
不再直接知道某个工具是怎么启动的。

约束：本文件及 modules/ 下的模块文件顶层不得 import PyQt6 或 customtkinter，
只在 create_window() / run_standalone() 内部延迟导入，这样 main.py 可以在
导入 Qt 之前就确定控制台标题。
"""

from __future__ import annotations

import subprocess
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

from core.console_window import focus_window_by_title, spawn_hidden_console_process


@dataclass(frozen=True)
class ModuleInfo:
    key: str
    title: str
    summary: str
    console_title: str
    order: int = 100
    file_suffixes: frozenset[str] = frozenset()


@dataclass
class LaunchContext:
    app_root: Path
    frozen: bool
    initial_files: list[Path] = field(default_factory=list)


@dataclass
class LaunchResult:
    process: subprocess.Popen | None
    already_running: bool = False


class SubtitleModule(ABC):
    info: ModuleInfo

    @abstractmethod
    def build_command(self, ctx: LaunchContext) -> tuple[list[str], Path]:
        """返回 (argv, cwd)。"""

    def accepts_files(self, paths: list[Path]) -> bool:
        if not paths:
            return False
        suffixes = self.info.file_suffixes
        if not suffixes:
            return False
        return all(p.suffix.lower() in suffixes for p in paths)

    def create_window(self, ctx: LaunchContext):
        """在当前进程创建 Qt 窗口。不需要 Qt 事件循环的模块可不实现。"""
        raise NotImplementedError

    def run_standalone(self, ctx: LaunchContext) -> int | None:
        """不依赖 Qt 事件循环的模块在此处理；返回 None 表示交给 Qt 分支。"""
        return None


class ModuleRegistry:
    def __init__(self, modules: list[SubtitleModule]) -> None:
        self._modules = sorted(modules, key=lambda m: m.info.order)
        self._by_key = {m.info.key: m for m in self._modules}
        self._processes: dict[str, subprocess.Popen] = {}

    def all(self) -> list[SubtitleModule]:
        return list(self._modules)

    def get(self, key: str) -> SubtitleModule:
        try:
            return self._by_key[key]
        except KeyError:
            raise ValueError(f"未知模块：{key}") from None

    def keys(self) -> list[str]:
        return [m.info.key for m in self._modules]

    def prune(self) -> None:
        for key, proc in list(self._processes.items()):
            if proc.poll() is not None:
                self._processes.pop(key, None)

    def running_process(self, key: str) -> subprocess.Popen | None:
        self.prune()
        return self._processes.get(key)

    def launch(self, key: str, ctx: LaunchContext) -> LaunchResult:
        module = self.get(key)
        existing = self.running_process(key)
        if existing is not None:
            focus_window_by_title(module.info.title)
            return LaunchResult(process=existing, already_running=True)

        argv, cwd = module.build_command(ctx)
        proc = spawn_hidden_console_process(argv, cwd=cwd)
        self._processes[key] = proc
        return LaunchResult(process=proc)
