"""听力精听共用的小控件：可点、可选的句子、图标。"""

from __future__ import annotations

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTextCharFormat,
    QTextCursor,
)
from PyQt6.QtWidgets import QFrame, QMenu, QMessageBox, QPushButton, QTextEdit, QVBoxLayout, QWidget

from core.config import load_config
from core.external_translate import get_translator, is_translator_running, send_hotkey
from core.listening import SentenceCue


class SentenceView(QWidget):
    """一句可点、可拖选的原文。词的字符区间用来判断点中了哪个词。"""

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
        selection = self._edit.textCursor()
        had_selection = selection.hasSelection()
        anchor = selection.anchor()
        position = selection.position()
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
        if had_selection:
            restored = self._edit.textCursor()
            restored.setPosition(anchor)
            restored.setPosition(position, QTextCursor.MoveMode.KeepAnchor)
            self._edit.setTextCursor(restored)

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
    """拖动可选中文字。没有拖动时，松开鼠标仍按点中的词起播。"""

    clicked = pyqtSignal(int)

    def __init__(self) -> None:
        super().__init__()
        self.setReadOnly(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
        self.document().setDocumentMargin(2)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_menu)
        self._press_pos: QPoint | None = None
        self._dragged = False

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
            self._dragged = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._press_pos is not None:
            delta = event.position().toPoint() - self._press_pos
            if delta.manhattanLength() > 4:
                self._dragged = True
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        if event.button() != Qt.MouseButton.LeftButton:
            return
        dragged = self._dragged or self.textCursor().hasSelection()
        self._press_pos = None
        self._dragged = False
        if dragged:
            return
        point = self.viewport().mapFrom(self, event.position().toPoint())
        cursor = self.cursorForPosition(point)
        self.clicked.emit(cursor.position())

    def _selected_plain(self) -> str:
        return self.textCursor().selectedText().replace("\u2029", "\n")

    def _show_menu(self, pos: QPoint) -> None:
        menu = QMenu(self)
        selected = self._selected_plain()
        copy_action = menu.addAction("复制")
        translate_action = menu.addAction("翻译")
        ask_action = menu.addAction("问AI")
        has_text = bool(selected.strip())
        copy_action.setEnabled(has_text)
        translate_action.setEnabled(has_text)
        ask_action.setEnabled(has_text)
        copy_action.triggered.connect(self._copy_selection)
        translate_action.triggered.connect(self._translate_selection)
        ask_action.triggered.connect(self._ask_ai)
        menu.exec(self.mapToGlobal(pos))

    def _sentence_text(self) -> str:
        parent = self.parent()
        while parent is not None:
            sentence = getattr(parent, "sentence", None)
            text = getattr(sentence, "text", "")
            if text:
                return str(text)
            parent = parent.parent()
        return ""

    def _ask_ai(self) -> None:
        selected = self._selected_plain().strip()
        if not selected:
            return
        from core.ask_ai import LISTENING_SYSTEM_PROMPT
        from gui.ask_ai_dialog import open_ask_ai

        open_ask_ai(
            selected,
            self._sentence_text(),
            self.window(),
            system_prompt=LISTENING_SYSTEM_PROMPT,
        )

    def _copy_selection(self) -> None:
        text = self._selected_plain()
        if text:
            QGuiApplication.clipboard().setText(text)

    def _translate_selection(self) -> None:
        text = self._selected_plain()
        if not text.strip():
            return
        cfg = load_config()
        translator = get_translator(cfg.translate_app)
        hotkey = (cfg.translate_hotkey or "").strip() or translator.default_hotkey
        if not is_translator_running(translator):
            QMessageBox.information(
                self.window(),
                translator.not_running_title,
                translator.not_running_message,
            )
            return
        QGuiApplication.clipboard().setText(text)
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        QTimer.singleShot(80, lambda: self._send_translate_hotkey(translator.name, hotkey))

    def _send_translate_hotkey(self, translator_name: str, hotkey: str) -> None:
        if not self.textCursor().hasSelection():
            return
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        if send_hotkey(hotkey):
            return
        QMessageBox.warning(
            self.window(),
            "翻译失败",
            f"无法发送{translator_name}快捷键 {hotkey}。",
        )


