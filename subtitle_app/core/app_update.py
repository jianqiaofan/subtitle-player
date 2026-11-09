"""检查、下载并准备 Windows 安装包更新。规则与安卓版清单一致。"""

from __future__ import annotations

import hashlib
import http.client
import json
import re
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from core.app_paths import app_dir
from core.app_version import VERSION_CODE

MANIFEST_URL = "https://subtitle.gcsfg.work/releases/latest-windows.json"
OFFICIAL_HOST = "subtitle.gcsfg.work"
RELEASES_PREFIX = "/releases/"
APP_EXE_NAME = "字幕播放器.exe"
CONNECT_TIMEOUT_SECONDS = 15
READ_TIMEOUT_SECONDS = 10 * 60
MANIFEST_READ_TIMEOUT_SECONDS = 60
READ_IDLE_SECONDS = 2

MSG_UP_TO_DATE = "已是最新版本"
MSG_UNRECOGNIZED = "版本说明无法识别。"
MSG_BAD_URL = "更新地址无效，已取消下载。"
MSG_DAMAGED = "更新包损坏"
MSG_UNREACHABLE = "无法连接服务器。"
MSG_NOT_WRITABLE = "无法写入安装目录"
MSG_SOURCE = "当前从源码运行，不会覆盖程序目录。请拉取新代码，或使用安装包。"
MSG_CAN_INSTALL = "可以安装这个更新。"
MSG_LAUNCH_FAILED = "无法启动更新程序。"

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

# 由当前程序写到临时目录再启动。不从服务器下载。
APPLY_UPDATE_SCRIPT = r"""# 等待播放器退出后，用改名替换安装目录。失败则改回旧文件。
param(
    [Parameter(Mandatory = $true)][string]$AppDir,
    [Parameter(Mandatory = $true)][string]$Stage,
    [Parameter(Mandatory = $true)][int]$ProcessId
)
$ErrorActionPreference = "Stop"
$log = Join-Path $env:TEMP "subtitle-player-update\apply.log"
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $log) | Out-Null
function Write-Log([string]$Message) {
    Add-Content -LiteralPath $log -Value ((Get-Date -Format "HH:mm:ss ") + $Message) -Encoding UTF8
}
function Restore-ItemName([string]$Leaf) {
    $prev = Join-Path $AppDir ($Leaf + ".prev")
    $dest = Join-Path $AppDir $Leaf
    if (-not (Test-Path -LiteralPath $prev)) { return }
    if (Test-Path -LiteralPath $dest) {
        Remove-Item -LiteralPath $dest -Recurse -Force
    }
    Rename-Item -LiteralPath $prev -NewName $Leaf
}
function Start-Player {
    $exe = Join-Path $AppDir "字幕播放器.exe"
    if (Test-Path -LiteralPath $exe) {
        Start-Process -FilePath $exe -WorkingDirectory $AppDir | Out-Null
    }
}

$deadline = (Get-Date).AddSeconds(60)
while ($true) {
    $running = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
    if (-not $running) { break }
    if ((Get-Date) -gt $deadline) {
        Write-Log "进程仍在运行，已取消替换"
        exit 1
    }
    Start-Sleep -Milliseconds 300
}

$swappedInternal = $false
$swappedExe = $false
try {
    $prevInternal = Join-Path $AppDir "_internal.prev"
    if (Test-Path -LiteralPath $prevInternal) {
        Remove-Item -LiteralPath $prevInternal -Recurse -Force
    }
    $currentInternal = Join-Path $AppDir "_internal"
    if (Test-Path -LiteralPath $currentInternal) {
        Rename-Item -LiteralPath $currentInternal -NewName "_internal.prev"
        $swappedInternal = $true
    }
    Move-Item -LiteralPath (Join-Path $Stage "_internal") -Destination $currentInternal

    $exeLeaf = "字幕播放器.exe"
    $prevExe = Join-Path $AppDir ($exeLeaf + ".prev")
    if (Test-Path -LiteralPath $prevExe) {
        Remove-Item -LiteralPath $prevExe -Force
    }
    $currentExe = Join-Path $AppDir $exeLeaf
    if (Test-Path -LiteralPath $currentExe) {
        Rename-Item -LiteralPath $currentExe -NewName ($exeLeaf + ".prev")
        $swappedExe = $true
    }
    Copy-Item -LiteralPath (Join-Path $Stage $exeLeaf) -Destination $currentExe -Force

    foreach ($extra in @("ffmpeg", "使用说明.txt", "config.json.example")) {
        $src = Join-Path $Stage $extra
        if (-not (Test-Path -LiteralPath $src)) { continue }
        $dest = Join-Path $AppDir $extra
        $destNew = Join-Path $AppDir ($extra + ".new")
        if (Test-Path -LiteralPath $destNew) {
            Remove-Item -LiteralPath $destNew -Recurse -Force
        }
        Copy-Item -LiteralPath $src -Destination $destNew -Recurse -Force
        if (Test-Path -LiteralPath $dest) {
            Remove-Item -LiteralPath $dest -Recurse -Force
        }
        Rename-Item -LiteralPath $destNew -NewName $extra
    }
} catch {
    Write-Log ("替换失败: " + $_)
    if ($swappedExe) { Restore-ItemName "字幕播放器.exe" }
    if ($swappedInternal) { Restore-ItemName "_internal" }
    Start-Player
    exit 1
}

$started = Start-Process -FilePath (Join-Path $AppDir "字幕播放器.exe") -WorkingDirectory $AppDir -PassThru
Start-Sleep -Seconds 5
if ($null -ne $started) { $started.Refresh() }
$alive = $false
if ($null -ne $started) {
    $alive = -not $started.HasExited
}
if (-not $alive) {
    Write-Log "新版本启动失败，正在恢复"
    Restore-ItemName "字幕播放器.exe"
    Restore-ItemName "_internal"
    Start-Player
    exit 1
}

Remove-Item -LiteralPath (Join-Path $AppDir "_internal.prev") -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath (Join-Path $AppDir "字幕播放器.exe.prev") -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $Stage -Recurse -Force -ErrorAction SilentlyContinue
Write-Log "更新完成"
exit 0
"""


