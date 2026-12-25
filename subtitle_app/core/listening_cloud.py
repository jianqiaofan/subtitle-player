"""听力精听的云端资料：拉目录、下载到本地缓存、把一套试题上传到服务器。"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from core.app_paths import listening_cache_dir
from core.cloud_api import CloudClient, CloudError
from core.listening_library import AUDIO_SUFFIXES, ListeningTest, collection_folders, tests_in

LIBRARY_NAME = "library.json"
MANIFEST_NAME = ".listening-manifest.json"
SKIP_NAMES = {".gitkeep", MANIFEST_NAME}
LISTENING_COLLECTIONS = (
    "雅思机经听力 Part1",
    "雅思机经听力 Part2",
    "雅思机经听力 Part3",
    "雅思机经听力 Part4",
)
SUBTITLE_SUFFIXES = {".srt", ".vtt", ".json"}
HTML_SUFFIXES = {".html", ".htm"}


def cache_root() -> Path:
    root = listening_cache_dir()
    root.mkdir(parents=True, exist_ok=True)
    return root


def library_snapshot_path() -> Path:
    return cache_root() / LIBRARY_NAME


def save_library_snapshot(payload: dict) -> None:
    library_snapshot_path().write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def load_library_snapshot() -> dict | None:
    path = library_snapshot_path()
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def collections_from_library(payload: dict) -> list[dict]:
    rows = payload.get("collections")
    return rows if isinstance(rows, list) else []


def tests_from_collection(collection: dict) -> list[ListeningTest]:
    name = str(collection.get("name") or "").strip()
    tests: list[ListeningTest] = []
    for item in collection.get("tests") or []:
        if not isinstance(item, dict):
            continue
        test_name = str(item.get("name") or "").strip()
        if not name or not test_name:
            continue
        remote_id = item.get("id")
        tests.append(
            ListeningTest(
                test_name,
                cache_root() / name / test_name,
                collection=name,
                remote_id=int(remote_id) if isinstance(remote_id, int) else None,
            )
        )
    return tests


def cached_collections() -> list[tuple[str, list[ListeningTest]]]:
    snapshot = load_library_snapshot()
    if snapshot is not None:
        result = []
        for collection in collections_from_library(snapshot):
            if not isinstance(collection, dict):
                continue
            name = str(collection.get("name") or "").strip()
            if name:
                result.append((name, tests_from_collection(collection)))
        if result:
            return result
    root = cache_root()
    found: list[tuple[str, list[ListeningTest]]] = []
    for collection in collection_folders(root):
        if collection.name == LIBRARY_NAME:
            continue
        tests = [
            ListeningTest(test.name, test.folder, collection=collection.name)
            for test in tests_in(collection)
        ]
        found.append((collection.name, tests))
    return found


def fetch_library(client: CloudClient) -> dict:
    payload = client.list_listening_library()
    save_library_snapshot(payload)
    return payload


def ensure_test_cached(
    client: CloudClient,
    test: ListeningTest,
    on_progress: Callable[[int, int], None] | None = None,
) -> Path:
    if test.remote_id is None:
        if test.folder.is_dir():
            return test.folder
        raise CloudError("这套试题还没有下载到本机")
    remote = client.get_listening_test(test.remote_id)
    files = remote.get("files") if isinstance(remote.get("files"), list) else []
    folder = cache_root() / (test.collection or "未分类") / test.name
    folder.mkdir(parents=True, exist_ok=True)
    wanted: dict[str, str] = {}
    pending: list[tuple[str, Path, int]] = []
    total = 0
    for item in files:
        if not isinstance(item, dict):
            continue
        relative = str(item.get("path") or "").replace("\\", "/").strip()
        digest = str(item.get("content_hash") or "")
        if not relative or relative.startswith("/") or ".." in Path(relative).parts:
            continue
        wanted[relative] = digest
        dest = folder / Path(relative)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.is_file() and digest and _file_hash(dest) == digest:
            continue
        size = _file_size(item.get("size"))
        pending.append((relative, dest, size))
        total += size
    done = 0
    if on_progress is not None:
        on_progress(0, total)
    for relative, dest, size in pending:
        def _report(got: int, file_total: int, already: int = done, expected: int = size) -> None:
            if on_progress is None:
                return
            whole = total if total > 0 else already + (file_total or expected or got)
            on_progress(already + got, whole)

        data = client.download_listening_file(test.remote_id, relative, on_progress=_report)
        dest.write_bytes(data)
        done += size if size > 0 else len(data)
        if on_progress is not None:
            on_progress(done, total if total > 0 else done)
    if on_progress is not None and not pending:
        on_progress(1, 1)
    _remove_extra_files(folder, set(wanted))
    (folder / MANIFEST_NAME).write_text(
        json.dumps({"id": test.remote_id, "files": wanted}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return folder


def _file_size(value: object) -> int:
    try:
        size = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0
    return size if size > 0 else 0


def default_test_name(audio: Path) -> str:
    return audio.stem.strip()


def validate_test_name(name: str) -> str:
    cleaned = (name or "").strip()
    if (
        not cleaned
        or len(cleaned) > 255
        or cleaned in {".", ".."}
        or "/" in cleaned
        or "\\" in cleaned
        or "\x00" in cleaned
    ):
        raise ValueError("试题名称无效")
    return cleaned


@dataclass(frozen=True)
class ListeningUpload:
    collection: str
    test_name: str
    audio: Path
    subtitle: Path
    html: Path

    @classmethod
    def from_fields(
        cls,
        collection: str,
        test_name: str,
        audio: Path | None,
        subtitle: Path | None,
        html: Path | None,
    ) -> ListeningUpload:
        chosen = (collection or "").strip()
        if chosen not in LISTENING_COLLECTIONS:
            raise ValueError("请选择资料集")
        if audio is None or not audio.is_file():
            raise ValueError("请选择 MP3 音频")
        if audio.suffix.lower() != ".mp3":
            raise ValueError("音频必须是 MP3 文件")
        if subtitle is None or not subtitle.is_file():
            raise ValueError("请选择字幕文件")
        if subtitle.suffix.lower() not in SUBTITLE_SUFFIXES:
            raise ValueError("字幕文件必须是 SRT、VTT 或 JSON")
        if html is None or not html.is_file():
            raise ValueError("请选择试题答案文件")
        if html.suffix.lower() not in HTML_SUFFIXES:
            raise ValueError("试题答案必须是 HTML 文件")
        cleaned = (test_name or "").strip() or default_test_name(audio)
        return cls(chosen, validate_test_name(cleaned), audio, subtitle, html)

    def remote_files(self) -> list[tuple[str, Path]]:
        html_suffix = ".html" if self.html.suffix.lower() == ".htm" else self.html.suffix.lower()
        return [
            (f"{self.test_name}.mp3", self.audio),
            (f"{self.test_name}{self.subtitle.suffix.lower()}", self.subtitle),
            (f"{self.test_name}{html_suffix}", self.html),
        ]


def cached_remote_id(script: Path) -> int | None:
    manifest = script.parent / MANIFEST_NAME
    if not manifest.is_file():
        return None
    try:
        payload = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    remote_id = payload.get("id") if isinstance(payload, dict) else None
    return int(remote_id) if isinstance(remote_id, int) else None


def sync_listening_script(client: CloudClient, script: Path) -> None:
    """把当前练习稿上传到云端，并更新本机缓存清单里的哈希。"""
    remote_id = cached_remote_id(script)
    if remote_id is None:
        raise CloudError("这套试题不是从云端打开的，不能同步线上文档")
    relative = script.name
    client.put_listening_file(remote_id, relative, script.read_bytes())
    manifest_path = script.parent / MANIFEST_NAME
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        payload = {"id": remote_id, "files": {}}
    if not isinstance(payload, dict):
        payload = {"id": remote_id, "files": {}}
    files = payload.get("files")
    if not isinstance(files, dict):
        files = {}
        payload["files"] = files
    payload["id"] = remote_id
    files[relative] = _file_hash(script)
    manifest_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def upload_listening_files(client: CloudClient, payload: ListeningUpload) -> str:
    client.put_listening_collection(payload.collection)
    created = client.put_listening_test(payload.collection, payload.test_name)
    test_id = int(created["id"])
    paths: list[str] = []
    for remote_name, local_path in payload.remote_files():
        client.put_listening_file(test_id, remote_name, local_path.read_bytes())
        paths.append(remote_name)
    client.keep_listening_files(test_id, paths)
    return f"已上传「{payload.collection} / {payload.test_name}」"


def upload_listening_folder(client: CloudClient, folder: Path) -> str:
    collections = detect_upload_collections(folder)
    if not collections:
        raise CloudError("这个文件夹里没有可上传的听力资料集或试题")
    uploaded_tests = 0
    uploaded_files = 0
    for collection_name, tests in collections:
        client.put_listening_collection(collection_name)
        for test_name, test_folder in tests:
            created = client.put_listening_test(collection_name, test_name)
            test_id = int(created["id"])
            paths: list[str] = []
            for path in sorted(item for item in test_folder.rglob("*") if item.is_file()):
                if path.name in SKIP_NAMES or path.name.startswith("."):
                    continue
                relative = path.relative_to(test_folder).as_posix()
                client.put_listening_file(test_id, relative, path.read_bytes())
                paths.append(relative)
                uploaded_files += 1
            client.keep_listening_files(test_id, paths)
            uploaded_tests += 1
    return f"已上传 {len(collections)} 个资料集、{uploaded_tests} 套试题、{uploaded_files} 份文件"


def detect_upload_collections(folder: Path) -> list[tuple[str, list[tuple[str, Path]]]]:
    if not folder.is_dir():
        return []
    nested = []
    for collection in collection_folders(folder):
        tests = [(test.name, test.folder) for test in tests_in(collection)]
        nested.append((collection.name, tests))
    if nested and any(_looks_like_collection(collection) for collection in collection_folders(folder)):
        return nested
    child_tests = [(test.name, test.folder) for test in tests_in(folder) if _looks_like_test(test.folder)]
    if child_tests:
        return [(folder.name, child_tests)]
    if _looks_like_test(folder):
        collection_name = folder.parent.name if folder.parent != folder else "未分类"
        return [(collection_name, [(folder.name, folder)])]
    return nested


def _looks_like_collection(folder: Path) -> bool:
    return any(_looks_like_test(test.folder) for test in tests_in(folder))


def _looks_like_test(folder: Path) -> bool:
    if not folder.is_dir():
        return False
    for path in folder.rglob("*"):
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        if suffix in {".srt", ".vtt", ".json", ".html"} or suffix in AUDIO_SUFFIXES:
            return True
    return False


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _remove_extra_files(folder: Path, keep: set[str]) -> None:
    for path in sorted(folder.rglob("*"), reverse=True):
        if path.is_dir():
            if path != folder and not any(path.iterdir()):
                path.rmdir()
            continue
        relative = path.relative_to(folder).as_posix()
        if relative == MANIFEST_NAME or relative in keep:
            continue
        path.unlink(missing_ok=True)
