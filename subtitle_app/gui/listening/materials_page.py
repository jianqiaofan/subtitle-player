"""资料列表标签页。

进入页面时向云端要公共听力目录。目录记在服务器数据库里，点开一套试题后再把
文件下载到本机缓存。网络失败时显示上次缓存的目录和已经下载过的试题。
"""

from __future__ import annotations

from PyQt6.QtCore import QObject, Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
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
        self._job: _CloudJob | None = None
        self.reload()

    def on_activated(self) -> None:
        self.reload()

    def current_test(self) -> ListeningTest | None:
        return self._current

    def reload(self) -> None:
        self._status.setText("正在读取云端资料…")
        self._start_job(self._load_remote, self._on_library_loaded, self._on_library_failed)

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

    def _collection_block(self, name: str, tests: list[ListeningTest]) -> QWidget:
        block = QFrame()
        block.setObjectName("shadowCard")
        layout = QVBoxLayout(block)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(6)
        title = QLabel(name)
        title.setObjectName("lessonTitle")
        layout.addWidget(title)
        if not tests:
            hint = QLabel("这个资料集里还没有试题文件夹。")
            hint.setObjectName("pageHint")
            hint.setStyleSheet("padding: 4px;")
            layout.addWidget(hint)
            return block
        for test in tests:
            layout.addWidget(self._test_link(test))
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