class UpdateError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class UpdateCancelled(Exception):
    pass


@dataclass(frozen=True)
class ReleaseManifest:
    version_code: int
    version_name: str
    url: str
    sha256: str
    notes: str


@dataclass(frozen=True)
class UpdateDecision:
    kind: str
    message: str
    should_auto_prompt: bool


@dataclass(frozen=True)
class PreparedInstall:
    script_path: Path
    app_directory: Path
    stage_dir: Path


def update_state_path() -> Path:
    return app_dir() / "update_state.json"


def sha256_is_valid(value: str) -> bool:
    return bool(_SHA256_RE.fullmatch((value or "").strip().lower()))


def _version_code(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float) and value.is_integer() and value >= 0:
        return int(value)
    return None


def parse_manifest(payload: object) -> ReleaseManifest:
    if not isinstance(payload, dict):
        raise UpdateError(MSG_UNRECOGNIZED)
    version_code = _version_code(payload.get("versionCode"))
    version_name = payload.get("versionName")
    url = payload.get("url")
    sha256 = payload.get("sha256")
    notes = payload.get("notes", "")
    if (
        version_code is None
        or not isinstance(version_name, str)
        or not isinstance(url, str)
        or not isinstance(sha256, str)
        or not isinstance(notes, str)
    ):
        raise UpdateError(MSG_UNRECOGNIZED)
    return ReleaseManifest(
        version_code=version_code,
        version_name=version_name,
        url=url.strip(),
        sha256=sha256.strip().lower(),
        notes=notes,
    )


def decide_update(local_code: int, prompted_code: int, manifest: ReleaseManifest) -> UpdateDecision:
    newer = manifest.version_code > local_code
    if not sha256_is_valid(manifest.sha256):
        if newer:
            return UpdateDecision("unrecognized", MSG_UNRECOGNIZED, False)
        return UpdateDecision("up_to_date", MSG_UP_TO_DATE, False)
    if not newer:
        return UpdateDecision("up_to_date", MSG_UP_TO_DATE, False)
    note = manifest.notes.strip() or MSG_CAN_INSTALL
    return UpdateDecision(
        "available",
        note,
        manifest.version_code > prompted_code,
    )


