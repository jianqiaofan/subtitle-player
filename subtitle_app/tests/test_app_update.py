"""Windows 更新清单、地址、提示次数和安装包校验。"""

from __future__ import annotations

import hashlib
import tempfile
import unittest
import zipfile
from pathlib import Path

from core.app_update import (
    APPLY_UPDATE_SCRIPT,
    MSG_CAN_INSTALL,
    MSG_DAMAGED,
    MSG_UNRECOGNIZED,
    MSG_UP_TO_DATE,
    UpdateError,
    decide_update,
    parse_manifest,
    read_prompted_version,
    safe_extract_update,
    sha256_file,
    sha256_is_valid,
    validate_package_url,
    write_prompted_version,
    zip_entry_is_unsafe,
)
from core.app_version import VERSION_CODE, VERSION_NAME

_GOOD_HASH = "a" * 64
_OFFICIAL_ZIP = "https://subtitle.gcsfg.work/releases/subtitle-player-windows.zip"


def _manifest(**overrides):
    payload = {
        "versionCode": 2,
        "versionName": "1.0.1",
        "url": _OFFICIAL_ZIP,
        "sha256": _GOOD_HASH,
        "notes": "修正播放",
    }
    payload.update(overrides)
    return parse_manifest(payload)


class VersionTests(unittest.TestCase):
    def test_packaged_version_starts_at_one(self) -> None:
        self.assertEqual(VERSION_CODE, 1)
        self.assertEqual(VERSION_NAME, "1.0.0")

    def test_remote_greater_is_an_update(self) -> None:
        decision = decide_update(1, 0, _manifest(versionCode=2))
        self.assertEqual(decision.kind, "available")
        self.assertEqual(decision.message, "修正播放")
        self.assertTrue(decision.should_auto_prompt)

    def test_equal_or_older_is_current(self) -> None:
        self.assertEqual(decide_update(2, 0, _manifest(versionCode=2)).kind, "up_to_date")
        self.assertEqual(decide_update(3, 0, _manifest(versionCode=2)).kind, "up_to_date")
        self.assertEqual(decide_update(2, 0, _manifest(versionCode=2)).message, MSG_UP_TO_DATE)

    def test_each_version_prompts_once(self) -> None:
        first = decide_update(1, 0, _manifest(versionCode=3))
        again = decide_update(1, 3, _manifest(versionCode=3))
        newer = decide_update(1, 3, _manifest(versionCode=4))
        self.assertTrue(first.should_auto_prompt)
        self.assertFalse(again.should_auto_prompt)
        self.assertTrue(newer.should_auto_prompt)

    def test_prompted_version_only_increases(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "update_state.json"
            self.assertEqual(read_prompted_version(path), 0)
            write_prompted_version(path, 3)
            write_prompted_version(path, 2)
            self.assertEqual(read_prompted_version(path), 3)
            path.write_text("{", encoding="utf-8")
            self.assertEqual(read_prompted_version(path), 0)


class ManifestTests(unittest.TestCase):
    def test_string_version_code_is_rejected(self) -> None:
        with self.assertRaises(UpdateError) as caught:
            parse_manifest(
                {
                    "versionCode": "2",
                    "versionName": "1.0.1",
                    "url": _OFFICIAL_ZIP,
                    "sha256": _GOOD_HASH,
                    "notes": "",
                }
            )
        self.assertEqual(caught.exception.message, MSG_UNRECOGNIZED)

    def test_placeholder_without_hash_is_current(self) -> None:
        manifest = parse_manifest(
            {
                "versionCode": 0,
                "versionName": "0",
                "url": _OFFICIAL_ZIP,
                "sha256": "",
                "notes": "还没有可安装的版本",
            }
        )
        decision = decide_update(1, 0, manifest)
        self.assertEqual(decision.kind, "up_to_date")
        self.assertEqual(decision.message, MSG_UP_TO_DATE)

    def test_newer_release_with_bad_hash_is_unrecognized(self) -> None:
        manifest = _manifest(sha256="abc")
        decision = decide_update(1, 0, manifest)
        self.assertEqual(decision.kind, "unrecognized")
        self.assertEqual(decision.message, MSG_UNRECOGNIZED)
        self.assertFalse(decision.should_auto_prompt)

    def test_empty_notes_use_the_default_sentence(self) -> None:
        decision = decide_update(1, 0, _manifest(notes="  "))
        self.assertEqual(decision.message, MSG_CAN_INSTALL)

    def test_whole_number_float_is_accepted(self) -> None:
        manifest = _manifest(versionCode=2.0)
        self.assertEqual(manifest.version_code, 2)

    def test_sha256_must_be_64_hex_digits(self) -> None:
        self.assertTrue(sha256_is_valid(_GOOD_HASH.upper()))
        self.assertFalse(sha256_is_valid(""))
        self.assertFalse(sha256_is_valid("g" * 64))


class UrlTests(unittest.TestCase):
    def test_official_zip_is_accepted(self) -> None:
        validate_package_url(_OFFICIAL_ZIP)
        validate_package_url("https://subtitle.gcsfg.work/releases/builds/app.zip")

    def test_other_addresses_are_rejected(self) -> None:
        rejected = [
            "http://subtitle.gcsfg.work/releases/subtitle-player-windows.zip",
            "https://example.com/releases/subtitle-player-windows.zip",
            "https://subtitle.gcsfg.work:443/releases/subtitle-player-windows.zip",
            "https://user:pass@subtitle.gcsfg.work/releases/subtitle-player-windows.zip",
            "https://subtitle.gcsfg.work/releases/",
            "https://subtitle.gcsfg.work/releases/../secret.zip",
            "https://subtitle.gcsfg.work/releases/./app.zip",
            "https://subtitle.gcsfg.work/other/app.zip",
            "https://subtitle.gcsfg.work/releases/app.exe",
            "https://subtitle.gcsfg.work/releases/app.zip?x=1",
            "https://subtitle.gcsfg.work/releases\\app.zip",
        ]
        for url in rejected:
            with self.subTest(url=url):
                with self.assertRaises(UpdateError):
                    validate_package_url(url)


class PackageTests(unittest.TestCase):
    def test_sha256_of_file(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sample.bin"
            path.write_bytes(b"abc")
            self.assertEqual(sha256_file(path), hashlib.sha256(b"abc").hexdigest())

    def test_unsafe_zip_entries_are_rejected(self) -> None:
        self.assertTrue(zip_entry_is_unsafe("../evil.txt"))
        self.assertTrue(zip_entry_is_unsafe("/abs.txt"))
        self.assertTrue(zip_entry_is_unsafe("C:/app.exe"))
        self.assertFalse(zip_entry_is_unsafe("字幕播放器.exe"))
        self.assertFalse(zip_entry_is_unsafe("_internal/app.dll"))

    def test_bad_archive_is_deleted(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root / "update.zip"
            with zipfile.ZipFile(archive, "w") as handle:
                info = zipfile.ZipInfo("../evil.txt")
                handle.writestr(info, b"x")
            stage = root / "stage-2"
            with self.assertRaises(UpdateError) as caught:
                safe_extract_update(archive, stage)
            self.assertEqual(caught.exception.message, MSG_DAMAGED)
            self.assertFalse(stage.exists())

    def test_archive_without_exe_is_damaged(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root / "update.zip"
            with zipfile.ZipFile(archive, "w") as handle:
                handle.writestr("_internal/keep.txt", b"a")
            stage = root / "stage-2"
            with self.assertRaises(UpdateError):
                safe_extract_update(archive, stage)
            self.assertFalse(stage.exists())

    def test_valid_archive_extracts_exe_at_root(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root / "update.zip"
            with zipfile.ZipFile(archive, "w") as handle:
                handle.writestr("字幕播放器.exe", b"MZ")
                handle.writestr("_internal/keep.txt", b"a")
                handle.writestr("使用说明.txt", "说明")
            stage = root / "stage-2"
            safe_extract_update(archive, stage)
            self.assertTrue((stage / "字幕播放器.exe").is_file())
            self.assertTrue((stage / "_internal" / "keep.txt").is_file())

    def test_apply_script_replaces_program_files_only(self) -> None:
        self.assertIn('foreach ($extra in @("ffmpeg", "使用说明.txt", "config.json.example"))', APPLY_UPDATE_SCRIPT)
        self.assertIn("_internal.prev", APPLY_UPDATE_SCRIPT)
        self.assertIn("字幕播放器.exe.prev", APPLY_UPDATE_SCRIPT)
        self.assertNotIn("models", APPLY_UPDATE_SCRIPT)
        self.assertNotIn("update_state.json", APPLY_UPDATE_SCRIPT)
        copied = APPLY_UPDATE_SCRIPT.split("foreach", 1)[1]
        self.assertNotIn('"config.json"', copied)


if __name__ == "__main__":
    unittest.main()
