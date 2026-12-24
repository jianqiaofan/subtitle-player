"""听力精听的资料库：扫描 assets/listening 下的试题文件夹。

目录约定：listening 目录的每个直接子文件夹是一个资料集（如“雅思机经听力 Part1”），
资料集里再套一层子文件夹，每个子文件夹是一套听力试题的全部资料，文件夹名就是试题名。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

AUDIO_SUFFIXES = (".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac", ".wma")


@dataclass(frozen=True)
class ListeningTest:
    """一套听力试题：名字来自文件夹名，资料都在 folder 里。"""

    name: str
    folder: Path
    collection: str = ""
    remote_id: int | None = None

    def script(self) -> Path | None:
        """练习稿：以 SRT 为准（同名 SRT 优先），没有再用 VTT / JSON。

        播放起始时间都用 SRT 里的句子时间，同目录的其它时间戳文件不参与。
        """
        for suffix in (".srt", ".vtt", ".json"):
            found = sorted(path for path in self.folder.rglob(f"*{suffix}") if path.is_file())
            if not found:
                continue
            for path in found:
                if path.stem == self.name:
                    return path
            return found[0]
        return None

    def audio(self) -> Path | None:
        for path in sorted(self.folder.rglob("*")):
            if path.is_file() and path.suffix.lower() in AUDIO_SUFFIXES:
                return path
        return None

    def html(self) -> Path | None:
        """试题和答案页：同名 HTML 优先，否则用文件夹里的第一份 HTML。"""
        return find_answers_html(self.folder, self.name)

    def files(self) -> list[Path]:
        return sorted(path for path in self.folder.rglob("*") if path.is_file())


def find_answers_html(folder: Path, preferred_name: str = "") -> Path | None:
    """在试题文件夹里找试题答案 HTML。"""
    if not folder.is_dir():
        return None
    files = sorted(path for path in folder.glob("*.html") if path.is_file())
    if not files:
        files = sorted(path for path in folder.rglob("*.html") if path.is_file())
    if preferred_name:
        for path in files:
            if path.stem == preferred_name:
                return path
    return files[0] if files else None


def collection_folders(root: Path) -> list[Path]:
    """listening 目录的直接子文件夹（资料集）。"""
    if not root.is_dir():
        return []
    return sorted(path for path in root.iterdir() if path.is_dir())


def scan_tests(root: Path) -> list[ListeningTest]:
    """所有试题：资料集里的子文件夹，名字即试题名。"""
    tests: list[ListeningTest] = []
    for collection in collection_folders(root):
        tests.extend(tests_in(collection))
    return tests


def tests_in(collection: Path) -> list[ListeningTest]:
    """一个资料集里的试题。"""
    if not collection.is_dir():
        return []
    return [ListeningTest(folder.name, folder) for folder in sorted(collection.iterdir()) if folder.is_dir()]
