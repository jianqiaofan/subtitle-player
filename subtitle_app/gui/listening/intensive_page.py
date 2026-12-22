"""逐句精听标签页。

一次只显示一句：可以播原文、跟读录音、回放自己的录音，并逐句前进。
更细的对比和评分后面再补。
"""

from __future__ import annotations

import time
from pathlib import Path

from PyQt6.QtCore import QSize, Qt, QUrl
from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from gui.listening.page import ListeningPage
from gui.listening.recorder import MicRecorder
from gui.listening.widgets import SentenceView, action_icon

_VOICE_PEAK = 0.06


class IntensivePage(ListeningPage):
    """逐句精听：单句展示、跟读录音、录音回放。"""

    def build(self) -> None:
        self._recordings: dict[int, Path] = {}
        self._record_player = QMediaPlayer(self)
        self._record_audio = QAudioOutput(self)
        self._record_player.setAudioOutput(self._record_audio)
        self._recorder = MicRecorder(self)
        self._recorder.failed.connect(self._on_record_failed)
        self._recorder.finished.connect(self._on_recorded)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 12, 24, 12)
        outer.addStretch(1)
        card = QFrame()
        card.setObjectName("shadowCard")
        card.setMaximumWidth(720)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(36, 28, 36, 22)
        layout.setSpacing(8)
        self._view_host = QVBoxLayout()
        layout.addLayout(self._view_host)
        self._view: SentenceView | None = None

        actions = QHBoxLayout()
        actions.setSpacing(28)
        actions.addStretch()
        self._original_btn, self._original_caption = self._action("play", "原文录音", big=False)
        self._mic_btn, self._mic_caption = self._action("mic", "开始跟读", big=True)
        self._mine_btn, self._mine_caption = self._action("wave", "我的录音", big=False)
        self._original_btn.clicked.connect(self._play_original)
        self._mic_btn.clicked.connect(self._toggle_record)
        self._mine_btn.clicked.connect(self._play_mine)
        actions.addLayout(self._stack_action(self._original_btn, self._original_caption))
        actions.addLayout(self._stack_action(self._mic_btn, self._mic_caption))
        actions.addLayout(self._stack_action(self._mine_btn, self._mine_caption))
        actions.addStretch()
        layout.addSpacing(12)
        layout.addLayout(actions)
        self._error = QLabel("")
        self._error.setObjectName("errorHint")
        self._error.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._error.setWordWrap(True)
        layout.addWidget(self._error)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(card)
        row.addStretch()
        outer.addLayout(row)
        outer.addStretch(2)
        self._sync()

    # ---- 界面小件 ----

    def _action(self, kind: str, caption: str, big: bool) -> tuple[QPushButton, QLabel]:
        button = QPushButton()
        button.setObjectName("micButton" if big else "shadowSide")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        icon_px = 26 if big else 18
        button.setIcon(action_icon(kind, icon_px, "#ffffff" if big else "#5d6772"))
        button.setIconSize(QSize(icon_px, icon_px))
        if not big:
            button.setFixedSize(44, 44)
            button.setStyleSheet(
                "QPushButton { background: white; border: 1px solid #e1e6ee; border-radius: 22px; }"
                "QPushButton:disabled { background: #f7f8fb; }"
            )
        label = QLabel(caption)
        label.setObjectName("shadowCaption")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        return button, label

    @staticmethod
    def _stack_action(button: QPushButton, label: QLabel) -> QVBoxLayout:
        layout = QVBoxLayout()
        layout.setSpacing(6)
        layout.addWidget(button, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(label)
        return layout

    # ---- 会话信号 ----

    def on_transcript_changed(self) -> None:
        self._recordings.clear()
        self.rebuild()
        self._sync()

    def on_current_changed(self, index: int, word_index: int | None) -> None:
        if self._view is not None and self._view.sentence.index - 1 != index:
            self.rebuild()
        if self._view is not None:
            self._view.set_playback(True, word_index)
        self._sync()

    def on_state_changed(self, state: str) -> None:
        self._sync()

    def rebuild(self) -> None:
        while self._view_host.count():
            item = self._view_host.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._view = None
        sentence = self._session.sentence(self._session.current)
        if sentence is None:
            return
        view = SentenceView(sentence, show_index=False, center=True, font_px=18)
        view.clicked.connect(
            lambda word_index, index=self._session.current: self._session.play_sentence(index, sentence.start, lock=True)
        )
        self._view = view
        self._view_host.addWidget(view)

    # ---- 按钮 ----

    def _play_original(self) -> None:
        if self._recorder.recording:
            return
        self._session.play_current(lock=True)

    def _toggle_record(self) -> None:
        if self._recorder.recording:
            self._recorder.stop()
            return
        sentence = self._session.sentence(self._session.current)
        if sentence is None:
            return
        self._session.pause()
        self._record_player.stop()
        self._error.setText("")
        duration = max(1.2, sentence.end - sentence.start + 1.0)
        folder = Path.home() / "AppData" / "Local" / "Temp" / "subtitle-listening"
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / f"sentence-{self._session.current}-{int(time.time() * 1000)}.wav"
        if self._recorder.start(duration, dest):
            self._sync()

    def _on_recorded(self, path: str, peak: float) -> None:
        if peak < _VOICE_PEAK:
            self._error.setText("录音中没有检测到清晰声音，请靠近麦克风再重试。")
        else:
            self._error.setText("")
            self._recordings[self._session.current] = Path(path)
        self._sync()

    def _on_record_failed(self, message: str) -> None:
        self._error.setText(message)
        self._sync()

    def _play_mine(self) -> None:
        path = self._recordings.get(self._session.current)
        if path is None or not path.is_file():
            return
        self._session.pause()
        self._record_player.setSource(QUrl.fromLocalFile(str(path)))
        self._record_player.setPosition(0)
        self._record_player.play()

    def _sync(self) -> None:
        ready = bool(self._session.sentences)
        recording = self._recorder.recording
        self._original_btn.setEnabled(ready and not recording)
        self._mic_btn.setEnabled(ready)
        self._mine_btn.setEnabled(ready and not recording and self._session.current in self._recordings)
        self._mic_btn.setIcon(action_icon("stop" if recording else "mic", 26, "#ffffff"))
        self._mic_caption.setText("停止跟读" if recording else "开始跟读")
