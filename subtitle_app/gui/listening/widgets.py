"""听力精听共用的小控件：可点的句子、图标。"""

from __future__ import annotations

from PyQt6.QtCore import QEvent, QPoint, Qt, pyqtSignal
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
from PyQt6.QtWidgets import QFrame, QTextEdit, QVBoxLayout, QWidget

from core.listening import SentenceCue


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


def action_icon(kind: str, px: int, color: str) -> QIcon:
    """对话按钮的小图标：play / stop / wave / mic。"""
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
