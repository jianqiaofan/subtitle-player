"""资料列表标签页。

进入页面时扫描 assets/listening：每个直接子文件夹是一个资料集，资料集里的子文件夹
是一套试题。点试题名会询问是否开始练习，确认后窗口切到“全文泛听”，这一套试题
成为当前试题，全文泛听、逐句精听、试题答案都指向它。
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.app_paths import listening_root
from core.listening_library import ListeningTest, collection_folders, tests_in
from gui.listening.page import ListeningPage


class MaterialsPage(ListeningPage):
    """资料列表：列出资料集和其中的试题。"""

    testChosen = pyqtSignal(object)  # ListeningTest

    def build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 8, 24, 24)
        outer.setSpacing(12)

        toolbar = QHBoxLayout()
        hint = QLabel("精听资料")
        hint.setObjectName("lessonTitle")
        toolbar.addWidget(hint, 1)
        self._refresh_btn = QPushButton("刷新")
        self._refresh_btn.setObjectName("modeTab")
        self._refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_btn.clicked.connect(self.reload)
        toolbar.addWidget(self._refresh_btn)
        outer.addLayout(toolbar)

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
        self.reload()

    def on_activated(self) -> None:
        self.reload()

    def current_test(self) -> ListeningTest | None:
        return self._current

    def reload(self) -> None:
        while self._list.count():
            item = self._list.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        root = listening_root()
        collections = collection_folders(root)
        if not collections:
            empty = QLabel(f"还没有资料。把听力资料放到 {root} 下的资料集文件夹里。")
            empty.setObjectName("pageHint")
            empty.setWordWrap(True)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._list.addWidget(empty)
            self._list.addStretch()
            return
        for collection in collections:
            self._list.addWidget(self._collection_block(collection))
        self._list.addStretch()

    def _collection_block(self, collection: Path) -> QWidget:
        block = QFrame()
        block.setObjectName("shadowCard")
        layout = QVBoxLayout(block)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(6)
        title = QLabel(collection.name)
        title.setObjectName("lessonTitle")
        layout.addWidget(title)
        tests = tests_in(collection)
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
