"""资料列表标签页。

进入页面时向云端要公共听力目录。目录记在服务器数据库里，点开一套试题后再把
文件下载到本机缓存。网络失败时显示上次缓存的目录和已经下载过的试题。
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QObject, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.cloud_api import CloudClient
from core.config import load_config
from core.listening_cloud import (
    cached_collections,
    collections_from_library,
    fetch_library,
    tests_from_collection,
    upload_listening_files,
)
from core.listening_library import ListeningTest
from core.listening_playback import display_last_played, load_playback, mark_played, test_key
from gui.listening.page import ListeningPage
from gui.listening.upload_dialog import UploadListeningDialog


class _CloudJob(QThread):
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, work, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._work = work

    def run(self) -> None:
        try:
            self.succeeded.emit(self._work())
        except Exception as exc:
            self.failed.emit(str(exc) or "云端资料请求失败")


def listening_client() -> CloudClient:
    config = load_config()
    return CloudClient(
        config.cloud_server_url,
        config.cloud_username,
        config.cloud_password,
    )


class MaterialsPage(ListeningPage):
    """资料列表：列出云端资料集和其中的试题。"""

    testChosen = pyqtSignal(object)  # ListeningTest

    def build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 8, 24, 24)
        outer.setSpacing(12)

        toolbar = QHBoxLayout()
        hint = QLabel("精听资料")
        hint.setObjectName("lessonTitle")
        toolbar.addWidget(hint, 1)
        self._upload_btn = QPushButton("上传资料")
        self._upload_btn.setObjectName("modeTab")
        self._upload_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._upload_btn.clicked.connect(self._upload)
        toolbar.addWidget(self._upload_btn)
        self._refresh_btn = QPushButton("刷新")
        self._refresh_btn.setObjectName("modeTab")
        self._refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_btn.clicked.connect(self.reload)
        toolbar.addWidget(self._refresh_btn)
        outer.addLayout(toolbar)

        self._status = QLabel("正在读取云端资料…")
        self._status.setObjectName("pageHint")
        self._status.setWordWrap(True)
        outer.addWidget(self._status)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        host = QWidget()
        host.setObjectName("listHost")
        self._column = QWidget()
        self._column.setObjectName("listColumn")
        self._column.setMaximumWidth(820)
        self._list = QVBoxLayout(self._column)
        self._list.setContentsMargins(0, 0, 0, 0)
        self._list.setSpacing(10)
        row = QHBoxLayout(host)
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch()
        row.addWidget(self._column, 1)
        row.addStretch()
        self._scroll.setWidget(host)
        outer.addWidget(self._scroll, 1)
        self._current: ListeningTest | None = None
        self._collapsed: set[str] = set()
        self._played_at: dict[str, int] = {}
        self._progress_bars: dict[str, QProgressBar] = {}
        self._downloading_key = ""
        self._download_done = 0
        self._download_total = 0
        self._tick = QTimer(self)
        self._tick.setInterval(60 * 1000)
        self._tick.timeout.connect(self._refresh_played_labels)
        self._tick.start()
        self._job: _CloudJob | None = None
        self.reload()

    def on_activated(self) -> None:
        self._refresh_played_labels()
        self.reload()

    def _refresh_played_labels(self) -> None:
        self._played_at = load_playback()
        for label in self.findChildren(QLabel, "lastPlayed"):
            key = label.property("testKey")
            label.setText(display_last_played(self._played_at.get(key)) if key else "")

    def on_playback_started(self, _audio_path: Path) -> None:
        test = self._current
        if test is None or not (test.collection and test.name):
            return
        mark_played(test_key(test.collection, test.name))
        self._refresh_played_labels()

    def current_test(self) -> ListeningTest | None:
        return self._current

    def reload(self) -> None:
        if self._downloading_key:
            return
        self._status.setText("正在读取云端资料…")
        self._start_job(self._load_remote, self._on_library_loaded, self._on_library_failed)

    def begin_download(self, test: ListeningTest) -> None:
        self.end_download()
        self._downloading_key = test_key(test.collection, test.name)
        self._download_done = 0
        self._download_total = 0
        self._show_download_bar()

    def set_download_progress(self, done: int, total: int) -> None:
        self._download_done = max(0, done)
        self._download_total = max(0, total)
        self._show_download_bar()

    def end_download(self) -> None:
        key = self._downloading_key
        self._downloading_key = ""
        self._download_done = 0
        self._download_total = 0
        bar = self._progress_bars.get(key)
        if bar is not None:
            bar.setVisible(False)
            bar.setValue(0)

    def _show_download_bar(self) -> None:
        bar = self._progress_bars.get(self._downloading_key)
        if bar is None:
            return
        if self._download_total <= 0:
            bar.setRange(0, 0)
            bar.setFormat("下载中")
            bar.setVisible(True)
            return
        percent = max(0, min(100, int(self._download_done * 100 / self._download_total)))
        bar.setRange(0, 100)
        bar.setValue(percent)
        bar.setFormat(f"{percent}%")
        bar.setVisible(True)

    def is_downloading(self) -> bool:
        return bool(self._downloading_key)

    def _load_remote(self) -> dict:
        return fetch_library(listening_client())

    def _on_library_loaded(self, payload: object) -> None:
        data = payload if isinstance(payload, dict) else {}
        collections = []
        for collection in collections_from_library(data):
            if isinstance(collection, dict):
                name = str(collection.get("name") or "").strip()
                if name:
                    collections.append((name, tests_from_collection(collection)))
        self._render(collections, "资料来自云端公共库。点试题后会下载到本机再开始练习。")

    def _on_library_failed(self, message: str) -> None:
        cached = cached_collections()
        if cached:
            self._render(cached, f"无法连接服务器，正在显示已缓存的试题。{message}")
            return
        self._render([], f"无法读取云端资料。{message}")

    def _render(self, collections: list[tuple[str, list[ListeningTest]]], status: str) -> None:
        self._status.setText(status)
        self._played_at = load_playback()
        self._progress_bars.clear()
        while self._list.count():
            item = self._list.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        if not collections:
            empty = QLabel("还没有资料。登录后可用「上传资料」提交一套试题。")
            empty.setObjectName("pageHint")
            empty.setWordWrap(True)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._list.addWidget(empty)
            self._list.addStretch()
            return
        for name, tests in collections:
            self._list.addWidget(self._collection_block(name, tests))
        self._list.addStretch()
        if self._downloading_key:
            self._show_download_bar()

    def _test_row(self, collection: str, test: ListeningTest) -> QWidget:
        row = QWidget()
        row.setObjectName("testRow")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(self._test_link(test), 1)
        key = test_key(collection, test.name)
        bar = QProgressBar()
        bar.setObjectName("downloadBar")
        bar.setRange(0, 100)
        bar.setValue(0)
        bar.setTextVisible(True)
        bar.setFixedSize(128, 16)
        bar.setVisible(key == self._downloading_key)
        self._progress_bars[key] = bar
        layout.addWidget(bar)
        label = QLabel(display_last_played(self._played_at.get(key)))
        label.setObjectName("lastPlayed")
        label.setProperty("testKey", key)
        label.setStyleSheet(
            "QLabel#lastPlayed { background: transparent; color: #8b939e; font-size: 12px; }"
        )
        layout.addWidget(label)
        return row

    def _collection_block(self, name: str, tests: list[ListeningTest]) -> QWidget:
        block = QFrame()
        block.setObjectName("shadowCard")
        layout = QVBoxLayout(block)
        layout.setContentsMargins(18, 10, 18, 10)
        layout.setSpacing(2)

        toggle = QPushButton(name)
        toggle.setObjectName("collectionHeader")
        toggle.setCheckable(True)
        toggle.setChecked(name not in self._collapsed)
        toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        toggle.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        toggle.setStyleSheet(
            "QPushButton#collectionHeader { background: transparent; border: none;"
            " color: #2a2f36; font-size: 16px; font-weight: 600; text-align: left;"
            " padding: 6px 2px; }"
            "QPushButton#collectionHeader:hover { color: #3d6bff; }"
        )
        layout.addWidget(toggle)

        body = QWidget(block)
        body.setObjectName("collectionBody")
        body.setVisible(name not in self._collapsed)
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(6)
        if not tests:
            hint = QLabel("这个资料集里还没有试题文件夹。")
            hint.setObjectName("pageHint")
            hint.setStyleSheet("padding: 4px;")
            body_layout.addWidget(hint)
        else:
            for test in tests:
                body_layout.addWidget(self._test_row(name, test))
        layout.addWidget(body)

        def _toggle(checked: bool) -> None:
            body.setVisible(checked)
            if checked:
                self._collapsed.discard(name)
            else:
                self._collapsed.add(name)

        toggle.toggled.connect(_toggle)
        return block

    def _test_link(self, test: ListeningTest) -> QWidget:
        button = QPushButton(test.name)
        button.setObjectName("testLink")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setStyleSheet(
            "QPushButton#testLink { background: transparent; border: none; color: #3d6bff;"
            " padding: 4px 2px; text-align: left; font-size: 14px; }"
            "QPushButton#testLink:hover { text-decoration: underline; }"
        )
        button.clicked.connect(lambda _checked=False, chosen=test: self._on_test_clicked(chosen))
        return button

    def _on_test_clicked(self, test: ListeningTest) -> None:
        if self._downloading_key:
            return
        self._current = test
        self.testChosen.emit(test)

    def _upload(self) -> None:
        config = load_config()
        if not (config.cloud_username or "").strip() or not config.cloud_password:
            QMessageBox.information(self, "需要登录", "上传听力资料前，请先在字幕播放器的账号页登录。")
            return
        dialog = UploadListeningDialog(self)
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        payload = dialog.payload()
        if payload is None:
            return
        self._status.setText("正在上传资料…")
        self._start_job(
            lambda: upload_listening_files(listening_client(), payload),
            self._on_uploaded,
            self._on_upload_failed,
        )

    def _on_uploaded(self, message: object) -> None:
        QMessageBox.information(self, "上传完成", str(message))
        self.reload()

    def _on_upload_failed(self, message: str) -> None:
        QMessageBox.warning(self, "上传失败", message)
        self.reload()

    def _start_job(self, work, on_ok, on_fail) -> None:
        if self._job is not None and self._job.isRunning():
            return
        job = _CloudJob(work, self)
        job.succeeded.connect(on_ok)
        job.failed.connect(on_fail)
        self._job = job
        job.start()