def validate_package_url(url: str) -> None:
    """安装包地址必须是官方 /releases/ 下的 https zip，且不带账号、端口或跳转参数。"""
    try:
        parts = urlsplit(url.strip())
    except ValueError as exc:
        raise UpdateError(MSG_BAD_URL) from exc
    if parts.scheme != "https" or parts.hostname != OFFICIAL_HOST:
        raise UpdateError(MSG_BAD_URL)
    if parts.username or parts.password or parts.port is not None:
        raise UpdateError(MSG_BAD_URL)
    if parts.query or parts.fragment or "\\" in url:
        raise UpdateError(MSG_BAD_URL)
    path = parts.path or ""
    if not path.startswith(RELEASES_PREFIX):
        raise UpdateError(MSG_BAD_URL)
    rest = path[len(RELEASES_PREFIX) :]
    if not rest or rest.endswith("/"):
        raise UpdateError(MSG_BAD_URL)
    if any(segment in ("", ".", "..") for segment in rest.split("/")):
        raise UpdateError(MSG_BAD_URL)
    if not rest.lower().endswith(".zip"):
        raise UpdateError(MSG_BAD_URL)


def read_prompted_version(path: Path) -> int:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError):
        return 0
    if not isinstance(payload, dict):
        return 0
    version_code = _version_code(payload.get("promptedVersionCode"))
    return version_code or 0


def write_prompted_version(path: Path, version_code: int) -> None:
    if version_code <= read_prompted_version(path):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"promptedVersionCode": version_code}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def http_status_message(status: int) -> str:
    return f"{MSG_UNREACHABLE}（HTTP {status}）"


def update_temp_dir() -> Path:
    path = Path(tempfile_dir()) / "subtitle-player-update"
    path.mkdir(parents=True, exist_ok=True)
    return path


def tempfile_dir() -> str:
    import tempfile

    return tempfile.gettempdir()


def _open_https(url: str) -> tuple[http.client.HTTPSConnection, http.client.HTTPResponse]:
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.query or parts.fragment:
        raise UpdateError(MSG_BAD_URL)
    conn = http.client.HTTPSConnection(
        parts.hostname,
        timeout=CONNECT_TIMEOUT_SECONDS,
        context=ssl.create_default_context(),
    )
    try:
        conn.request(
            "GET",
            parts.path,
            headers={"User-Agent": "subtitle-player", "Accept": "*/*"},
        )
        response = conn.getresponse()
    except UpdateError:
        conn.close()
        raise
    except Exception as exc:
        conn.close()
        raise UpdateError(MSG_UNREACHABLE) from exc
    if 300 <= response.status <= 399:
        conn.close()
        raise UpdateError(MSG_BAD_URL)
    if response.status != 200:
        status = response.status
        conn.close()
        raise UpdateError(http_status_message(status))
    if conn.sock is not None:
        conn.sock.settimeout(READ_IDLE_SECONDS)
    return conn, response


def _read_limited(response: http.client.HTTPResponse, read_timeout: float) -> bytes:
    deadline = time.monotonic() + read_timeout
    chunks: list[bytes] = []
    while True:
        try:
            chunk = response.read(64 * 1024)
        except (TimeoutError, socket.timeout):
            if time.monotonic() > deadline:
                raise UpdateError(MSG_UNREACHABLE) from None
            continue
        if not chunk:
            return b"".join(chunks)
        deadline = time.monotonic() + read_timeout
        chunks.append(chunk)


def fetch_manifest() -> ReleaseManifest:
    conn: http.client.HTTPSConnection | None = None
    try:
        conn, response = _open_https(MANIFEST_URL)
        body = _read_limited(response, MANIFEST_READ_TIMEOUT_SECONDS)
    except UpdateError:
        raise
    except Exception as exc:
        raise UpdateError(MSG_UNREACHABLE) from exc
    finally:
        if conn is not None:
            conn.close()
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise UpdateError(MSG_UNRECOGNIZED) from exc
    return parse_manifest(payload)