class TransportButton(QPushButton):
    """全文泛听底部的圆形播放控件：上一句、播放/暂停、下一句。"""

    _SKIP = 40
    _PLAY = 52

    def __init__(self, kind: str, tip: str, parent=None) -> None:
        super().__init__(parent)
        self._kind = kind
        self.setObjectName("playButton" if kind in {"play", "pause"} else "roundButton")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tip)
        self.setFlat(True)
        self.setText("")
        self._apply_size()

    def set_kind(self, kind: str) -> None:
        if kind == self._kind:
            return
        self._kind = kind
        self.setObjectName("playButton" if kind in {"play", "pause"} else "roundButton")
        self._apply_size()
        self.update()

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)

    def _apply_size(self) -> None:
        size = self._PLAY if self._kind in {"play", "pause"} else self._SKIP
        self.setFixedSize(size, size)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        play = self._kind in {"play", "pause"}
        hovered = self.underMouse() and self.isEnabled()
        pressed = self.isDown() and self.isEnabled()
        inset = 1.0 if play else 1.5
        rect = QRectF(self.rect()).adjusted(inset, inset, -inset, -inset)

        if not play:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(28, 40, 64, 22 if hovered else 16))
            painter.drawEllipse(rect.adjusted(0.4, 1.2, -0.4, 1.4))

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._fill(play, hovered, pressed))
        painter.drawEllipse(rect)
        self._draw_glyph(painter, rect, play)
        painter.end()

    def _fill(self, play: bool, hovered: bool, pressed: bool) -> QColor:
        if not self.isEnabled():
            return QColor("#e8edf5" if not play else "#c5d4ff")
        if play:
            if pressed:
                return QColor("#2c54e0")
            if hovered:
                return QColor("#3564f5")
            return QColor("#3d6bff")
        if pressed:
            return QColor("#e6ebf3")
        if hovered:
            return QColor("#f7f9fc")
        return QColor("#ffffff")

    def _draw_glyph(self, painter: QPainter, rect: QRectF, play: bool) -> None:
        color = QColor("#ffffff" if play else ("#6d7784" if self.underMouse() else "#8b939e"))
        if not self.isEnabled():
            color = QColor("#b0b6c0")
        cx = rect.center().x()
        cy = rect.center().y()
        if self._kind == "pause":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            bar_w, bar_h, gap = 4.4, 16.0, 5.6
            left = cx - (bar_w * 2 + gap) / 2
            top = cy - bar_h / 2
            painter.drawRoundedRect(QRectF(left, top, bar_w, bar_h), 1.8, 1.8)
            painter.drawRoundedRect(QRectF(left + bar_w + gap, top, bar_w, bar_h), 1.8, 1.8)
            return
        if self._kind == "play":
            path = QPainterPath()
            path.moveTo(cx - 5.2, cy - 8.0)
            path.lineTo(cx + 8.0, cy)
            path.lineTo(cx - 5.2, cy + 8.0)
            path.closeSubpath()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawPath(path)
            return

        path = QPainterPath()
        if self._kind == "prev":
            path.moveTo(QPointF(cx + 3.4, cy - 7.2))
            path.lineTo(QPointF(cx - 4.0, cy))
            path.lineTo(QPointF(cx + 3.4, cy + 7.2))
        else:
            path.moveTo(QPointF(cx - 3.4, cy - 7.2))
            path.lineTo(QPointF(cx + 4.0, cy))
            path.lineTo(QPointF(cx - 3.4, cy + 7.2))
        pen = QPen(color)
        pen.setWidthF(2.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)


