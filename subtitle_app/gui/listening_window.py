"""全文泛听和跟读。独立进程窗口，界面按雅思哥的这两个模式来。"""

from __future__ import annotations

import time
import wave
from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import QEvent, QObject, QPoint, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
    QTextCharFormat,
    QTextCursor,
)
from PyQt6.QtMultimedia import (
    QAudioFormat,
    QAudioOutput,
    QAudioSource,
    QMediaDevices,
    QMediaPlayer,
)
from PyQt6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.listening import (
    SentenceCue,
    Transcript,
    click_seek,
    load_transcript,
    next_action,
    peak_level,
    resolve_audio,
    sample_practice,
    seek_settled,
    sentence_index_at,
    word_index_at,
)

_RATES = (0.6, 0.8, 1.0, 1.2, 1.5)
_REPEATS = (1, 2, 3, 5)
_GAPS = (0.0, 0.5, 1.0, 2.0, 3.0, 5.0)
_VOICE_PEAK = 0.06
_AUDIO_FILTER = "音频 (*.wav *.mp3 *.m4a *.flac *.ogg *.aac *.wma)"

_STYLE = """
QMainWindow, QWidget#listeningRoot {
    background: #f5f7fb;
    color: #2c3138;
    font-family: "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 14px;
}
QLabel#lessonTitle {
    color: #2a2f36;
    font-size: 16px;
    font-weight: 600;
    background: transparent;
}
QPushButton#headerButton {
    background: white;
    color: #3d6bff;
    border: 1px solid #d5dbe6;
    border-radius: 14px;
    padding: 4px 14px;
}
QPushButton#headerButton:hover { border-color: #3d6bff; }
QPushButton#modeTab {
    background: transparent;
    color: #66707c;
    border: none;
    border-radius: 15px;
    padding: 6px 18px;
    font-size: 14px;
}
QPushButton#modeTab:checked {
    background: #3d6bff;
    color: white;
}
QWidget#tabHost {
    background: #e8edf5;
    border-radius: 18px;
}
QScrollArea { background: transparent; border: none; }
QWidget#listHost, QWidget#listColumn { background: transparent; }
QTextEdit {
    background: transparent;
    border: none;
    color: #2c3138;
}
QFrame#shadowCard {
    background: #f3f5f8;
    border: none;
    border-radius: 16px;
}
QLabel#errorHint {
    color: #e23b3b;
    background: transparent;
    font-size: 13px;
}
QFrame#transport {
    background: white;
    border-top: 1px solid #e6eaf0;
}
QSlider::groove:horizontal {
    height: 4px;
    background: #e1e6ee;
    border-radius: 2px;
}
QSlider::sub-page:horizontal {
    background: #3d6bff;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    width: 12px;
    margin: -5px 0;
    background: #3d6bff;
    border-radius: 6px;
}
QPushButton#textButton {
    background: transparent;
    color: #5d6772;
    border: none;
    padding: 4px 8px;
}
QPushButton#textButton:hover { color: #3d6bff; }
QPushButton#originButton {
    background: transparent;
    color: #5d6772;
    border: none;
    border-radius: 12px;
    padding: 4px 12px;
}
QPushButton#originButton:checked {
    background: #eceff4;
    color: #2c3138;
}
QPushButton#roundButton {
    background: white;
    color: #5c6672;
    border: 1px solid #e1e6ee;
    border-radius: 18px;
    min-width: 36px;
    max-width: 36px;
    min-height: 36px;
    max-height: 36px;
    font-size: 14px;
}
QPushButton#playButton {
    background: #3d6bff;
    color: white;
    border: none;
    border-radius: 22px;
    min-width: 44px;
    max-width: 44px;
    min-height: 44px;
    max-height: 44px;
    font-size: 16px;
}
QPushButton#playButton:disabled, QPushButton#roundButton:disabled {
    background: #eef1f6;
    color: #b0b6c0;
}
QPushButton#switchButton {
    background: #eef1f6;
    color: #8b939e;
    border: none;
    border-radius: 13px;
    padding: 4px 12px;
}
QPushButton#switchButton:checked {
    background: #3d6bff;
    color: white;
}
QPushButton#shadowSide {
    background: transparent;
    color: #5d6772;
    border: none;
    padding: 4px;
}
QPushButton#shadowSide:disabled { color: #c0c5ce; }
QPushButton#micButton {
    background: #3d6bff;
    color: white;
    border: none;
    border-radius: 32px;
    min-width: 64px;
    max-width: 64px;
    min-height: 64px;
    max-height: 64px;
    font-size: 22px;
}
QPushButton#micButton:disabled { background: #c5d4ff; }
QLabel#shadowCaption {
    color: #66707c;
    background: transparent;
    font-size: 12px;
}
QLabel#counterLabel, QLabel#rateLabel {
    color: #8b939e;
    background: transparent;
}
"""


@dataclass
class _Span:
    index: int
    start: float
    end: float
    play_number: int
    lock: bool
    anchor: float