def download_release_package(
    manifest: ReleaseManifest,
    on_progress: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    validate_package_url(manifest.url)
    if not sha256_is_valid(manifest.sha256):
        raise UpdateError(MSG_UNRECOGNIZED)
    dest = update_temp_dir() / f"update-{manifest.version_code}-{manifest.sha256}.zip"
    if dest.is_file():
        if sha256_file(dest) == manifest.sha256:
            size = dest.stat().st_size
            if on_progress is not None:
                on_progress(size, size)
            return dest
        dest.unlink()
    partial = dest.with_name(dest.name + ".part")
    conn: http.client.HTTPSConnection | None = None
    try:
        conn, response = _open_https(manifest.url)
        total = _content_length(response)
        downloaded = 0
        deadline = time.monotonic() + READ_TIMEOUT_SECONDS
        with partial.open("wb") as handle:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise UpdateCancelled()
                try:
                    chunk = response.read(256 * 1024)
                except (TimeoutError, socket.timeout):
                    if time.monotonic() > deadline:
                        raise UpdateError(MSG_UNREACHABLE) from None
                    continue
                if not chunk:
                    break
                deadline = time.monotonic() + READ_TIMEOUT_SECONDS
                handle.write(chunk)
                downloaded += len(chunk)
                if on_progress is not None:
                    on_progress(downloaded, total)
        if cancel_event is not None and cancel_event.is_set():
            raise UpdateCancelled()
        if sha256_file(partial) != manifest.sha256:
            raise UpdateError(MSG_DAMAGED)
        partial.replace(dest)
        return dest
    except UpdateCancelled:
        partial.unlink(missing_ok=True)
        raise
    except UpdateError:
        partial.unlink(missing_ok=True)
        raise
    except Exception as exc:
        partial.unlink(missing_ok=True)
        raise UpdateError(MSG_UNREACHABLE) from exc
    finally:
        if conn is not None:
            conn.close()


def _content_length(response: http.client.HTTPResponse) -> int:
    raw = response.getheader("Content-Length")
    if not raw:
        return 0
    try:
        size = int(raw)
    except ValueError:
        return 0
    return size if size > 0 else 0


def zip_entry_is_unsafe(name: str) -> bool:
    if not name or "\\" in name or ":" in name:
        return True
    if name.startswith("/") or name.startswith("\\"):
        return True
    parts = [part for part in name.split("/") if part != ""]
    if not parts:
        return True
    return any(part in (".", "..") for part in parts)


def safe_extract_update(zip_path: Path, stage: Path) -> None:
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    try:
        with zipfile.ZipFile(zip_path) as archive:
            stage_root = stage.resolve()
            for info in archive.infolist():
                if zip_entry_is_unsafe(info.filename):
                    raise UpdateError(MSG_DAMAGED)
                target = (stage / info.filename).resolve()
                if target != stage_root and stage_root not in target.parents:
                    raise UpdateError(MSG_DAMAGED)
            archive.extractall(stage)
        exe = stage / APP_EXE_NAME
        internal = stage / "_internal"
        if not exe.is_file() or not internal.is_dir():
            raise UpdateError(MSG_DAMAGED)
    except UpdateError:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    except (zipfile.BadZipFile, OSError) as exc:
        shutil.rmtree(stage, ignore_errors=True)
        raise UpdateError(MSG_DAMAGED) from exc


def ensure_install_dir_writable(folder: Path) -> None:
    probe = folder / ".update-write-probe"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        raise UpdateError(MSG_NOT_WRITABLE) from exc


def prepare_install(zip_path: Path, version_code: int, app_directory: Path) -> PreparedInstall:
    ensure_install_dir_writable(app_directory)
    stage = zip_path.parent / f"stage-{version_code}"
    safe_extract_update(zip_path, stage)
    script_path = zip_path.parent / f"apply-update-{version_code}.ps1"
    script_path.write_text(APPLY_UPDATE_SCRIPT, encoding="utf-8-sig")
    return PreparedInstall(script_path, app_directory, stage)


def launch_prepared_install(plan: PreparedInstall, process_id: int) -> None:
    command = [
        "powershell.exe",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(plan.script_path),
        "-AppDir",
        str(plan.app_directory),
        "-Stage",
        str(plan.stage_dir),
        "-ProcessId",
        str(process_id),
    ]
    flags = 0
    if sys.platform == "win32":
        flags = (
            subprocess.DETACHED_PROCESS
            | subprocess.CREATE_NEW_PROCESS_GROUP
            | subprocess.CREATE_BREAKAWAY_FROM_JOB
        )
    try:
        subprocess.Popen(
            command,
            creationflags=flags,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        if not flags:
            raise UpdateError(MSG_LAUNCH_FAILED) from None
        try:
            subprocess.Popen(
                command,
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
                close_fds=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            raise UpdateError(MSG_LAUNCH_FAILED) from exc


def local_version_code() -> int:
    return VERSION_CODE
