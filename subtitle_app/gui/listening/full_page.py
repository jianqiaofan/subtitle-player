"""全文泛听标签页。

上面是这一页专用的控制条（进度、起播点、语速、重复、间隔、播放、原文/译文），
下面整篇原文滚动显示。控制条只作用于本页；具体功能后面再补。
"""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from gui.listening.page import ListeningPage
from gui.listening.widgets import SentenceView


class FullListenPage(ListeningPage):
    """全文泛听：整篇句子列表 + 本页控制条。"""

    def build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_controls())

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        host = QWidget()
        host.setObjectName("listHost")
        row = QHBoxLayout(host)
        row.setContentsMargins(24, 12, 24, 24)
        row.addStretch()
        column = QWidget()
        column.setObjectName("listColumn")
        column.setMaximumWidth(820)
        self._list = QVBoxLayout(column)
        self._list.setContentsMargins(0, 0, 0, 0)
        self._list.setSpacing(12)
        self._empty = QLabel("打开带词时间的练习文件。音频可以写在文件的 audio 字段里，也可以再选一份。")
        self._empty.setWordWrap(True)
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty.setStyleSheet("color: #8b939e; background: transparent; padding: 48px;")
        self._list.addWidget(self._empty)
        self._list.addStretch()
        row.addWidget(column, 1)
        row.addStretch()
        self._scroll.setWidget(host)
        outer.addWidget(self._scroll, 1)
        self._rows: list[SentenceView] = []

    def _build_controls(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("transport")
        layout = QVBoxLayout(bar)
        layout.setContentsMargins(28, 10, 28, 10)
        layout.setSpacing(6)

        slider_row = QHBoxLayout()
        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(0, 0)
        self._slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._slider.setToolTip("播放进度")
        self._counter = QLabel("0/0")
        self._counter.setObjectName("counterLabel")
        slider_row.addWidget(self._slider, 1)
        slider_row.addWidget(self._counter)
        layout.addLayout(slider_row)

        controls = QHBoxLayout()
        controls.setSpacing(6)
        self._prev_btn = self._round_button("◀", tip="上一句")
        self._play_btn = QPushButton("▶")
        self._play_btn.setObjectName("playButton")
        self._play_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._play_btn.setToolTip("播放 / 暂停")
        self._next_btn = self._round_button("▶", tip="下一句")
        self._zh_btn = self._switch("译文", checked=False)

        self._prev_btn.clicked.connect(lambda: self._session.step(-1))
        self._play_btn.clicked.connect(self._session.toggle_play)
        self._next_btn.clicked.connect(lambda: self._session.step(1))
        self._zh_btn.toggled.connect(self._on_zh_toggled)

        controls.addStretch()
        controls.addWidget(self._prev_btn)
        controls.addWidget(self._play_btn)
        controls.addWidget(self._next_btn)
        controls.addStretch()
        controls.addWidget(self._zh_btn)
        layout.addLayout(controls)
        return bar

    def _on_zh_toggled(self, checked: bool) -> None:
        for row in self._rows:
            row.set_visibility(True, checked)

    def _round_button(self, text: str, tip: str) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("roundButton")
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setToolTip(tip)
        return button

    def _switch(self, text: str, checked: bool) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("switchButton")
        button.setCheckable(True)
        button.setChecked(checked)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    # ---- 会话信号 ----

    def on_transcript_changed(self) -> None:
        self.rebuild()
        total = len(self._session.sentences)
        self._slider.setRange(0, max(0, total - 1))
        self._slider.setValue(0)
        self._counter.setText(f"0/{total}")

    def on_current_changed(self, index: int, word_index: int | None) -> None:
        for row_index, row in enumerate(self._rows):
            row.set_playback(row_index == index, None)
        if self._rows and 0 <= index < len(self._rows):
            self._scroll.ensureWidgetVisible(self._rows[index], 0, 80)
        if self._slider.maximum() >= index >= 0:
            self._slider.blockSignals(True)
            self._slider.setValue(index)
            self._slider.blockSignals(False)
        self._counter.setText(f"{index + 1}/{len(self._rows)}")

    def on_state_changed(self, state: str) -> None:
        self._play_btn.setText("❚❚" if state == "playing" else "▶")

    def rebuild(self) -> None:
        while self._list.count():
            item = self._list.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._rows = []
        sentences = self._session.sentences
        if not sentences:
            self._list.addWidget(self._empty)
            self._list.addStretch()
            return
        for sentence in sentences:
            view = SentenceView(sentence)
            view.set_visibility(True, self._zh_btn.isChecked())
            view.clicked.connect(
                lambda word_index, index=sentence.index - 1: self._session.play_sentence(index, sentence.start)
            )
            self._rows.append(view)
            self._list.addWidget(view)
        self._list.addStretch()
