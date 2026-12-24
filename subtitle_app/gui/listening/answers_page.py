"""试题答案标签页。

打开当前试题文件夹里的 HTML，把试题和答案原样显示在这一页。
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QVBoxLayout

from core.listening_library import find_answers_html
from gui.listening.exam_browser import ExamBrowser
from gui.listening.page import ListeningPage


class AnswersPage(ListeningPage):
    """试题答案：展示当前试题文件夹中的 HTML。"""

    def build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self._loaded: Path | None = None
        self._empty = QLabel("打开练习材料后，这里会显示试题和答案。")
        self._empty.setObjectName("pageHint")
        self._empty.setWordWrap(True)
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._browser = ExamBrowser()
        outer.addWidget(self._browser, 1)
        outer.addWidget(self._empty, 1)
        self._show_html()

    def on_activated(self) -> None:
        self._show_html()

    def on_transcript_changed(self) -> None:
        self._loaded = None
        self._show_html()

    def _show_html(self) -> None:
        path = self._answers_html()
        if path is None:
            self._browser.hide()
            self._empty.setText(
                "打开练习材料后，这里会显示试题和答案。"
                if self._session.transcript_path is None
                else "这套试题文件夹里没有找到 HTML 试题文件。"
            )
            self._empty.show()
            self._loaded = None
            return
        self._empty.hide()
        self._browser.show()
        if self._loaded == path:
            return
        self._browser.load_file(path)
        self._loaded = path

    def _answers_html(self) -> Path | None:
        script = self._session.transcript_path
        if script is None:
            return None
        folder = script.parent
        return find_answers_html(folder, folder.name)
