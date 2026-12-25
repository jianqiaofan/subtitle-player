"""听力精听窗口：标题、四个标签页和练习稿入口。

四个标签页各自是一个独立模块：
- 资料列表（MaterialsPage）：读取云端公共听力目录，选择当前试题
- 全文泛听（FullListenPage）：整篇原文滚动播放
- 逐句精听（IntensivePage）：单句、跟读和录音回放
- 试题答案（AnswersPage）：答案与解析

选择试题后，后三页都通过同一个 ListeningSession 指向这套试题。
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QObject, Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.cloud_api import CloudError
from core.listening_cloud import ensure_test_cached
from core.listening_library import ListeningTest
from gui.listening.answers_page import AnswersPage
from gui.listening.full_page import FullListenPage
from gui.listening.intensive_page import IntensivePage
from gui.listening.materials_page import MaterialsPage, listening_client
from gui.listening.session import ListeningSession
from gui.listening.style import STYLE
from core.listening_playback import mark_played, test_key

_PAGES = (
    ("materials", "资料列表"),
    ("full", "全文泛听"),
    ("intensive", "逐句精听"),
    ("answers", "试题答案"),
)


class _DownloadJob(QThread):
    progressed = pyqtSignal(int, int)
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, test: ListeningTest, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._test = test

    def run(self) -> None:
        try:
            folder = ensure_test_cached(
                listening_client(),
                self._test,
                on_progress=lambda done, total: self.progressed.emit(done, total),
            )
        except CloudError as exc:
            self.failed.emit(str(exc) or "无法下载这套试题")
            return
        except Exception as exc:
            self.failed.emit(str(exc) or "无法下载这套试题")
            return
        self.succeeded.emit(folder)


class ListeningWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("听力精听")
        self.resize(1080, 760)
        self.setMinimumSize(860, 560)
        self.setStyleSheet(STYLE)

        self._session = ListeningSession(self)
        self._session.error.connect(self._on_session_error)

        root = QWidget()
        root.setObjectName("listeningRoot")
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_header())
        layout.addWidget(self._build_tabs())
        self._stack = QStackedWidget()
        self._pages: dict[str, object] = {
            "materials": MaterialsPage(self._session),
            "full": FullListenPage(self._session),
            "intensive": IntensivePage(self._session),
            "answers": AnswersPage(self._session),
        }
        for key, _label in _PAGES:
            self._stack.addWidget(self._pages[key])
        layout.addWidget(self._stack, 1)
        self._pages["materials"].testChosen.connect(self._on_test_chosen)
        self._download: _DownloadJob | None = None
        self._pending_test: ListeningTest | None = None

    def open_paths(self, paths: list[Path]) -> None:
        jsons = [path for path in paths if path.suffix.lower() in {".json", ".srt", ".vtt"} and path.is_file()]
        audios = [
            path
            for path in paths
            if path.suffix.lower() in {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac", ".wma"}
            and path.is_file()
        ]
        if not jsons:
            return
        if self._session.load(jsons[0], audios[0] if audios else None):
            self._title.setText(self._session.transcript.title)
            self.setWindowTitle(self._session.transcript.title)

    def _build_header(self) -> QWidget:
        bar = QWidget()
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(22, 16, 22, 8)
        self._title = QLabel("听力精听")
        self._title.setObjectName("lessonTitle")
        layout.addWidget(self._title, 1)
        return bar

    def _build_tabs(self) -> QWidget:
        wrap = QWidget()
        outer = QHBoxLayout(wrap)
        outer.setContentsMargins(0, 4, 0, 8)
        outer.addStretch()
        host = QWidget()
        host.setObjectName("tabHost")
        row = QHBoxLayout(host)
        row.setContentsMargins(4, 4, 4, 4)
        row.setSpacing(2)
        self._tab_group = QButtonGroup(self)
        self._tab_group.setExclusive(True)
        self._tab_buttons: list[QPushButton] = []
        for index, (_key, label) in enumerate(_PAGES):
            button = QPushButton(label)
            button.setObjectName("modeTab")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setChecked(index == 0)
            self._tab_group.addButton(button, index)
            row.addWidget(button)
            self._tab_buttons.append(button)
        outer.addWidget(host)
        outer.addStretch()
        self._tab_group.idClicked.connect(self._on_tab)
        return wrap

    def _on_tab(self, index: int) -> None:
        self._stack.setCurrentIndex(index)
        key, _label = _PAGES[index]
        if key != "materials":
            self._session.pause()
        self._pages[key].on_activated()

    def _on_test_chosen(self, test) -> None:
        if self._download is not None and self._download.isRunning():
            return
        answer = QMessageBox.question(
            self,
            "开始练习",
            f"是否开始练习「{test.name}」？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        materials = self._pages["materials"]
        materials.begin_download(test)
        self._pending_test = test
        job = _DownloadJob(test, self)
        job.progressed.connect(materials.set_download_progress)
        job.succeeded.connect(self._on_test_downloaded)
        job.failed.connect(self._on_test_download_failed)
        self._download = job
        job.start()

    def _on_test_downloaded(self, folder: object) -> None:
        test = self._pending_test
        self._pending_test = None
        self._pages["materials"].end_download()
        if test is None or not isinstance(folder, Path):
            return
        self._open_cached_test(test, folder)

    def _on_test_download_failed(self, message: str) -> None:
        test = self._pending_test
        self._pending_test = None
        self._pages["materials"].end_download()
        if test is not None and test.folder.is_dir() and test.script() is not None:
            self._open_cached_test(test, test.folder)
            return
        QMessageBox.warning(self, "无法开始", message or "无法下载这套试题")

    def _open_cached_test(self, test: ListeningTest, folder: Path) -> None:
        test = ListeningTest(test.name, folder, collection=test.collection, remote_id=test.remote_id)
        script = test.script()
        if script is None:
            QMessageBox.warning(self, "无法开始", f"「{test.name}」里没有找到练习稿（JSON / SRT / VTT 文件）。")
            return
        if not self._session.load(script, test.audio()):
            return
        mark_played(test_key(test.collection, test.name))
        self._pages["materials"].on_playback_started(self._session.audio_path)
        self._title.setText(self._session.transcript.title)
        self.setWindowTitle(self._session.transcript.title)
        self._switch_page("full")

    def _switch_page(self, key: str) -> None:
        for index, (page_key, _label) in enumerate(_PAGES):
            if page_key == key:
                self._tab_buttons[index].setChecked(True)
                self._stack.setCurrentIndex(index)
                self._pages[key].on_activated()
                return

    def _on_session_error(self, message: str) -> None:
        QMessageBox.warning(self, "无法打开", message)

    def closeEvent(self, event) -> None:
        self._session.stop_all()
        super().closeEvent(event)
