"""听力云端资料：识别上传文件夹，并把目录还原成试题。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.listening_cloud import (
    ListeningUpload,
    default_test_name,
    detect_upload_collections,
    tests_from_collection,
)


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


if __name__ == "__main__":
    unittest.main()
