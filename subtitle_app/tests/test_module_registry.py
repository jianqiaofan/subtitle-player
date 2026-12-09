"""功能模块注册表与启动参数解析。"""

from __future__ import annotations

import unittest
from pathlib import Path

from core.launch_args import HOME_KEY, parse_request
from modules import REGISTRY
from modules.base import LaunchContext, ModuleRegistry
from modules.capture_module import CaptureModule
from modules.downloader_module import DownloaderModule
from modules.listening_module import ListeningModule
from modules.player_module import PlayerModule
from modules.transcribe_module import TranscribeModule


class ParseRequestTests(unittest.TestCase):
    def test_no_args_opens_home(self) -> None:
        key, files = parse_request([])
        self.assertEqual(key, HOME_KEY)
        self.assertEqual(files, [])

    def test_module_flag(self) -> None:
        key, files = parse_request(["--module", "player"])
        self.assertEqual(key, "player")
        self.assertEqual(files, [])

    def test_legacy_flags(self) -> None:
        self.assertEqual(parse_request(["--transcribe"])[0], "transcribe")
        self.assertEqual(parse_request(["--download"])[0], "download")
        self.assertEqual(parse_request(["--player"])[0], "player")

    def test_module_with_existing_file(self) -> None:
        path = Path(__file__).resolve()
        key, files = parse_request(["--module", "transcribe", str(path)])
        self.assertEqual(key, "transcribe")
        self.assertEqual(files, [path])

    def test_unknown_module(self) -> None:
        with self.assertRaises(ValueError):
            parse_request(["--module", "missing"])

    def test_module_flag_without_name(self) -> None:
        with self.assertRaises(ValueError):
            parse_request(["--module"])


class RegistryTests(unittest.TestCase):
    def test_order_and_lookup(self) -> None:
        keys = [module.info.key for module in REGISTRY.all()]
        self.assertEqual(keys, ["player", "listening", "download", "transcribe", "capture"])
        self.assertIs(REGISTRY.get("download").info.key, "download")

    def test_unknown_key(self) -> None:
        with self.assertRaises(ValueError):
            REGISTRY.get("missing")

    def test_accepts_files(self) -> None:
        video = Path("clip.mp4")
        audio = Path("voice.mp3")
        self.assertTrue(PlayerModule().accepts_files([video]))
        self.assertFalse(PlayerModule().accepts_files([audio]))
        self.assertTrue(TranscribeModule().accepts_files([video, audio]))
        self.assertFalse(DownloaderModule().accepts_files([video]))
        self.assertFalse(PlayerModule().accepts_files([]))


class BuildCommandTests(unittest.TestCase):
    def _ctx(self, frozen: bool, files: list[Path] | None = None) -> LaunchContext:
        return LaunchContext(Path("D:/app"), frozen, list(files or []))

    def test_player_dev_and_frozen(self) -> None:
        dev_argv, dev_cwd = PlayerModule().build_command(self._ctx(False))
        self.assertEqual(dev_argv[1:], [str(Path("D:/app") / "main.py"), "--module", "player"])
        self.assertEqual(dev_cwd, Path("D:/app"))

        frozen_argv, frozen_cwd = PlayerModule().build_command(self._ctx(True, [Path("a.mp4")]))
        self.assertEqual(frozen_argv[1:], ["--module", "player", "a.mp4"])
        self.assertEqual(frozen_cwd, Path("D:/app"))

    def test_transcribe_appends_files(self) -> None:
        argv, cwd = TranscribeModule().build_command(self._ctx(True, [Path("a.mp4"), Path("b.wav")]))
        self.assertEqual(argv[1:], ["--module", "transcribe", "a.mp4", "b.wav"])
        self.assertEqual(cwd, Path("D:/app"))

    def test_downloader_dev_uses_its_own_entry(self) -> None:
        argv, cwd = DownloaderModule().build_command(self._ctx(False))
        self.assertEqual(argv[1:], [str(Path("D:/app") / "video_downloader" / "main.py")])
        self.assertEqual(cwd, Path("D:/app") / "video_downloader")

        frozen_argv, frozen_cwd = DownloaderModule().build_command(self._ctx(True))
        self.assertEqual(frozen_argv[1:], ["--module", "download"])
        self.assertEqual(frozen_cwd, Path("D:/app"))

    def test_listening_opens_a_new_process(self) -> None:
        argv, cwd = ListeningModule().build_command(self._ctx(False, [Path("lesson.json")]))
        self.assertEqual(
            argv[1:],
            [str(Path("D:/app") / "main.py"), "--module", "listening", "lesson.json"],
        )
        self.assertEqual(cwd, Path("D:/app"))
        frozen_argv, frozen_cwd = ListeningModule().build_command(self._ctx(True))
        self.assertEqual(frozen_argv[1:], ["--module", "listening"])
        self.assertEqual(frozen_cwd, Path("D:/app"))

    def test_capture_opens_a_new_process(self) -> None:
        argv, cwd = CaptureModule().build_command(self._ctx(False))
        self.assertEqual(argv[1:], [str(Path("D:/app") / "main.py"), "--module", "capture"])
        self.assertEqual(cwd, Path("D:/app"))
        frozen_argv, frozen_cwd = CaptureModule().build_command(self._ctx(True))
        self.assertEqual(frozen_argv[1:], ["--module", "capture"])
        self.assertEqual(frozen_cwd, Path("D:/app"))

    def test_registry_keeps_registration_order_key(self) -> None:
        registry = ModuleRegistry([TranscribeModule(), PlayerModule()])
        self.assertEqual(registry.keys(), ["player", "transcribe"])


if __name__ == "__main__":
    unittest.main()
