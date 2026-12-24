"""逐句精听的波形进度条：点击定位，拖动选出一小段。"""

from __future__ import annotations

import numpy as np
from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QWidget

_PAD = 8
_MIN_RANGE = 0.08
_SILENCE = 0.012


class WaveformBar(QWidget):
    """当前句的声波进度。单击定位，拖动选择起止点，双击清除选区。"""

    seeked = pyqtSignal(float)
    rangeChanged = pyqtSignal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(78)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._start = 0.0
        self._end = 1.0
        self._samples: np.ndarray | None = None
        self._rate = 0
        self._position = 0.0
        self._range: tuple[float, float] | None = None
        self._press_x: int | None = None
        self._drag_x: int | None = None
        self._dragged = False

    def set_span(
        self,
        start: float,
        end: float,
        samples: np.ndarray | None = None,
        rate: int = 0,
    ) -> None:
        self._start = start
        self._end = max(start + 0.05, end)
        self._samples = samples
        self._rate = rate
        self._position = start
        self._range = None
        self._press_x = None
        self._drag_x = None
        self._dragged = False
        self.update()

    def set_position(self, seconds: float) -> None:
        clamped = min(max(self._start, seconds), self._end)
        if abs(clamped - self._position) < 0.01:
            return
        self._position = clamped
        self.update()

    def selected_range(self) -> tuple[float, float] | None:
        return self._range

    def clear_range(self) -> None:
        if self._range is None:
            return
        self._range = None
        self.rangeChanged.emit(None)
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self._press_x = int(event.position().x())
        self._drag_x = self._press_x
        self._dragged = False

    def mouseMoveEvent(self, event) -> None:
        if self._press_x is None:
            return
        self._drag_x = int(event.position().x())
        if abs(self._drag_x - self._press_x) > 4:
            self._dragged = True
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self._press_x is None:
            return
        release_x = int(event.position().x())
        if self._dragged:
            left = self._time_at(min(self._press_x, release_x))
            right = self._time_at(max(self._press_x, release_x))
            if right - left >= _MIN_RANGE:
                self._range = (left, right)
                self.rangeChanged.emit(self._range)
            self.update()
        else:
            self.seeked.emit(self._time_at(release_x))
        self._press_x = None
        self._drag_x = None
        self._dragged = False

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clear_range()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#ffffff"))
        painter.drawRoundedRect(rect, 10, 10)

        plot = self._plot_rect()
        mid = plot.center().y()
        half = max(1.0, plot.height() / 2 - 4)
        columns = max(24, int(plot.width()))
        mins, maxs = sentence_envelope(self._samples, self._rate, self._start, self._end, columns)
        played_x = self._x_at(self._position)
        selection = self._live_range()

        if selection is not None:
            left = self._x_at(selection[0])
            right = self._x_at(selection[1])
            painter.setBrush(QColor(61, 107, 255, 28))
            painter.drawRoundedRect(QRectF(left, plot.top(), max(2.0, right - left), plot.height()), 4, 4)

        painter.setPen(QPen(QColor("#d5dbe6"), 1))
        painter.drawLine(int(plot.left()), int(mid), int(plot.right()), int(mid))

        if mins.size:
            self._fill_wave(painter, plot, mins, maxs, mid, half, QColor("#c5cedb"))
            painter.save()
            painter.setClipRect(QRectF(plot.left(), plot.top(), max(0.0, played_x - plot.left()), plot.height()))
            self._fill_wave(painter, plot, mins, maxs, mid, half, QColor("#3d6bff"))
            painter.restore()
            if selection is not None:
                left = self._x_at(selection[0])
                right = self._x_at(selection[1])
                painter.save()
                painter.setClipRect(QRectF(plot.left(), plot.top(), max(0.0, left - plot.left()), plot.height()))
                self._fill_wave(painter, plot, mins, maxs, mid, half, QColor("#d5dbe6"))
                painter.restore()
                painter.save()
                painter.setClipRect(QRectF(right, plot.top(), max(0.0, plot.right() - right), plot.height()))
                self._fill_wave(painter, plot, mins, maxs, mid, half, QColor("#d5dbe6"))
                painter.restore()

        painter.setPen(QPen(QColor("#3d6bff"), 1.6))
        painter.drawLine(int(played_x), int(plot.top() + 2), int(played_x), int(plot.bottom() - 2))
        if selection is not None:
            painter.setPen(QPen(QColor("#2c54e0"), 1.4))
            for mark in selection:
                x = self._x_at(mark)
                painter.drawLine(int(x), int(plot.top()), int(x), int(plot.bottom()))
        painter.end()

    def _fill_wave(
        self,
        painter: QPainter,
        plot: QRectF,
        mins: np.ndarray,
        maxs: np.ndarray,
        mid: float,
        half: float,
        color: QColor,
    ) -> None:
        path = QPainterPath()
        count = int(mins.size)
        if count <= 0:
            return
        step = plot.width() / count
        first_x = plot.left() + 0.5 * step
        path.moveTo(first_x, mid - float(maxs[0]) * half)
        for index in range(1, count):
            x = plot.left() + (index + 0.5) * step
            path.lineTo(x, mid - float(maxs[index]) * half)
        for index in range(count - 1, -1, -1):
            x = plot.left() + (index + 0.5) * step
            path.lineTo(x, mid - float(mins[index]) * half)
        path.closeSubpath()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawPath(path)
        painter.setPen(QPen(color, 1))
        for index in range(count):
            amp = max(abs(float(mins[index])), abs(float(maxs[index])))
            if amp > _SILENCE:
                continue
            x = plot.left() + (index + 0.5) * step
            painter.drawLine(int(x), int(mid - 0.6), int(x), int(mid + 0.6))

    def _plot_rect(self) -> QRectF:
        return QRectF(self.rect()).adjusted(_PAD, 10, -_PAD, -10)

    def _time_at(self, x: float) -> float:
        plot = self._plot_rect()
        ratio = 0.0 if plot.width() <= 0 else (x - plot.left()) / plot.width()
        ratio = min(1.0, max(0.0, ratio))
        return self._start + ratio * (self._end - self._start)

    def _x_at(self, seconds: float) -> float:
        plot = self._plot_rect()
        span = max(0.05, self._end - self._start)
        ratio = (seconds - self._start) / span
        return plot.left() + min(1.0, max(0.0, ratio)) * plot.width()

    def _live_range(self) -> tuple[float, float] | None:
        if self._dragged and self._press_x is not None and self._drag_x is not None:
            left = self._time_at(min(self._press_x, self._drag_x))
            right = self._time_at(max(self._press_x, self._drag_x))
            return (left, right)
        return self._range