class SentenceView(QWidget):
    """一句可点的原文。词的字符区间用来判断点中了哪个词。"""

    clicked = pyqtSignal(int)

    def __init__(
        self,
        sentence: SentenceCue,
        *,
        show_index: bool = True,
        center: bool = False,
        font_px: int = 16,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.sentence = sentence
        self._show_index = show_index
        self._center = center
        self._font_px = font_px
        self._show_en = True
        self._show_zh = True
        self._active = False
        self._word_index: int | None = None
        self._word_ranges: list[tuple[int, int]] = []
        self._index_range: tuple[int, int] | None = None
        self._translation_range: tuple[int, int] | None = None

        self._edit = _ClickEdit()
        self._edit.clicked.connect(self._on_click)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._edit)
        self._rebuild()

    def set_visibility(self, show_en: bool, show_zh: bool) -> None:
        if show_en == self._show_en and show_zh == self._show_zh:
            return
        self._show_en = show_en
        self._show_zh = show_zh
        self._rebuild()

    def set_playback(self, active: bool, word_index: int | None) -> None:
        if active == self._active and word_index == self._word_index:
            return
        self._active = active
        self._word_index = word_index if active else None
        self._paint()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_height()

    def _rebuild(self) -> None:
        self._word_ranges = []
        self._index_range = None
        self._translation_range = None
        document = self._edit.document()
        document.clear()
        cursor = QTextCursor(document)
        if self._center:
            block = cursor.blockFormat()
            block.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            cursor.setBlockFormat(block)

        if self._show_en:
            if self._show_index:
                start = cursor.position()
                cursor.insertText(f"{self.sentence.index}. ")
                self._index_range = (start, cursor.position())
            for index, word in enumerate(self.sentence.words):
                start = cursor.position()
                piece = word.text if index == len(self.sentence.words) - 1 else word.text + " "
                cursor.insertText(piece)
                self._word_ranges.append((start, cursor.position()))
            if not self.sentence.words and self.sentence.text:
                cursor.insertText(self.sentence.text)

        if self._show_zh and self.sentence.translation:
            if self._show_en and (self.sentence.words or self.sentence.text):
                cursor.insertBlock()
                if self._center:
                    block = cursor.blockFormat()
                    block.setAlignment(Qt.AlignmentFlag.AlignHCenter)
                    cursor.setBlockFormat(block)
            start = cursor.position()
            cursor.insertText(self.sentence.translation)
            self._translation_range = (start, cursor.position())

        self._paint()
        self._fit_height()

    def _paint(self) -> None:
        document = self._edit.document()
        cursor = QTextCursor(document)
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.setCharFormat(self._format("#2c3138", self._font_px, False))

        if self._index_range is not None:
            color = "#3d6bff" if self._active else "#c0c4cc"
            self._format_range(self._index_range, self._format(color, self._font_px, self._active))
        for index, span in enumerate(self._word_ranges):
            spoken = self._active and self._word_index == index
            color = "#3d6bff" if self._active else "#2c3138"
            fmt = self._format(color, self._font_px, self._active or spoken)
            if spoken:
                fmt.setBackground(QColor("#e5edff"))
            self._format_range(span, fmt)
        if self._translation_range is not None:
            color = "#3d6bff" if self._active else "#a0a6b0"
            size = max(12, self._font_px - 3)
            self._format_range(self._translation_range, self._format(color, size, False))

    def _format_range(self, span: tuple[int, int], fmt: QTextCharFormat) -> None:
        cursor = QTextCursor(self._edit.document())
        cursor.setPosition(span[0])
        cursor.setPosition(span[1], QTextCursor.MoveMode.KeepAnchor)
        cursor.setCharFormat(fmt)

    def _format(self, color: str, px: int, bold: bool) -> QTextCharFormat:
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(color))
        fmt.setFontPointSize(max(9, px * 0.75))
        fmt.setFontWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
        fmt.setFontFamilies(["Microsoft YaHei", "Segoe UI"])
        return fmt

    def _fit_height(self) -> None:
        width = max(80, self._edit.viewport().width())
        self._edit.document().setTextWidth(width)
        height = int(self._edit.document().size().height()) + 10
        self._edit.setFixedHeight(max(24, height))
        self.setMinimumHeight(self._edit.height())

    def _on_click(self, position: int) -> None:
        for index, (start, end) in enumerate(self._word_ranges):
            if start <= position < end:
                self.clicked.emit(index)
                return
        self.clicked.emit(-1)


