"""听力云端资料：识别上传文件夹，并把目录还原成试题。"""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.listening_cloud import (
    ListeningUpload,
    default_test_name,
    detect_upload_collections,
    ensure_test_cached,
    tests_from_collection,
)
from core.listening_library import ListeningTest


class DetectUploadCollectionsTests(unittest.TestCase):
    def test_listening_root_keeps_collection_and_tests(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            test = root / "雅思机经听力 Part2" / "Hampshire tour"
            test.mkdir(parents=True)
            (test / "Hampshire tour.srt").write_text("1\n", encoding="utf-8")
            (test / "audio.mp3").write_bytes(b"ID3")
            found = detect_upload_collections(root)
            self.assertEqual(found[0][0], "雅思机经听力 Part2")
            self.assertEqual(found[0][1][0][0], "Hampshire tour")

    def test_single_test_folder_uses_parent_as_collection(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            collection = Path(folder) / "雅思机经听力 Part2"
            test = collection / "Hampshire tour"
            test.mkdir(parents=True)
            (test / "Hampshire tour.srt").write_text("1\n", encoding="utf-8")
            found = detect_upload_collections(test)
            self.assertEqual(found, [("雅思机经听力 Part2", [("Hampshire tour", test)])])


class ListeningUploadTests(unittest.TestCase):
    def test_default_name_comes_from_mp3_stem(self) -> None:
        self.assertEqual(default_test_name(Path("Part2 Hampshire tour_96k.mp3")), "Part2 Hampshire tour_96k")

    def test_upload_requires_collection_files_and_name(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            audio = root / "Hampshire tour.mp3"
            subtitle = root / "script.srt"
            html = root / "answers.html"
            audio.write_bytes(b"ID3")
            subtitle.write_text("1\n", encoding="utf-8")
            html.write_text("<html></html>", encoding="utf-8")
            payload = ListeningUpload.from_fields(
                "雅思机经听力 Part2",
                "",
                audio,
                subtitle,
                html,
            )
            self.assertEqual(payload.test_name, "Hampshire tour")
            self.assertEqual(
                [name for name, _path in payload.remote_files()],
                ["Hampshire tour.mp3", "Hampshire tour.srt", "Hampshire tour.html"],
            )

    def test_rejects_missing_html(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            audio = root / "lesson.mp3"
            subtitle = root / "lesson.srt"
            audio.write_bytes(b"ID3")
            subtitle.write_text("1\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                ListeningUpload.from_fields("雅思机经听力 Part1", "lesson", audio, subtitle, None)


class LibraryMappingTests(unittest.TestCase):
    def test_remote_collection_becomes_cached_tests(self) -> None:
        tests = tests_from_collection(
            {
                "name": "雅思机经听力 Part2",
                "tests": [{"id": 8, "name": "Hampshire tour", "files": []}],
            }
        )
        self.assertEqual(len(tests), 1)
        self.assertEqual(tests[0].name, "Hampshire tour")
        self.assertEqual(tests[0].collection, "雅思机经听力 Part2")
        self.assertEqual(tests[0].remote_id, 8)
        self.assertEqual(tests[0].folder.name, "Hampshire tour")


class _FakeListeningClient:
    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files
        self.downloads: list[str] = []

    def get_listening_test(self, test_id: int) -> dict:
        return {
            "id": test_id,
            "files": [
                {
                    "path": name,
                    "size": len(data),
                    "content_hash": hashlib.sha256(data).hexdigest(),
                }
                for name, data in self.files.items()
            ],
        }

    def download_listening_file(self, test_id: int, relative_path: str, on_progress=None) -> bytes:
        data = self.files[relative_path]
        self.downloads.append(relative_path)
        if on_progress is not None:
            on_progress(0, len(data))
            mid = max(1, len(data) // 2)
            on_progress(mid, len(data))
            on_progress(len(data), len(data))
        return data


class EnsureCachedProgressTests(unittest.TestCase):
    def test_progress_tracks_bytes_for_missing_files(self) -> None:
        audio = b"ID3" + b"a" * 80
        script = b"1\n00:00:00,000 --> 00:00:01,000\nHello\n"
        client = _FakeListeningClient({"lesson.mp3": audio, "lesson.srt": script})
        seen: list[tuple[int, int]] = []
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            test = ListeningTest("lesson", root / "lesson", collection="Part1", remote_id=3)
            with patch("core.listening_cloud.cache_root", return_value=root):
                cached = ensure_test_cached(client, test, on_progress=lambda done, total: seen.append((done, total)))
            self.assertTrue((cached / "lesson.mp3").is_file())
            self.assertTrue((cached / "lesson.srt").is_file())
        total = len(audio) + len(script)
        self.assertEqual(client.downloads, ["lesson.mp3", "lesson.srt"])
        self.assertEqual(seen[0], (0, total))
        self.assertEqual(seen[-1], (total, total))
        self.assertTrue(all(done <= whole for done, whole in seen))
        self.assertEqual([done for done, _whole in seen], sorted(done for done, _whole in seen))

    def test_cached_files_skip_download_and_finish_progress(self) -> None:
        audio = b"ID3cached"
        script = b"cached script"
        client = _FakeListeningClient({"lesson.mp3": audio, "lesson.srt": script})
        seen: list[tuple[int, int]] = []
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            dest = root / "Part1" / "lesson"
            dest.mkdir(parents=True)
            (dest / "lesson.mp3").write_bytes(audio)
            (dest / "lesson.srt").write_bytes(script)
            test = ListeningTest("lesson", dest, collection="Part1", remote_id=3)
            with patch("core.listening_cloud.cache_root", return_value=root):
                ensure_test_cached(client, test, on_progress=lambda done, total: seen.append((done, total)))
        self.assertEqual(client.downloads, [])
        self.assertEqual(seen, [(0, 0), (1, 1)])


if __name__ == "__main__":
    unittest.main()
