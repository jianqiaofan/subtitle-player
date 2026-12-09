"""标尺、主波形、频谱、缩略图和滚动条。视图状态不放进样本里。"""

from __future__ import annotations

import math

import numpy as np
from PyQt6.QtCore import QEasingCurve, QLineF, QPointF, QRectF, Qt, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor, QMouseEvent, QPainter, QPen, QWheelEvent
from PyQt6.QtWidgets import QScrollBar, QVBoxLayout, QWidget

from core.audio_document import DocumentView, ViewState, choose_tick, format_tick, viewport_pixels
from core.audio_peaks import PeakPyramid
from core.capture_edit import TakeEditor

_DB_TICKS = (0, -6, -12, -24, -48)
_LEFT = 46


class WaveStage(QWidget):
    """播放状态下的整块波形区。"""

    seekRequested = pyqtSignal(float)
    selectionChanged = pyqtSignal(object)
    hoverChanged = pyqtSignal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.view = ViewState()
        self.doc = DocumentView()
        self.editor: TakeEditor | None = None
        self.peaks = PeakPyramid([])
        self.playhead = 0.0
        self.mode = "wave"  # wave / spectrum / split
        self.space_held = False
        self.space_dragged = False
        self._canvas = _Canvas(self)
        self._scroll = QScrollBar(Qt.Orientation.Horizontal)
        self._scroll.setObjectName("waveScroll")
        self._scroll.valueChanged.connect(self._on_scroll)
        self._scroll_scale = 1000
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self._canvas, 1)
        layout.addWidget(self._scroll)
        self.setMinimumHeight(320)
        self._zoom = QVariantAnimation(self)
        self._zoom.setDuration(140)
        self._zoom.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._zoom.valueChanged.connect(self._on_zoom_frame)
        self._revision = 0
        self._zoom_anchor_x = 0.0
        self._zoom_anchor_time = 0.0

    def set_editor(self, editor: TakeEditor, peaks: PeakPyramid, *, fit: bool = True) -> None:
        self.editor = editor
        self.peaks = peaks
        self.playhead = min(self.playhead, editor.seconds)
        self._revision += 1
        self._canvas._spectrum_key = None
        if fit:
            self.view.fit(self._plot_width(), editor.seconds)
        else:
            self.view.clamp(self._plot_width(), editor.seconds)
        self._sync_scroll()
        self._canvas.update()

    def set_peaks(self, peaks: PeakPyramid) -> None:
        self.peaks = peaks
        self._revision += 1
        self._canvas._spectrum_key = None
        self._canvas.update()

    def refresh(self) -> None:
        self._canvas.update()

    def set_playhead(self, seconds: float, *, follow: bool = False) -> None:
        self.playhead = max(0.0, seconds)
        if follow and self.editor is not None:
            if self.view.ensure_playhead_visible(self.playhead, self._plot_width(), self.editor.seconds):
                self._sync_scroll()
        self._canvas.update()

    def selection_bounds(self) -> tuple[float, float] | None:
        return self.doc.normalized_selection()

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self._canvas.update()

    def clear_selection(self) -> None:
        self.doc.selection = None
        self.selectionChanged.emit(None)
        self._canvas.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.editor is not None:
            self.view.clamp(self._plot_width(), self.editor.seconds)
            self._sync_scroll()

    def _plot_width(self) -> float:
        return max(1.0, self._canvas.width() - _LEFT - 10)

    def _duration(self) -> float:
        return 0.0 if self.editor is None else self.editor.seconds

    def zoom_by(self, anchor_x: float, factor: float) -> None:
        if self.editor is None:
            return
        self._zoom.stop()
        self._zoom_anchor_x = anchor_x
        self._zoom_anchor_time = self.view.time_at(anchor_x)
        self._zoom.setStartValue(self.view.px_per_sec)
        target = self.view.px_per_sec * factor
        target = min(self._max_pps(), max(self._min_pps(), target))
        self._zoom.setEndValue(target)
        self._zoom.start()

    def _on_zoom_frame(self, value: object) -> None:
        if self.editor is None:
            return
        pps = float(value)
        self.view.px_per_sec = pps
        self.view.start = self._zoom_anchor_time - self._zoom_anchor_x / pps
        self.view.clamp(self._plot_width(), self.editor.seconds)
        self._sync_scroll()
        self._canvas.update()

    def _min_pps(self) -> float:
        duration = self._duration()
        width = self._plot_width()
        if duration <= 0:
            return 1.0
        return width / duration

    def _max_pps(self) -> float:
        rate = self.editor.sample_rate if self.editor is not None else 48000
        return float(max(rate, 200))

    def fit(self) -> None:
        if self.editor is None:
            return
        self._zoom.stop()
        self.view.fit(self._plot_width(), self.editor.seconds)
        self._sync_scroll()
        self._canvas.update()

    def pan_pixels(self, dx: float) -> None:
        if self.editor is None:
            return
        self.view.pan_pixels(dx, self._plot_width(), self.editor.seconds)
        self._sync_scroll()
        self._canvas.update()

    def seek_from_view(self, seconds: float) -> None:
        if self.editor is None:
            return
        self.playhead = min(max(0.0, seconds), self.editor.seconds)
        self._canvas.update()
        self.seekRequested.emit(self.playhead)

    def _sync_scroll(self) -> None:
        duration = self._duration()
        width = self._plot_width()
        visible = self.view.visible(width)
        self._scroll.blockSignals(True)
        span = max(0.0, duration - visible)
        self._scroll.setRange(0, max(0, int(span * self._scroll_scale)))
        self._scroll.setPageStep(max(1, int(visible * self._scroll_scale)))
        self._scroll.setValue(int(max(0.0, self.view.start) * self._scroll_scale))
        self._scroll.setEnabled(span > 0.01)
        self._scroll.blockSignals(False)

    def _on_scroll(self, value: int) -> None:
        if self.editor is None:
            return
        self.view.start = value / self._scroll_scale
        self.view.clamp(self._plot_width(), self.editor.seconds)
        self._canvas.update()

    def apply_minimap(self, start: float, end: float) -> None:
        if self.editor is None:
            return
        width = self._plot_width()
        duration = self.editor.seconds
        self.view.start = max(0.0, start)
        view = max(0.05, end - start)
        if width > 0:
            self.view.px_per_sec = width / view
        self.view.px_per_sec = min(self._max_pps(), max(self._min_pps(), self.view.px_per_sec))
        self.view.clamp(width, duration)
        self._sync_scroll()
        self._canvas.update()