class _ClickEdit(QTextEdit):
    """点击落在 viewport 上，用光标位置判断点中了哪个词。"""

    clicked = pyqtSignal(int)

    def __init__(self) -> None:
        super().__init__()
        self.setReadOnly(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        self.document().setDocumentMargin(2)

    def viewportEvent(self, event) -> bool:
        if event.type() == QEvent.Type.MouseButtonPress and isinstance(event, QMouseEvent):
            if event.button() == Qt.MouseButton.LeftButton:
                point = event.position().toPoint()
                cursor = self.cursorForPosition(point)
                self.clicked.emit(cursor.position())
                return True
        return super().viewportEvent(event)


class MicRecorder(QObject):
    failed = pyqtSignal(str)
    finished = pyqtSignal(str, float)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._source: QAudioSource | None = None
        self._io = None
        self._pcm = bytearray()
        self._format: QAudioFormat | None = None
        self._path: Path | None = None
        self._sample_format = "int16"
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.stop)

    @property
    def recording(self) -> bool:
        return self._source is not None

    def start(self, seconds: float, dest: Path) -> bool:
        if self._source is not None:
            self.stop()
        device = QMediaDevices.defaultAudioInput()
        if device.isNull():
            self.failed.emit("没有找到麦克风。")
            return False
        fmt = QAudioFormat()
        fmt.setSampleRate(16000)
        fmt.setChannelCount(1)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if not device.isFormatSupported(fmt):
            fmt = device.preferredFormat()
        self._format = fmt
        self._sample_format = _sample_format_name(fmt.sampleFormat())
        self._pcm = bytearray()
        self._path = dest
        self._source = QAudioSource(device, fmt, self)
        self._io = self._source.start()
        if self._io is None:
            self._source = None
            self.failed.emit("麦克风打开失败。")
            return False
        self._io.readyRead.connect(self._read)
        self._timer.start(int(max(0.8, seconds) * 1000))
        return True

    def stop(self) -> None:
        if self._source is None or self._path is None or self._format is None:
            return
        self._timer.stop()
        self._read()
        self._source.stop()
        self._source = None
        self._io = None
        pcm = bytes(self._pcm)
        _write_wav(self._path, pcm, self._format)
        peak = peak_level(pcm, self._sample_format, self._format.channelCount())
        self.finished.emit(str(self._path), peak)

    def _read(self) -> None:
        if self._io is None:
            return
        chunk = self._io.readAll()
        if chunk:
            self._pcm.extend(bytes(chunk))


class ListeningWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("听力精听")
        self.resize(1080, 760)
        self.setMinimumSize(860, 560)
        self.setStyleSheet(_STYLE)

        self._transcript: Transcript | None = None
        self._transcript_path: Path | None = None
        self._audio_path: Path | None = None
        self._rows: list[SentenceView] = []
        self._page = "full"
        self._origin = "sentence"
        self._rate = 1.0
        self._repeats = 1
        self._gap = 0.0
        self._show_en = True
        self._show_zh = True
        self._current = 0
        self._state = "idle"
        self._span: _Span | None = None
        self._await_seek = False
        self._seek_tries = 0
        self._scrubbing = False
        self._recordings: dict[int, Path] = {}

        self._player = QMediaPlayer(self)
        self._audio = QAudioOutput(self)
        self._player.setAudioOutput(self._audio)
        self._record_player = QMediaPlayer(self)
        self._record_audio = QAudioOutput(self)
        self._record_player.setAudioOutput(self._record_audio)
        self._recorder = MicRecorder(self)
        self._recorder.failed.connect(self._on_record_failed)
        self._recorder.finished.connect(self._on_recorded)

        self._tick = QTimer(self)
        self._tick.setInterval(40)
        self._tick.timeout.connect(self._on_tick)
        self._tick.start()
        self._gap_timer = QTimer(self)
        self._gap_timer.setSingleShot(True)
        self._gap_timer.timeout.connect(self._on_gap_done)
        self._player.durationChanged.connect(self._on_duration)
        self._player.errorOccurred.connect(self._on_player_error)
        self._player.mediaStatusChanged.connect(self._on_media_status)

        root = QWidget()
        root.setObjectName("listeningRoot")
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_header())
        layout.addWidget(self._build_tabs())
        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_full_page())
        self._stack.addWidget(self._build_shadow_page())
        layout.addWidget(self._stack, 1)
        layout.addWidget(self._build_transport())
        self._sync_transport()
        self._sync_shadow()

    def open_paths(self, paths: list[Path]) -> None:
        jsons = [path for path in paths if path.suffix.lower() == ".json" and path.is_file()]
        audios = [
            path
            for path in paths
            if path.suffix.lower() in {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac", ".wma"}
            and path.is_file()
        ]
        if not jsons:
            return
        self._load(jsons[0], audios[0] if audios else None)

    def _build_header(self) -> QWidget:
        bar = QWidget()
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(22, 16, 22, 8)
        self._title = QLabel("听力精听")
        self._title.setObjectName("lessonTitle")
        layout.addWidget(self._title, 1)
        sample = QPushButton("示例")
        sample.setObjectName("headerButton")
        sample.setCursor(Qt.CursorShape.PointingHandCursor)
        sample.clicked.connect(self._open_sample)
        open_btn = QPushButton("打开")
        open_btn.setObjectName("headerButton")
        open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_btn.clicked.connect(self._browse)
        layout.addWidget(sample)
        layout.addWidget(open_btn)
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
        self._tab_full = self._make_tab("全文泛听", "full")
        self._tab_shadow = self._make_tab("跟读", "shadow")
        self._tab_full.setChecked(True)
        row.addWidget(self._tab_full)
        row.addWidget(self._tab_shadow)
        outer.addWidget(host)
        outer.addStretch()
        self._tab_group.idClicked.connect(self._on_tab)
        return wrap

    def _make_tab(self, text: str, page: str) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("modeTab")
        button.setCheckable(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setProperty("page", page)
        self._tab_group.addButton(button)
        return button

    def _build_full_page(self) -> QWidget:
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        host = QWidget()
        host.setObjectName("listHost")
        outer = QHBoxLayout(host)
        outer.setContentsMargins(24, 8, 24, 24)
        outer.addStretch()
        self._column = QWidget()
        self._column.setObjectName("listColumn")
        self._column.setMaximumWidth(820)
        self._list = QVBoxLayout(self._column)
        self._list.setContentsMargins(0, 0, 0, 0)
        self._list.setSpacing(12)
        self._empty = QLabel("打开带词时间的练习文件。音频可以写在文件的 audio 字段里，也可以再选一份。")
        self._empty.setWordWrap(True)
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty.setStyleSheet("color: #8b939e; background: transparent; padding: 48px;")
        self._list.addWidget(self._empty)
        self._list.addStretch()
        outer.addWidget(self._column, 1)
        outer.addStretch()
        self._scroll.setWidget(host)
        return self._scroll

    def _build_shadow_page(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(24, 12, 24, 12)
        outer.addStretch(1)
        self._shadow_card = QFrame()
        self._shadow_card.setObjectName("shadowCard")
        self._shadow_card.setMaximumWidth(720)
        card = QVBoxLayout(self._shadow_card)
        card.setContentsMargins(36, 28, 36, 22)
        card.setSpacing(8)
        self._shadow_view_host = QVBoxLayout()
        card.addLayout(self._shadow_view_host)
        self._shadow_view: SentenceView | None = None

        actions = QHBoxLayout()
        actions.setSpacing(28)
        actions.addStretch()
        self._original_btn, self._original_caption = self._shadow_action("play", "原文录音", big=False)
        self._mic_btn, self._mic_caption = self._shadow_action("mic", "开始跟读", big=True)
        self._mine_btn, self._mine_caption = self._shadow_action("wave", "我的录音", big=False)
        self._original_btn.clicked.connect(self._play_original)
        self._mic_btn.clicked.connect(self._toggle_record)
        self._mine_btn.clicked.connect(self._play_mine)
        actions.addLayout(self._stack_action(self._original_btn, self._original_caption))
        actions.addLayout(self._stack_action(self._mic_btn, self._mic_caption))
        actions.addLayout(self._stack_action(self._mine_btn, self._mine_caption))
        actions.addStretch()
        card.addSpacing(12)
        card.addLayout(actions)
        self._error = QLabel("")
        self._error.setObjectName("errorHint")
        self._error.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._error.setWordWrap(True)
        card.addWidget(self._error)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(self._shadow_card)
        row.addStretch()
        outer.addLayout(row)
        outer.addStretch(2)
        return page

    def _shadow_action(self, kind: str, caption: str, big: bool) -> tuple[QPushButton, QLabel]:
        button = QPushButton()
        button.setObjectName("micButton" if big else "shadowSide")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        icon_px = 26 if big else 18
        button.setIcon(_action_icon(kind, icon_px, "#ffffff" if big else "#5d6772"))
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

    def _build_transport(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("transport")
        layout = QVBoxLayout(bar)
        layout.setContentsMargins(28, 10, 28, 12)
        layout.setSpacing(8)

        slider_row = QHBoxLayout()
        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(0, 0)
        self._slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._slider.sliderPressed.connect(self._on_scrub_start)
        self._slider.sliderReleased.connect(self._on_scrub_end)
        self._counter = QLabel("0/0")
        self._counter.setObjectName("counterLabel")
        self._rate_label = QLabel("1.0x")
        self._rate_label.setObjectName("rateLabel")
        slider_row.addWidget(self._slider, 1)
        slider_row.addWidget(self._counter)
        slider_row.addWidget(self._rate_label)
        layout.addLayout(slider_row)

        controls = QHBoxLayout()
        controls.setSpacing(6)
        self._origin_sentence = self._origin_button("句首", "sentence")
        self._origin_word = self._origin_button("单词", "word")
        self._origin_sentence.setChecked(True)
        self._speed_btn = self._text_button("语速", self._choose_speed)
        self._repeat_btn = self._text_button("1次", self._choose_repeat)
        self._prev_btn = QPushButton("◀")
        self._prev_btn.setObjectName("roundButton")
        self._play_btn = QPushButton("▶")
        self._play_btn.setObjectName("playButton")
        self._next_btn = QPushButton("▶")
        self._next_btn.setObjectName("roundButton")
        for button, handler in (
            (self._prev_btn, lambda: self._step(-1)),
            (self._play_btn, self._on_play_clicked),
            (self._next_btn, lambda: self._step(1)),
        ):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(handler)
        self._gap_btn = self._text_button("0s", self._choose_gap)
        self._en_btn = self._switch("原文", True, self._toggle_text)
        self._zh_btn = self._switch("译文", True, self._toggle_text)

        controls.addStretch()
        controls.addWidget(self._origin_sentence)
        controls.addWidget(self._origin_word)
        controls.addWidget(self._speed_btn)
        controls.addWidget(self._repeat_btn)
        controls.addSpacing(12)
        controls.addWidget(self._prev_btn)
        controls.addWidget(self._play_btn)
        controls.addWidget(self._next_btn)
        controls.addSpacing(12)
        controls.addWidget(self._gap_btn)
        controls.addStretch()
        controls.addWidget(self._en_btn)
        controls.addWidget(self._zh_btn)
        layout.addLayout(controls)
        return bar

    def _origin_button(self, text: str, origin: str) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("originButton")
        button.setCheckable(True)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda: self._set_origin(origin))
        return button

    def _text_button(self, text: str, handler) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("textButton")
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(handler)
        return button

    def _switch(self, text: str, checked: bool, handler) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("switchButton")
        button.setCheckable(True)
        button.setChecked(checked)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(handler)
        return button

    def _browse(self) -> None:
        start = ""
        if self._transcript_path is not None:
            start = str(self._transcript_path.parent)
        script, _ = QFileDialog.getOpenFileName(
            self, "打开词时间文件", start, "词时间 (*.json)"
        )
        if not script:
            return
        script_path = Path(script)
        try:
            transcript = load_transcript(script_path)
        except ValueError as exc:
            QMessageBox.warning(self, "无法打开", str(exc))
            return
        audio = resolve_audio(script_path, transcript)
        if audio is None:
            picked, _ = QFileDialog.getOpenFileName(self, "选择音频", str(script_path.parent), _AUDIO_FILTER)
            if not picked:
                return
            audio = Path(picked)
        self._apply(script_path, transcript, audio)

    def _open_sample(self) -> None:
        sample = sample_practice()
        if sample is None:
            QMessageBox.information(self, "没有示例", "还没有生成示例练习。")
            return
        audio, script = sample
        self.open_paths([script, audio])

    def _load(self, script: Path, audio: Path | None) -> None:
        try:
            transcript = load_transcript(script)
        except ValueError as exc:
            QMessageBox.warning(self, "无法打开", str(exc))
            return
        resolved = audio or resolve_audio(script, transcript)
        if resolved is None or not resolved.is_file():
            QMessageBox.warning(self, "缺少音频", "练习稿旁边没有找到音频，请和练习稿一起指定。")
            return
        self._apply(script, transcript, resolved)

    def _apply(self, script: Path, transcript: Transcript, audio: Path) -> None:
        self._stop_all()
        self._transcript = transcript
        self._transcript_path = script
        self._audio_path = audio
        self._current = 0
        self._recordings.clear()
        self._title.setText(transcript.title)
        self.setWindowTitle(transcript.title)
        self._player.setSource(QUrl.fromLocalFile(str(audio)))
        self._rebuild_list()
        self._rebuild_shadow()
        self._mark_current(0, None)
        self._sync_transport()
        self._sync_shadow()

    def _rebuild_list(self) -> None:
        while self._list.count():
            item = self._list.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._rows = []
        if self._transcript is None:
            return
        for sentence in self._transcript.sentences:
            view = SentenceView(sentence)
            view.set_visibility(self._show_en, self._show_zh)
            view.clicked.connect(lambda word_index, index=sentence.index - 1: self._on_text_click(index, word_index))
            self._rows.append(view)
            self._list.addWidget(view)
        self._list.addStretch()

    def _rebuild_shadow(self) -> None:
        while self._shadow_view_host.count():
            item = self._shadow_view_host.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._shadow_view = None
        if self._transcript is None or not self._transcript.sentences:
            return
        sentence = self._transcript.sentences[self._current]
        view = SentenceView(sentence, show_index=False, center=True, font_px=18)
        view.set_visibility(self._show_en, self._show_zh)
        view.clicked.connect(lambda word_index, index=self._current: self._on_text_click(index, word_index))
        self._shadow_view = view
        self._shadow_view_host.addWidget(view)

    def _on_tab(self, _button_id: int) -> None:
        page = "shadow" if self._tab_shadow.isChecked() else "full"
        if page == self._page:
            return
        self._page = page
        self._stack.setCurrentIndex(1 if page == "shadow" else 0)
        if page == "shadow":
            self._pause_playback()
            self._rebuild_shadow()
            self._mark_current(self._current, None)
        self._sync_shadow()

    def _on_text_click(self, index: int, word_index: int) -> None:
        if self._transcript is None or self._recorder.recording:
            return
        sentence = self._transcript.sentences[index]
        if self._origin == "word" and word_index >= 0:
            anchor = click_seek(sentence, word_index, "word")
        else:
            anchor = sentence.start
        self._start_sentence(index, anchor, lock=self._page == "shadow")

    def _play_original(self) -> None:
        if self._transcript is None or self._recorder.recording:
            return
        sentence = self._transcript.sentences[self._current]
        self._start_sentence(self._current, sentence.start, lock=True)

    def _on_play_clicked(self) -> None:
        if self._transcript is None or self._recorder.recording:
            return
        if self._state == "playing":
            self._pause_playback()
            return
        if self._state == "gap":
            self._gap_timer.stop()
            self._state = "paused"
            self._sync_transport()
            return
        if (
            self._state == "paused"
            and self._span is not None
            and self._player.position() / 1000 < self._span.end - 0.08
        ):
            self._state = "playing"
            self._record_player.stop()
            self._player.play()
            self._sync_transport()
            return
        sentence = self._transcript.sentences[self._current]
        self._start_sentence(self._current, sentence.start, lock=self._page == "shadow")

    def _step(self, delta: int) -> None:
        if self._transcript is None or self._recorder.recording:
            return
        index = min(max(0, self._current + delta), len(self._transcript.sentences) - 1)
        if index == self._current:
            return
        playing = self._state == "playing"
        self._current = index
        self._rebuild_shadow()
        sentence = self._transcript.sentences[index]
        if playing:
            self._start_sentence(index, sentence.start, lock=self._page == "shadow")
            return
        self._pause_playback()
        self._player.setPosition(int(sentence.start * 1000))
        self._span = None
        self._mark_current(index, None)
        self._sync_transport()
        self._sync_shadow()

    def _start_sentence(self, index: int, anchor: float, lock: bool) -> None:
        if self._transcript is None:
            return
        self._gap_timer.stop()
        self._record_player.stop()
        self._current = index
        sentence = self._transcript.sentences[index]
        anchor = min(max(sentence.start, anchor), sentence.end)
        self._begin_span(_Span(index, anchor, sentence.end, 1, lock, anchor))

    def _begin_span(self, span: _Span) -> None:
        self._span = span
        self._current = span.index
        self._state = "playing"
        self._await_seek = True
        self._seek_tries = 0
        self._player.setPlaybackRate(self._rate)
        self._player.setPosition(int(span.start * 1000))
        self._player.play()
        self._mark_current(span.index, None)
        self._sync_transport()
        if self._rows:
            self._scroll.ensureWidgetVisible(self._rows[span.index], 0, 80)

    def _pause_playback(self) -> None:
        self._gap_timer.stop()
        if self._state == "playing":
            self._player.pause()
        self._state = "paused" if self._transcript is not None else "idle"
        self._sync_transport()

    def _stop_all(self) -> None:
        self._gap_timer.stop()
        if self._recorder.recording:
            self._recorder.stop()
        self._player.stop()
        self._record_player.stop()
        self._state = "idle"
        self._span = None

    def _on_tick(self) -> None:
        if self._transcript is None:
            return
        if not self._scrubbing and self._state == "playing":
            self._slider.setValue(self._player.position())
        if self._state != "playing" or self._span is None or self._scrubbing:
            return
        position = self._player.position() / 1000
        if self._await_seek:
            if seek_settled(position, self._span.start, self._span.end):
                self._await_seek = False
            else:
                self._seek_tries += 1
                if self._seek_tries in (8, 20):
                    self._player.setPosition(int(self._span.start * 1000))
                if self._seek_tries <= 40:
                    return
                self._await_seek = False
        sentence = self._transcript.sentences[self._span.index]
        self._mark_current(self._span.index, word_index_at(sentence, position))
        if position >= self._span.end - 0.04:
            self._finish_span()

    def _finish_span(self) -> None:
        span = self._span
        if span is None or self._transcript is None or self._state != "playing":
            return
        has_next = span.index + 1 < len(self._transcript.sentences)
        action = next_action(span.play_number, self._repeats, self._gap, has_next, span.lock)
        if action == "replay":
            sentence = self._transcript.sentences[span.index]
            self._begin_span(
                _Span(span.index, sentence.start, sentence.end, span.play_number + 1, span.lock, span.anchor)
            )
            return
        if action == "advance":
            nxt = self._transcript.sentences[span.index + 1]
            self._begin_span(_Span(span.index + 1, nxt.start, nxt.end, 1, False, nxt.start))
            self._rebuild_shadow()
            self._mark_current(self._current, None)
            return
        if action == "gap":
            self._state = "gap"
            self._player.pause()
            self._sync_transport()
            self._gap_timer.start(int(self._gap * 1000))
            return
        self._state = "paused"
        self._player.pause()
        self._sync_transport()

    def _on_gap_done(self) -> None:
        if self._state != "gap" or self._span is None or self._transcript is None:
            return
        nxt = self._span.index + 1
        if nxt >= len(self._transcript.sentences):
            self._state = "paused"
            self._sync_transport()
            return
        sentence = self._transcript.sentences[nxt]
        self._begin_span(_Span(nxt, sentence.start, sentence.end, 1, False, sentence.start))
        self._rebuild_shadow()
        self._mark_current(self._current, None)

    def _mark_current(self, index: int, word_index: int | None) -> None:
        self._current = index
        for row_index, row in enumerate(self._rows):
            row.set_playback(row_index == index, word_index if row_index == index else None)
        if self._shadow_view is not None and self._page == "shadow":
            shown = self._shadow_view.sentence.index - 1
            if shown != index:
                self._rebuild_shadow()
            if self._shadow_view is not None:
                self._shadow_view.set_playback(True, word_index)
        total = len(self._transcript.sentences) if self._transcript else 0
        self._counter.setText(f"{index + 1}/{total}" if total else "0/0")

    def _toggle_record(self) -> None:
        if self._transcript is None:
            return
        if self._recorder.recording:
            self._recorder.stop()
            return
        self._pause_playback()
        self._record_player.stop()
        self._error.setText("")
        sentence = self._transcript.sentences[self._current]
        duration = max(1.2, sentence.end - sentence.start + 1.0)
        folder = Path.home() / "AppData" / "Local" / "Temp" / "subtitle-listening"
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / f"sentence-{self._current}-{int(time.time() * 1000)}.wav"
        if self._recorder.start(duration, dest):
            self._state = "recording"
            self._sync_transport()
            self._sync_shadow()

    def _on_recorded(self, path: str, peak: float) -> None:
        if self._state == "recording":
            self._state = "paused"
        if peak < _VOICE_PEAK:
            self._error.setText("录音中没有检测到清晰声音，请靠近麦克风再重试。")
        else:
            self._error.setText("")
            self._recordings[self._current] = Path(path)
        self._sync_transport()
        self._sync_shadow()

    def _on_record_failed(self, message: str) -> None:
        self._state = "paused"
        self._error.setText(message)
        self._sync_transport()
        self._sync_shadow()

    def _play_mine(self) -> None:
        path = self._recordings.get(self._current)
        if path is None or not path.is_file():
            return
        self._pause_playback()
        self._record_player.setSource(QUrl.fromLocalFile(str(path)))
        self._record_player.setPosition(0)
        self._record_player.play()

    def _set_origin(self, origin: str) -> None:
        self._origin = origin
        self._origin_sentence.setChecked(origin == "sentence")
        self._origin_word.setChecked(origin == "word")

    def _choose_speed(self) -> None:
        self._popup(
            self._speed_btn,
            [(f"{rate:.1f}x", rate) for rate in _RATES],
            self._rate,
            self._set_rate,
        )

    def _set_rate(self, rate: float) -> None:
        self._rate = rate
        self._rate_label.setText(f"{rate:.1f}x")
        if self._state == "playing":
            self._player.setPlaybackRate(rate)

    def _choose_repeat(self) -> None:
        self._popup(
            self._repeat_btn,
            [(f"{count}次", count) for count in _REPEATS],
            self._repeats,
            self._set_repeats,
        )

    def _set_repeats(self, count: int) -> None:
        self._repeats = count
        self._repeat_btn.setText(f"{count}次")

    def _choose_gap(self) -> None:
        self._popup(
            self._gap_btn,
            [(f"{gap:g}s", gap) for gap in _GAPS],
            self._gap,
            self._set_gap,
        )

    def _set_gap(self, gap: float) -> None:
        self._gap = gap
        self._gap_btn.setText(f"{gap:g}s")

    def _popup(self, button: QPushButton, options: list[tuple[str, float | int]], current, setter) -> None:
        menu = QMenu(self)
        for label, value in options:
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(value == current)
            action.triggered.connect(lambda _checked=False, chosen=value: setter(chosen))
        menu.adjustSize()
        menu.exec(button.mapToGlobal(QPoint(0, -menu.sizeHint().height() - 4)))

    def _toggle_text(self) -> None:
        self._show_en = self._en_btn.isChecked()
        self._show_zh = self._zh_btn.isChecked()
        for row in self._rows:
            row.set_visibility(self._show_en, self._show_zh)
        if self._shadow_view is not None:
            self._shadow_view.set_visibility(self._show_en, self._show_zh)

    def _on_duration(self, duration: int) -> None:
        self._slider.setRange(0, max(0, duration))

    def _on_scrub_start(self) -> None:
        self._scrubbing = True

    def _on_scrub_end(self) -> None:
        self._scrubbing = False
        if self._transcript is None:
            return
        seconds = self._slider.value() / 1000
        index = sentence_index_at(self._transcript.sentences, seconds)
        if index < 0:
            return
        sentence = self._transcript.sentences[index]
        anchor = min(max(sentence.start, seconds), sentence.end)
        playing = self._state == "playing"
        self._current = index
        self._rebuild_shadow()
        if playing:
            self._start_sentence(index, anchor, lock=self._page == "shadow")
        else:
            self._player.setPosition(int(anchor * 1000))
            self._span = None
            self._mark_current(index, word_index_at(sentence, anchor))

    def _on_media_status(self, status) -> None:
        if status == QMediaPlayer.MediaStatus.EndOfMedia and self._state == "playing":
            self._finish_span()

    def _on_player_error(self, _error, message: str) -> None:
        if message:
            QMessageBox.warning(self, "无法播放", message)

    def _sync_transport(self) -> None:
        ready = self._transcript is not None and bool(self._transcript.sentences)
        recording = self._recorder.recording
        for button in (
            self._play_btn,
            self._prev_btn,
            self._next_btn,
            self._slider,
            self._speed_btn,
            self._repeat_btn,
            self._gap_btn,
        ):
            button.setEnabled(ready and not recording)
        self._play_btn.setText("❚❚" if self._state == "playing" else "▶")

    def _sync_shadow(self) -> None:
        ready = self._transcript is not None and bool(self._transcript.sentences)
        recording = self._recorder.recording
        self._original_btn.setEnabled(ready and not recording)
        self._mic_btn.setEnabled(ready)
        self._mine_btn.setEnabled(ready and not recording and self._current in self._recordings)
        self._mic_btn.setIcon(_action_icon("stop" if recording else "mic", 26, "#ffffff"))
        self._mic_caption.setText("停止跟读" if recording else "开始跟读")

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Space:
            self._on_play_clicked()
            return
        if event.key() == Qt.Key.Key_Left:
            self._step(-1)
            return
        if event.key() == Qt.Key.Key_Right:
            self._step(1)
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:
        self._stop_all()
        super().closeEvent(event)


def _action_icon(kind: str, px: int, color: str) -> QIcon:
    pixmap = QPixmap(px, px)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color))
    pen.setWidthF(max(1.4, px / 14))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if kind == "play":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        path_x = px * 0.32
        painter.drawPolygon(
            [
                QPoint(int(path_x), int(px * 0.22)),
                QPoint(int(px * 0.74), int(px * 0.5)),
                QPoint(int(path_x), int(px * 0.78)),
            ]
        )
    elif kind == "stop":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        side = int(px * 0.38)
        origin = int((px - side) / 2)
        painter.drawRoundedRect(origin, origin, side, side, 2, 2)
    elif kind == "wave":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        heights = (0.34, 0.62, 0.9, 0.5, 0.72)
        gap = px * 0.08
        bar_w = (px * 0.72 - gap * (len(heights) - 1)) / len(heights)
        left = px * 0.14
        for index, ratio in enumerate(heights):
            bar_h = px * ratio * 0.7
            x = left + index * (bar_w + gap)
            y = (px - bar_h) / 2
            painter.drawRoundedRect(int(x), int(y), max(1, int(bar_w)), int(bar_h), 1, 1)
    else:
        painter.setBrush(Qt.BrushStyle.NoBrush)
        head = int(px * 0.34)
        head_x = int((px - head) / 2)
        head_y = int(px * 0.12)
        painter.drawRoundedRect(head_x, head_y, head, int(px * 0.42), head / 2, head / 2)
        painter.drawArc(int(px * 0.22), int(px * 0.28), int(px * 0.56), int(px * 0.48), 200 * 16, 140 * 16)
        painter.drawLine(int(px * 0.5), int(px * 0.72), int(px * 0.5), int(px * 0.82))
        painter.drawLine(int(px * 0.36), int(px * 0.82), int(px * 0.64), int(px * 0.82))
    painter.end()
    return QIcon(pixmap)


def _sample_format_name(sample_format: QAudioFormat.SampleFormat) -> str:
    mapping = {
        QAudioFormat.SampleFormat.Int16: "int16",
        QAudioFormat.SampleFormat.Int32: "int32",
        QAudioFormat.SampleFormat.Float: "float",
        QAudioFormat.SampleFormat.UInt8: "uint8",
    }
    return mapping.get(sample_format, "int16")


def _write_wav(path: Path, pcm: bytes, fmt: QAudioFormat) -> None:
    sample_format = fmt.sampleFormat()
    channels = max(1, fmt.channelCount())
    rate = fmt.sampleRate() or 16000
    int16 = _pcm_to_int16(pcm, sample_format)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(int16)


def _pcm_to_int16(pcm: bytes, sample_format: QAudioFormat.SampleFormat) -> bytes:
    if sample_format == QAudioFormat.SampleFormat.Int16:
        return pcm[: len(pcm) - (len(pcm) % 2)]
    if sample_format == QAudioFormat.SampleFormat.UInt8:
        import array

        samples = array.array("h", ((byte - 128) << 8 for byte in pcm))
        return samples.tobytes()
    if sample_format == QAudioFormat.SampleFormat.Int32:
        import array
        import struct

        count = len(pcm) // 4
        values = struct.unpack("<" + "i" * count, pcm[: count * 4])
        samples = array.array("h", (max(-32768, min(32767, value >> 16)) for value in values))
        return samples.tobytes()
    if sample_format == QAudioFormat.SampleFormat.Float:
        import array
        import struct

        count = len(pcm) // 4
        values = struct.unpack("<" + "f" * count, pcm[: count * 4])
        samples = array.array(
            "h",
            (max(-32768, min(32767, int(max(-1.0, min(1.0, value)) * 32767))) for value in values),
        )
        return samples.tobytes()
    return b""