class CircleActionButton(QPushButton):
    """逐句精听底部的圆形操作按钮：原文、跟读、回放。"""

    def __init__(self, kind: str, tip: str, *, primary: bool = False, parent=None) -> None:
        super().__init__(parent)
        self._kind = kind
        self._primary = primary
        self.setObjectName("micButton" if primary else "shadowSide")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tip)
        self.setFlat(True)
        self.setText("")
        size = 64 if primary else 48
        self.setFixedSize(size, size)

    def set_kind(self, kind: str) -> None:
        if kind == self._kind:
            return
        self._kind = kind
        self.update()

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        hovered = self.underMouse() and self.isEnabled()
        pressed = self.isDown() and self.isEnabled()
        inset = 1.0 if self._primary else 1.5
        rect = QRectF(self.rect()).adjusted(inset, inset, -inset, -inset)

        if not self._primary:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(28, 40, 64, 22 if hovered else 16))
            painter.drawEllipse(rect.adjusted(0.4, 1.2, -0.4, 1.4))

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._fill(hovered, pressed))
        painter.drawEllipse(rect)
        self._draw_glyph(painter, rect)
        painter.end()

    def _fill(self, hovered: bool, pressed: bool) -> QColor:
        if not self.isEnabled():
            return QColor("#c5d4ff" if self._primary else "#e8edf5")
        if self._primary:
            if pressed:
                return QColor("#2c54e0")
            if hovered:
                return QColor("#3564f5")
            return QColor("#3d6bff")
        if pressed:
            return QColor("#e6ebf3")
        if hovered:
            return QColor("#f7f9fc")
        return QColor("#ffffff")

    def _draw_glyph(self, painter: QPainter, rect: QRectF) -> None:
        if self._primary:
            color = QColor("#ffffff" if self.isEnabled() else "#eef3ff")
        elif not self.isEnabled():
            color = QColor("#b0b6c0")
        else:
            color = QColor("#6d7784" if self.underMouse() else "#8b939e")
        cx = rect.center().x()
        cy = rect.center().y()
        scale = 1.18 if self._primary else 1.0
        if self._kind == "play":
            path = QPainterPath()
            path.moveTo(cx - 5.0 * scale, cy - 7.6 * scale)
            path.lineTo(cx + 7.6 * scale, cy)
            path.lineTo(cx - 5.0 * scale, cy + 7.6 * scale)
            path.closeSubpath()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawPath(path)
            return
        if self._kind == "stop":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            side = 14.0 * scale
            painter.drawRoundedRect(QRectF(cx - side / 2, cy - side / 2, side, side), 2.4, 2.4)
            return
        if self._kind == "wave":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            heights = (8.0, 14.0, 18.0, 11.0, 15.0)
            bar_w, gap = 2.6, 2.4
            total = len(heights) * bar_w + (len(heights) - 1) * gap
            left = cx - total / 2
            for index, height in enumerate(heights):
                x = left + index * (bar_w + gap)
                painter.drawRoundedRect(QRectF(x, cy - height / 2, bar_w, height), 1.2, 1.2)
            return

        pen = QPen(color)
        pen.setWidthF(2.15 * scale)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        head_w = 9.2 * scale
        head_h = 14.4 * scale
        painter.drawRoundedRect(
            QRectF(cx - head_w / 2, cy - 11.2 * scale, head_w, head_h),
            head_w / 2,
            head_w / 2,
        )
        painter.drawArc(
            QRectF(cx - 8.6 * scale, cy - 5.4 * scale, 17.2 * scale, 15.2 * scale),
            200 * 16,
            140 * 16,
        )
        painter.drawLine(QPointF(cx, cy + 9.2 * scale), QPointF(cx, cy + 12.6 * scale))
        painter.drawLine(QPointF(cx - 5.6 * scale, cy + 12.6 * scale), QPointF(cx + 5.6 * scale, cy + 12.6 * scale))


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
