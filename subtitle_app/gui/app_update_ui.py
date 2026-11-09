"""播放器里的检查更新：静默自动检查，以及设置菜单里的手动检查。"""

from __future__ import annotations

import os
import threading

from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import QApplication, QMessageBox, QProgressDialog

from core.app_paths import app_dir, is_frozen
from core.app_update import (
    MSG_CAN_INSTALL,
    MSG_SOURCE,
    MSG_UNREACHABLE,
    MSG_UP_TO_DATE,
    PreparedInstall,
    ReleaseManifest,
    UpdateCancelled,
    UpdateError,
    decide_update,
    download_release_package,
    ensure_install_dir_writable,
    fetch_manifest,
    launch_prepared_install,
    local_version_code,
    prepare_install,
    read_prompted_version,
    update_state_path,
    validate_package_url,
    write_prompted_version,
)

_ACTION_LABEL = "检查更新"


def run_update_check(parent, action, *, automatic: bool) -> None:
    if getattr(parent, "_update_busy", False):
        return
    parent._update_busy = True
    _set_action(action, "正在检查更新", False)

    class _CheckThread(QThread):
        succeeded = pyqtSignal(object)
        failed = pyqtSignal(str)

        def run(self) -> None:
            try:
                manifest = fetch_manifest()
                decision = decide_update(
                    local_version_code(),
                    read_prompted_version(update_state_path()),
                    manifest,
                )
                self.succeeded.emit((decision, manifest))
            except UpdateError as exc:
                self.failed.emit(exc.message)
            except Exception:
                self.failed.emit(MSG_UNREACHABLE)

    thread = _CheckThread(parent)
    parent._update_thread = thread

    def restore() -> None:
        parent._update_busy = False
        _set_action(action, _ACTION_LABEL, True)

    def on_fail(message: str) -> None:
        restore()
        if not automatic:
            QMessageBox.warning(parent, _ACTION_LABEL, message)

    def on_ok(payload: object) -> None:
        decision, manifest = payload
        restore()
        if decision.kind == "unrecognized":
            if not automatic:
                QMessageBox.warning(parent, _ACTION_LABEL, decision.message)
            return
        if decision.kind != "available":
            if not automatic:
                QMessageBox.information(parent, _ACTION_LABEL, MSG_UP_TO_DATE)
            return
        if automatic and not decision.should_auto_prompt:
            return
        try:
            write_prompted_version(update_state_path(), manifest.version_code)
        except OSError:
            pass
        _offer_install(parent, action, manifest, decision.message)

    thread.succeeded.connect(on_ok)
    thread.failed.connect(on_fail)
    thread.start()


def _offer_install(parent, action, manifest: ReleaseManifest, notes: str) -> None:
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Information)
    box.setWindowTitle(f"发现新版本 {manifest.version_name}")
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(notes.strip() or MSG_CAN_INSTALL)
    install = box.addButton("下载并安装", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("以后再说", QMessageBox.ButtonRole.RejectRole)
    box.exec()
    if box.clickedButton() is not install:
        return
    if not is_frozen():
        QMessageBox.information(parent, _ACTION_LABEL, MSG_SOURCE)
        return
    try:
        validate_package_url(manifest.url)
        ensure_install_dir_writable(app_dir())
    except UpdateError as exc:
        QMessageBox.warning(parent, _ACTION_LABEL, exc.message)
        return
    _start_download(parent, action, manifest)


def _start_download(parent, action, manifest: ReleaseManifest) -> None:
    parent._update_busy = True
    _set_action(action, "正在下载", False)
    cancel_event = threading.Event()
    closing = {"value": False}
    progress = QProgressDialog("正在下载更新…", "取消", 0, 0, parent)
    progress.setWindowTitle("正在下载")
    progress.setWindowModality(Qt.WindowModality.ApplicationModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    progress.setValue(0)

    def on_cancel() -> None:
        if not closing["value"]:
            cancel_event.set()

    progress.canceled.connect(on_cancel)
    progress.show()

    class _DownloadThread(QThread):
        progressed = pyqtSignal(int, int)
        succeeded = pyqtSignal(object)
        failed = pyqtSignal(str)
        cancelled = pyqtSignal()

        def run(self) -> None:
            try:
                zip_path = download_release_package(
                    manifest,
                    on_progress=lambda done, total: self.progressed.emit(done, total),
                    cancel_event=cancel_event,
                )
                if cancel_event.is_set():
                    self.cancelled.emit()
                    return
                plan = prepare_install(zip_path, manifest.version_code, app_dir())
                self.succeeded.emit(plan)
            except UpdateCancelled:
                self.cancelled.emit()
            except UpdateError as exc:
                self.failed.emit(exc.message)
            except Exception:
                self.failed.emit(MSG_UNREACHABLE)

    thread = _DownloadThread(parent)
    parent._update_thread = thread

    def restore() -> None:
        closing["value"] = True
        progress.close()
        parent._update_busy = False
        _set_action(action, _ACTION_LABEL, True)

    def on_progress(done: int, total: int) -> None:
        progress.setLabelText(_progress_text(done, total))
        if total > 0:
            progress.setMaximum(total)
            progress.setValue(min(done, total))

    def on_fail(message: str) -> None:
        restore()
        QMessageBox.warning(parent, _ACTION_LABEL, message)

    def on_cancelled() -> None:
        restore()

    def on_ok(plan: object) -> None:
        if not isinstance(plan, PreparedInstall):
            on_fail(MSG_UNREACHABLE)
            return
        try:
            launch_prepared_install(plan, os.getpid())
        except UpdateError as exc:
            on_fail(exc.message)
            return
        closing["value"] = True
        progress.close()
        parent._closing_for_update = True
        QTimer.singleShot(0, QApplication.quit)

    thread.progressed.connect(on_progress)
    thread.failed.connect(on_fail)
    thread.cancelled.connect(on_cancelled)
    thread.succeeded.connect(on_ok)
    thread.start()


def _set_action(action, text: str, enabled: bool) -> None:
    action.setText(text)
    action.setEnabled(enabled)


def _progress_text(done: int, total: int) -> str:
    if total > 0:
        return f"已下载 {_format_size(done)} / {_format_size(total)}"
    return f"已下载 {_format_size(done)}"


def _format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"