class _Canvas(QWidget):
    def __init__(self, stage: WaveStage) -> None:
        super().__init__(stage)
        self.stage = stage
        self.setMinimumHeight(280)
        self.setMouseTracking(True)
        self._drag = ""
        self._press_x = 0.0
        self._press_start = 0.0
        self._press_view = 0.0
        self._press_sel: tuple[float, float] | None = None
        self._spectrum_key: tuple | None = None
        self._spectrum: list[float] = []

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.fillRect(self.rect(), QColor("#14181e"))
        stage = self.stage
        if stage.editor is None:
            painter.setPen(QColor("#8b939e"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "打开或录完一段音频后在这里播放")
            painter.end()
            return
        ruler, plot, mini = self._bands()
        self._paint_ruler(painter, ruler, plot)
        self._paint_db(painter, plot)
        if stage.mode == "spectrum":
            self._paint_spectrum(painter, plot)
        elif stage.mode == "split":
            top = QRectF(plot.left(), plot.top(), plot.width(), plot.height() * 0.58)
            bottom = QRectF(plot.left(), top.bottom() + 4, plot.width(), plot.bottom() - top.bottom() - 4)
            self._paint_wave(painter, top)
            self._paint_spectrum(painter, bottom)
        else:
            self._paint_wave(painter, plot)
        self._paint_selection(painter, plot)
        self._paint_playhead(painter, ruler.united(plot))
        self._paint_markers(painter, ruler)
        self._paint_minimap(painter, mini)
        painter.end()

    def _bands(self) -> tuple[QRectF, QRectF, QRectF]:
        rect = QRectF(self.rect().adjusted(0, 0, -1, -1))
        ruler = QRectF(rect.left(), rect.top(), rect.width(), 26)
        mini = QRectF(rect.left(), rect.bottom() - 42, rect.width(), 42)
        plot = QRectF(rect.left() + _LEFT, ruler.bottom() + 2, rect.width() - _LEFT - 8, mini.top() - ruler.bottom() - 8)
        return ruler, plot, mini

    def _paint_ruler(self, painter: QPainter, ruler: QRectF, plot: QRectF) -> None:
        stage = self.stage
        painter.setPen(QPen(QColor(255, 255, 255, 28)))
        painter.drawLine(int(plot.left()), int(ruler.bottom()), int(plot.right()), int(ruler.bottom()))
        step = choose_tick(stage.view.px_per_sec)
        start = stage.view.start
        first = int(start / step) * step
        if first < start:
            first += step
        painter.setPen(QColor("#9aa3ad"))
        x = first
        while x < start + stage.view.visible(plot.width()) + step:
            px = plot.left() + stage.view.x_at(x)
            if plot.left() - 2 <= px <= plot.right() + 2:
                painter.drawLine(int(px), int(ruler.bottom() - 8), int(px), int(ruler.bottom()))
                painter.drawText(int(px + 3), int(ruler.top() + 14), format_tick(x, step))
            x += step

    def _paint_db(self, painter: QPainter, plot: QRectF) -> None:
        painter.setPen(QColor("#667085"))
        for db in _DB_TICKS:
            amp = 10 ** (db / 20)
            for sign in (-1, 1) if db != 0 else (1,):
                y = plot.center().y() - sign * amp * (plot.height() / 2 - 4)
                painter.drawText(2, int(y + 4), "0" if db == 0 and sign > 0 else f"{db}")
                if db == 0:
                    break

    def _paint_wave(self, painter: QPainter, plot: QRectF) -> None:
        editor = self.stage.editor
        if editor is None or plot.width() < 2 or plot.height() < 8:
            return
        channels = editor.channels
        lane_h = plot.height() / channels
        start, end = self._frame_span(plot)
        cols = max(1, int(plot.width() * max(1.0, self.devicePixelRatioF())))
        mins, maxs, rms = self.stage.peaks.columns(editor.samples, start, end, cols)
        for channel in range(channels):
            lane = QRectF(plot.left(), plot.top() + channel * lane_h, plot.width(), lane_h)
            mid = lane.center().y()
            half = lane.height() / 2 - 3
            painter.setPen(QPen(QColor(45, 212, 191, 40), 1))
            painter.drawLine(int(lane.left()), int(mid), int(lane.right()), int(mid))
            painter.setPen(QPen(QColor("#2dd4bf"), 1))
            step = lane.width() / cols
            for index in range(cols):
                x = lane.left() + (index + 0.5) * step
                y1 = mid - float(maxs[index, channel]) * half
                y2 = mid - float(mins[index, channel]) * half
                painter.drawLine(QLineF(x, y1, x, y2))
            painter.setPen(QPen(QColor("#f8fafc"), 1))
            previous = None
            for index in range(0, cols, 2):
                x = lane.left() + (index + 0.5) * step
                y = mid - float(rms[index, channel]) * half
                if previous is not None:
                    painter.drawLine(QLineF(previous.x(), previous.y(), x, y))
                previous = QPointF(x, y)
            painter.setPen(QColor("#667085"))
            painter.drawText(int(lane.left() + 6), int(lane.top() + 14), f"声道 {channel + 1}")

    def _paint_spectrum(self, painter: QPainter, plot: QRectF) -> None:
        editor = self.stage.editor
        if editor is None or plot.width() < 4:
            return
        columns = self._spectrum_columns(plot)
        if not columns:
            return
        painter.setPen(Qt.PenStyle.NoPen)
        step = plot.width() / len(columns)
        for index, mag in enumerate(columns):
            height = max(1.0, mag * plot.height())
            color = QColor("#2dd4bf")
            color.setAlpha(40 + int(180 * mag))
            painter.setBrush(color)
            painter.drawRect(QRectF(plot.left() + index * step, plot.bottom() - height, max(1.0, step), height))

    def _spectrum_columns(self, plot: QRectF) -> list[float]:
        editor = self.stage.editor
        if editor is None:
            return []
        key = (
            self.stage._revision,
            round(self.stage.view.start, 4),
            round(self.stage.view.px_per_sec, 2),
            int(plot.width()),
            editor.frames,
        )
        if key == self._spectrum_key and self._spectrum:
            return self._spectrum
        count = max(16, int(plot.width() / 4))
        start, end = self._frame_span(plot)
        window = 1024
        hop = max(1, (end - start) // count)
        values: list[float] = []
        samples = editor.samples
        for index in range(count):
            center = min(samples.shape[0] - 1, start + index * hop)
            left = max(0, center - window // 2)
            piece = samples[left : left + window, 0]
            if piece.size < 32:
                values.append(0.0)
                continue
            spectrum = np_rfft_mag(piece)
            values.append(float(min(1.0, spectrum)))
        self._spectrum_key = key
        self._spectrum = values
        return values

    def _paint_selection(self, painter: QPainter, plot: QRectF) -> None:
        bounds = self.stage.doc.normalized_selection()
        if bounds is None:
            return
        x1 = plot.left() + self.stage.view.x_at(bounds[0])
        x2 = plot.left() + self.stage.view.x_at(bounds[1])
        left, right = sorted((x1, x2))
        left = max(plot.left(), left)
        right = min(plot.right(), right)
        if right <= left:
            return
        painter.fillRect(QRectF(left, plot.top(), right - left, plot.height()), QColor(244, 63, 94, 55))
        painter.setPen(QPen(QColor("#fb7185"), 1))
        painter.drawLine(int(left), int(plot.top()), int(left), int(plot.bottom()))
        painter.drawLine(int(right), int(plot.top()), int(right), int(plot.bottom()))

    def _paint_playhead(self, painter: QPainter, area: QRectF) -> None:
        plot_left = area.left() + _LEFT
        x = plot_left + self.stage.view.x_at(self.stage.playhead)
        if x < plot_left or x > area.right():
            return
        painter.setPen(QPen(QColor("#f8fafc"), 1.4))
        painter.drawLine(int(x), int(area.top() + 16), int(x), int(area.bottom()))

    def _paint_markers(self, painter: QPainter, ruler: QRectF) -> None:
        plot_left = ruler.left() + _LEFT
        painter.setPen(QColor("#fbbf24"))
        for marker in self.stage.doc.markers:
            x = plot_left + self.stage.view.x_at(marker.time)
            if x < plot_left or x > ruler.right():
                continue
            painter.drawText(int(x + 2), int(ruler.top() + 12), marker.name)

    def _paint_minimap(self, painter: QPainter, mini: QRectF) -> None:
        editor = self.stage.editor
        if editor is None:
            return
        painter.setPen(QPen(QColor(255, 255, 255, 30)))
        painter.drawRoundedRect(mini.adjusted(0, 2, 0, -2), 6, 6)
        inner = mini.adjusted(6, 8, -6, -8)
        cols = max(8, int(inner.width()))
        mins, maxs, _rms = self.stage.peaks.columns(editor.samples, 0, editor.frames, cols)
        mid = inner.center().y()
        half = inner.height() / 2
        painter.setPen(QPen(QColor("#2dd4bf"), 1))
        mono_max = maxs.max(axis=1)
        mono_min = mins.min(axis=1)
        step = inner.width() / cols
        for index in range(cols):
            x = inner.left() + (index + 0.5) * step
            painter.drawLine(QLineF(x, mid - float(mono_max[index]) * half, x, mid - float(mono_min[index]) * half))
        view = self.stage.view.visible(self.stage._plot_width())
        x0, x1 = viewport_pixels(self.stage.view.start, view, editor.seconds, inner.width())
        box = QRectF(inner.left() + x0, inner.top(), max(4.0, x1 - x0), inner.height())
        painter.setPen(QPen(QColor("#f8fafc"), 1))
        painter.setBrush(QColor(248, 250, 252, 28))
        painter.drawRect(box)

    def _frame_span(self, plot: QRectF) -> tuple[int, int]:
        editor = self.stage.editor
        assert editor is not None
        start = max(0, int(self.stage.view.start * editor.sample_rate))
        end = int((self.stage.view.start + self.stage.view.visible(plot.width())) * editor.sample_rate)
        end = min(editor.frames, max(start + 1, end))
        return start, end

    def wheelEvent(self, event: QWheelEvent) -> None:
        stage = self.stage
        if stage.editor is None:
            return
        plot = self._bands()[1]
        delta = event.angleDelta().y() or event.angleDelta().x()
        if delta == 0:
            return
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            stage.pan_pixels(delta / 120 * 80)
        else:
            anchor = event.position().x() - plot.left()
            factor = 1.15 if delta > 0 else 1 / 1.15
            stage.zoom_by(max(0.0, anchor), factor)
        event.accept()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        stage = self.stage
        if stage.editor is None or event.button() not in (
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.MiddleButton,
        ):
            return
        ruler, plot, mini = self._bands()
        self._press_x = event.position().x()
        self._press_start = stage.view.start
        if mini.contains(event.position()) and event.button() == Qt.MouseButton.LeftButton:
            self._press_view = stage.view.visible(stage._plot_width())
            self._drag = self._minimap_hit(event.position().x(), mini)
            return
        if event.button() == Qt.MouseButton.MiddleButton or stage.space_held:
            self._drag = "pan"
            stage.space_dragged = True
            return
        if not plot.contains(event.position()):
            self._drag = ""
            return
        local_x = event.position().x() - plot.left()
        if self._near_playhead(local_x):
            self._drag = "playhead"
            return
        edge = self._selection_edge(local_x)
        if edge:
            self._drag = edge
            self._press_sel = stage.doc.selection
            return
        self._drag = "select"
        time = self._time_at_plot(event.position().x(), plot)
        stage.doc.selection = (time, time)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        stage = self.stage
        if stage.editor is None:
            return
        ruler, plot, mini = self._bands()
        if self._drag == "pan":
            stage.view.start = self._press_start - (event.position().x() - self._press_x) / stage.view.px_per_sec
            stage.view.clamp(stage._plot_width(), stage.editor.seconds)
            stage._sync_scroll()
            self.update()
            return
        if self._drag in ("mini-move", "mini-left", "mini-right"):
            self._drag_minimap(event.position().x(), mini)
            return
        if self._drag == "playhead":
            stage.seek_from_view(self._time_at_plot(event.position().x(), plot))
            return
        if self._drag in ("edge-left", "edge-right", "select") and stage.doc.selection is not None:
            time = self._time_at_plot(event.position().x(), plot)
            left, right = stage.doc.selection
            if self._drag == "edge-left":
                stage.doc.selection = (time, right)
            elif self._drag == "edge-right":
                stage.doc.selection = (left, time)
            else:
                stage.doc.selection = (left, time)
            self.update()
            return
        if plot.contains(event.position()):
            self._emit_hover(event.position().x(), plot)
        else:
            stage.hoverChanged.emit("")

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        stage = self.stage
        drag = self._drag
        self._drag = ""
        if stage.editor is None:
            return
        _ruler, plot, mini = self._bands()
        if drag == "select":
            bounds = stage.doc.normalized_selection()
            if bounds is None or abs(event.position().x() - self._press_x) < 4:
                stage.doc.selection = None
                if plot.contains(event.position()) or abs(event.position().x() - self._press_x) < 4:
                    stage.seek_from_view(self._time_at_plot(event.position().x(), plot))
            stage.selectionChanged.emit(stage.doc.normalized_selection())
        elif drag in ("edge-left", "edge-right"):
            stage.selectionChanged.emit(stage.doc.normalized_selection())
        elif drag == "mini-click":
            self._jump_minimap(event.position().x(), mini)
        self.update()

    def _emit_hover(self, x: float, plot: QRectF) -> None:
        editor = self.stage.editor
        if editor is None:
            return
        time = min(editor.seconds, max(0.0, self._time_at_plot(x, plot)))
        frame = min(editor.frames - 1, max(0, int(time * editor.sample_rate)))
        amp = float(np_max_abs(editor.samples[frame]))
        db = -96.0 if amp <= 1e-8 else max(-96.0, 20 * math.log10(min(1.0, amp)))
        shown = "-∞" if db <= -96 else f"{db:.1f} dB"
        self.stage.hoverChanged.emit(f"{format_tick(time, 0.001)}    振幅 {amp:.3f}    {shown}")

    def _time_at_plot(self, x: float, plot: QRectF) -> float:
        return self.stage.view.time_at(x - plot.left())

    def _near_playhead(self, local_x: float) -> bool:
        return abs(local_x - self.stage.view.x_at(self.stage.playhead)) <= 7

    def _selection_edge(self, local_x: float) -> str:
        bounds = self.stage.doc.normalized_selection()
        if bounds is None:
            return ""
        left = self.stage.view.x_at(bounds[0])
        right = self.stage.view.x_at(bounds[1])
        if abs(local_x - left) <= 6:
            return "edge-left"
        if abs(local_x - right) <= 6:
            return "edge-right"
        return ""

    def _minimap_hit(self, x: float, mini: QRectF) -> str:
        editor = self.stage.editor
        if editor is None:
            return ""
        inner = mini.adjusted(6, 8, -6, -8)
        view = self.stage.view.visible(self.stage._plot_width())
        x0, x1 = viewport_pixels(self.stage.view.start, view, editor.seconds, inner.width())
        left = inner.left() + x0
        right = inner.left() + x1
        if abs(x - left) <= 6:
            return "mini-left"
        if abs(x - right) <= 6:
            return "mini-right"
        if left <= x <= right:
            return "mini-move"
        return "mini-click"

    def _jump_minimap(self, x: float, mini: QRectF) -> None:
        editor = self.stage.editor
        if editor is None or editor.seconds <= 0:
            return
        inner = mini.adjusted(6, 8, -6, -8)
        ratio = min(1.0, max(0.0, (x - inner.left()) / inner.width()))
        view = self.stage.view.visible(self.stage._plot_width())
        self.stage.apply_minimap(ratio * editor.seconds - view / 2, ratio * editor.seconds + view / 2)

    def _drag_minimap(self, x: float, mini: QRectF) -> None:
        editor = self.stage.editor
        if editor is None or editor.seconds <= 0:
            return
        inner = mini.adjusted(6, 8, -6, -8)
        delta = (x - self._press_x) / inner.width() * editor.seconds
        view = self._press_view
        start = self._press_start
        if self._drag == "mini-move":
            self.stage.apply_minimap(start + delta, start + view + delta)
        elif self._drag == "mini-left":
            self.stage.apply_minimap(start + delta, start + view)
        elif self._drag == "mini-right":
            self.stage.apply_minimap(start, start + view + delta)


def np_max_abs(frame) -> float:
    return float(np.max(np.abs(frame)))


def np_rfft_mag(piece) -> float:
    windowed = piece.astype(np.float64)
    if windowed.size < 32:
        return 0.0
    spec = np.abs(np.fft.rfft(windowed * np.hanning(windowed.size)))
    peak = float(spec[1:].max()) if spec.size > 1 else 0.0
    return min(1.0, peak / (windowed.size * 0.5 + 1e-9))