def mono_samples(samples: np.ndarray | None) -> np.ndarray:
    if samples is None:
        return np.zeros(0, dtype=np.float32)
    data = np.asarray(samples, dtype=np.float32)
    if data.size == 0:
        return np.zeros(0, dtype=np.float32)
    if data.ndim == 2:
        data = data.mean(axis=1)
    return np.ascontiguousarray(data, dtype=np.float32)


def track_peak(samples: np.ndarray | None) -> float:
    mono = mono_samples(samples)
    if mono.size == 0:
        return 1.0
    peak = float(np.max(np.abs(mono)))
    return peak if peak > 1e-4 else 1.0


def sentence_envelope(
    samples: np.ndarray | None,
    rate: int,
    start: float,
    end: float,
    columns: int,
) -> tuple[np.ndarray, np.ndarray]:
    """按显示列从原始采样取 min/max，高度跟这一列真实振幅走。"""
    empty = (np.zeros(0, dtype=np.float32), np.zeros(0, dtype=np.float32))
    if samples is None or rate <= 0 or columns <= 0:
        return empty
    mono = mono_samples(samples)
    if mono.size == 0:
        return empty
    begin = min(max(0, int(start * rate)), mono.size)
    finish = min(max(begin + 1, int(end * rate)), mono.size)
    chunk = mono[begin:finish]
    if chunk.size == 0:
        zeros = np.zeros(columns, dtype=np.float32)
        return zeros, zeros.copy()
    scale = track_peak(mono)
    edges = np.linspace(0, chunk.size, columns + 1, dtype=np.int64)
    mins = np.empty(columns, dtype=np.float32)
    maxs = np.empty(columns, dtype=np.float32)
    for index in range(columns):
        left = int(edges[index])
        right = max(left + 1, int(edges[index + 1]))
        piece = chunk[left:right]
        if piece.size == 0:
            mins[index] = 0.0
            maxs[index] = 0.0
            continue
        mins[index] = float(piece.min()) / scale
        maxs[index] = float(piece.max()) / scale
    np.clip(mins, -1.0, 1.0, out=mins)
    np.clip(maxs, -1.0, 1.0, out=maxs)
    return mins, maxs
