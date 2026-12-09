"""音频抓取窗口：WASAPI 内录、实时波形、录完再落盘。"""

from __future__ import annotations

import json
import math
import os
import subprocess
import tempfile
from html import escape
from datetime import datetime
from pathlib import Path

import numpy as np
from PyQt6.QtCore import QPointF, QRectF, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPainterPath, QPen, QRadialGradient
from PyQt6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.app_paths import app_dir
from core.audio_decode import is_audio_file, load_audio
from core.audio_document import Marker, shift_markers, unshift_markers
from core.audio_export import estimate_bytes, export_take
from core.audio_peaks import PeakPyramid
from core.capture_edit import (
    EditError,
    TakeEditor,
    map_frame_after_removal,
    map_frame_after_restore,
    read_float_wav,
)
from core.loopback_capture import (
    LoopbackDevice,
    LoopbackError,
    LoopbackRecorder,
    list_loopback_devices,
    peak_to_db,
)
from gui.styles import DARK_STYLE
from gui.wave_stage import WaveStage

_SETTINGS = app_dir() / "capture_settings.json"
_TEMP_DIR = Path(tempfile.gettempdir()) / "subtitle-player-capture"

CAPTURE_STYLE = """
QMainWindow#captureWindow,
QMainWindow#captureWindow QWidget#captureRoot {
    background-color: #121418;
    color: #f4f6f8;
    font-family: "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 13px;
}
QMainWindow#captureWindow QLabel {
    background: transparent;
    color: #f4f6f8;
}
QLabel#captureTitle {
    font-size: 22px;
    font-weight: 700;
}
QLabel#captureHint,
QLabel#captureMeta {
    color: #8d96a0;
    font-size: 12px;
}
QLabel#captureHint a {
    color: #5eead4;
    text-decoration: underline;
}
QLabel#captureClock {
    font-size: 28px;
    font-weight: 700;
    color: #ffffff;
}
QLabel#captureLevel {
    color: #99f6e4;
    font-size: 13px;
}
QFrame#captureCard,
QFrame#captureSaveCard {
    background-color: #1c2128;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 14px;
}
QMainWindow#captureWindow QPushButton#capturePrimary {
    color: #ffffff;
    background-color: #2dd4bf;
    border: none;
    border-radius: 8px;
    padding: 8px 18px;
    font-weight: 700;
}
QMainWindow#captureWindow QPushButton#capturePrimary:hover {
    background-color: #5eead4;
}
QMainWindow#captureWindow QPushButton#capturePrimary:disabled {
    color: #667085;
    background-color: #2a313a;
}
QMainWindow#captureWindow QPushButton#captureGhost {
    color: #d5dbe3;
    background: transparent;
    border: 1px solid rgba(255, 255, 255, 0.16);
    border-radius: 8px;
    padding: 8px 16px;
}
QMainWindow#captureWindow QPushButton#captureGhost:hover {
    border: 1px solid rgba(45, 212, 191, 0.75);
    color: #ffffff;
}
QMainWindow#captureWindow QPushButton#captureGhost:disabled {
    color: #667085;
    border: 1px solid rgba(255, 255, 255, 0.08);
}
QMainWindow#captureWindow QPushButton#captureRound {
    padding: 0;
    margin: 0;
    border: none;
    background: transparent;
    min-width: 44px;
    max-width: 44px;
    min-height: 44px;
    max-height: 44px;
}
QMainWindow#captureWindow QLineEdit,
QMainWindow#captureWindow QComboBox {
    background-color: #121418;
    color: #f4f6f8;
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: 8px;
    padding: 6px 10px;
    min-height: 22px;
}
QMainWindow#captureWindow QCheckBox {
    color: #d5dbe3;
    spacing: 6px;
}
QMainWindow#captureWindow QSlider::groove:horizontal {
    height: 4px;
    background: #2a313a;
    border-radius: 2px;
}
QMainWindow#captureWindow QSlider::handle:horizontal {
    width: 12px;
    margin: -5px 0;
    background: #2dd4bf;
    border-radius: 6px;
}
QMainWindow#captureWindow QProgressBar {
    border: none;
    background: #222830;
    border-radius: 3px;
    max-height: 6px;
}
QMainWindow#captureWindow QProgressBar::chunk {
    background: #2dd4bf;
    border-radius: 3px;
}
"""


class _LoadThread(QThread):
    loaded = pyqtSignal(int, object, int)
    failed = pyqtSignal(int, str)

    def __init__(self, path: Path, generation: int) -> None:
        super().__init__()
        self._path = path
        self._generation = generation

    def run(self) -> None:
        try:
            samples, rate = load_audio(self._path)
        except Exception as exc:
            self.failed.emit(self._generation, str(exc))
            return
        self.loaded.emit(self._generation, samples, int(rate))


class _PeakThread(QThread):
    ready = pyqtSignal(int, object)

    def __init__(self, samples: np.ndarray, generation: int) -> None:
        super().__init__()
        self._samples = samples
        self._generation = generation

    def run(self) -> None:
        self.ready.emit(self._generation, PeakPyramid.build(self._samples))


class WaveformView(QWidget):
    playheadPicked = pyqtSignal(float)
    selectionChanged = pyqtSignal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._peaks: tuple[float, ...] = ()
        self._live = False
        self._interactive = False
        self.playhead: float | None = None
        self.selection: tuple[float, float] | None = None
        self.playback: float | None = None
        self._press_x = 0.0
        self._dragging = False
        self.setMinimumHeight(220)
        self.setMouseTracking(False)

    def set_peaks(self, peaks: tuple[float, ...], live: bool) -> None:
        self._peaks = peaks
        self._live = live
        self.update()

    def set_interactive(self, enabled: bool) -> None:
        self._interactive = enabled and not self._live
        self.setCursor(
            Qt.CursorShape.PointingHandCursor if self._interactive else Qt.CursorShape.ArrowCursor
        )
        if not self._interactive:
            self.playhead = None
            self.selection = None
            self.playback = None
            self._dragging = False
        self.update()

    def clear_selection(self) -> None:
        self.selection = None
        self._dragging = False
        self.update()

    def set_playback(self, ratio: float | None) -> None:
        self.playback = None if ratio is None else min(1.0, max(0.0, ratio))
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if not self._interactive or event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        self._press_x = event.position().x()
        self._dragging = False
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not self._interactive or not event.buttons() & Qt.MouseButton.LeftButton:
            super().mouseMoveEvent(event)
            return
        if abs(event.position().x() - self._press_x) >= 5:
            self._dragging = True
            start = self._ratio_for_x(self._press_x)
            end = self._ratio_for_x(event.position().x())
            if start is not None and end is not None:
                self.selection = (start, end)
                self.update()
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if not self._interactive or event.button() != Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(event)
            return
        if self._dragging and self.selection is not None:
            left, right = sorted(self.selection)
            if abs(right - left) < 0.002:
                self.selection = None
                self.selectionChanged.emit(None)
            else:
                self.selection = (left, right)
                self.selectionChanged.emit(self.selection)
        else:
            ratio = self._ratio_for_x(event.position().x())
            self.selection = None
            self.selectionChanged.emit(None)
            if ratio is not None:
                self.playhead = ratio
                self.playheadPicked.emit(ratio)
        self._dragging = False
        self.update()
        event.accept()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(1, 1, -2, -2)
        painter.setPen(QPen(QColor(255, 255, 255, 28)))
        painter.setBrush(QColor("#14181e"))
        painter.drawRoundedRect(rect, 16, 16)
        mid = rect.center().y()
        painter.setPen(QPen(QColor(45, 212, 191, 50), 1))
        plot = rect.adjusted(18, 18, -18, -18)
        painter.drawLine(int(plot.left()), int(mid), int(plot.right()), int(mid))
        peaks = self._peaks
        if not peaks:
            painter.setPen(QColor("#8b939e"))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "等待内录。播放一段声音后再开始。")
            painter.end()
            return
        count = len(peaks)
        if self._live:
            step = 3.0
            width = step * max(count - 1, 1)
            origin = plot.right() - width
            if origin < plot.left():
                origin = plot.left()
                step = plot.width() / max(count - 1, 1)
        else:
            origin = plot.left()
            step = plot.width() / max(count - 1, 1)
        half = plot.height() / 2
        path = QPainterPath()
        path.moveTo(origin, mid)
        for index, peak in enumerate(peaks):
            x = origin + index * step
            y = mid - min(peak, 1.0) * half
            path.lineTo(x, y)
        last_x = origin + (count - 1) * step
        for index, peak in enumerate(reversed(peaks)):
            x = last_x - index * step
            y = mid + min(peak, 1.0) * half
            path.lineTo(x, y)
        path.closeSubpath()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(45, 212, 191, 70))
        painter.drawPath(path)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#5eead4"), 1.6))
        painter.drawPath(path)
        if not self._live and self.selection is not None:
            left, right = self.selection
            x1 = plot.left() + min(left, right) * plot.width()
            x2 = plot.left() + max(left, right) * plot.width()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(244, 63, 94, 70))
            painter.drawRect(int(x1), int(plot.top()), max(1, int(x2 - x1)), int(plot.height()))
        if not self._live and self.playhead is not None:
            self._draw_marker(painter, plot, self.playhead, QColor("#f8fafc"))
        if not self._live and self.playback is not None:
            self._draw_marker(painter, plot, self.playback, QColor("#fbbf24"))
        painter.end()

    def _draw_marker(self, painter: QPainter, plot, ratio: float, color: QColor) -> None:
        x = int(plot.left() + min(1.0, max(0.0, ratio)) * plot.width())
        painter.setPen(QPen(color, 1.6))
        painter.drawLine(x, int(plot.top()), x, int(plot.bottom()))

    def _ratio_for_x(self, x: float) -> float | None:
        plot = self.rect().adjusted(1, 1, -2, -2).adjusted(18, 18, -18, -18)
        if plot.width() <= 1:
            return None
        return min(1.0, max(0.0, (x - plot.left()) / plot.width()))


class LevelMeter(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._peak = 0.0
        self.setMinimumHeight(14)
        self.setMinimumWidth(180)

    def set_peak(self, peak: float) -> None:
        self._peak = peak
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(0, 2, -1, -2)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#222830"))
        painter.drawRoundedRect(rect, 5, 5)
        span = rect.width() * max(0.0, min(self._peak, 1.0))
        color = QColor("#e11d48") if self._peak >= 0.98 else QColor("#2dd4bf")
        if span > 1:
            painter.setBrush(color)
            painter.drawRoundedRect(int(rect.left()), int(rect.top()), int(span), int(rect.height()), 5, 5)
        painter.end()


class _RoundIconButton(QPushButton):
    """正圆图标。kind 为 record、play、cut、undo、redo。"""

    _SIZE = 44

    def __init__(self, kind: str, parent=None) -> None:
        super().__init__(parent)
        self._kind = kind
        self._playing = False
        self._recording = False
        self.setObjectName("captureRound")
        self.setFixedSize(self._SIZE, self._SIZE)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setStyleSheet(
            "QPushButton#captureRound {"
            "padding: 0; margin: 0; border: none; background: transparent;"
            "min-width: 44px; max-width: 44px; min-height: 44px; max-height: 44px;"
            "}"
        )

    def set_playing(self, playing: bool) -> None:
        self._playing = playing
        self.update()

    def set_recording(self, recording: bool) -> None:
        self._recording = recording
        self.setToolTip("停止录音" if recording else "开始录音")
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        disc = self._disc()
        active = self._kind == "play" and self._playing and self.isEnabled()
        self._paint_disc(painter, disc, active)
        if not self.isEnabled():
            painter.setOpacity(0.38)
        color = QColor("#10211e") if active else QColor("#f4f7f8")
        if self._kind == "play":
            self._paint_play(painter, disc, color)
        elif self._kind == "cut":
            self._paint_scissors(painter, disc, color)
        elif self._kind == "undo":
            self._paint_arc_arrow(painter, disc, color, 210, 292)
        elif self._kind == "redo":
            self._paint_arc_arrow(painter, disc, color, -30, -292)
        elif self._kind == "record":
            self._paint_record(painter, disc)
        painter.end()

    def _disc(self) -> QRectF:
        side = float(min(self.width(), self.height()))
        return QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side).adjusted(1, 1, -1, -1)

    def _paint_disc(self, painter: QPainter, disc: QRectF, active: bool) -> None:
        center = disc.center()
        gradient = QRadialGradient(center.x(), disc.top() + disc.height() * 0.32, disc.width() * 0.72)
        if active:
            gradient.setColorAt(0, QColor("#7af0e0"))
            gradient.setColorAt(1, QColor("#14b8a6"))
            border = QColor("#99f6e4")
        else:
            gradient.setColorAt(0, QColor("#313843"))
            gradient.setColorAt(1, QColor("#171b21"))
            border = QColor("#5eead4") if self.underMouse() and self.isEnabled() else QColor(255, 255, 255, 42)
        painter.setPen(QPen(border, 1.15))
        painter.setBrush(gradient)
        painter.drawEllipse(disc)
        painter.save()
        clip = QPainterPath()
        clip.addEllipse(disc.adjusted(1, 1, -1, -1))
        painter.setClipPath(clip)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 28 if not active else 50))
        painter.drawEllipse(disc.adjusted(disc.width() * 0.18, 2, -disc.width() * 0.18, -disc.height() * 0.62))
        painter.restore()

    def _paint_play(self, painter: QPainter, disc: QRectF, color: QColor) -> None:
        center = disc.center()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        if self._playing:
            painter.drawRoundedRect(QRectF(center.x() - 5.6, center.y() - 5.5, 3.2, 11), 1.4, 1.4)
            painter.drawRoundedRect(QRectF(center.x() + 2.4, center.y() - 5.5, 3.2, 11), 1.4, 1.4)
            return
        path = QPainterPath()
        path.moveTo(center.x() - 3.2, center.y() - 6.4)
        path.lineTo(center.x() - 3.2, center.y() + 6.4)
        path.lineTo(center.x() + 7.2, center.y())
        path.closeSubpath()
        painter.setPen(QPen(color, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPath(path)

    def _paint_scissors(self, painter: QPainter, disc: QRectF, color: QColor) -> None:
        center = disc.center()
        cx, cy = center.x(), center.y() + 0.4
        painter.setBrush(color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPath(self._blade(cx - 4.2, cy + 3.6, cx + 6.4, cy - 7.2, 1.55))
        painter.drawPath(self._blade(cx + 4.2, cy + 3.6, cx - 6.4, cy - 7.2, 1.55))
        painter.setPen(QPen(color, 1.45))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QRectF(cx - 9.2, cy + 2.2, 6.2, 6.2))
        painter.drawEllipse(QRectF(cx + 3.0, cy + 2.2, 6.2, 6.2))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(QRectF(cx - 1.7, cy - 1.7, 3.4, 3.4))

    @staticmethod
    def _blade(x0: float, y0: float, x1: float, y1: float, width: float) -> QPainterPath:
        dx, dy = x1 - x0, y1 - y0
        length = math.hypot(dx, dy) or 1
        nx, ny = -dy / length * width, dx / length * width
        path = QPainterPath()
        path.moveTo(x0 + nx, y0 + ny)
        path.lineTo(x1, y1)
        path.lineTo(x0 - nx, y0 - ny)
        path.closeSubpath()
        return path

    def _paint_arc_arrow(self, painter: QPainter, disc: QRectF, color: QColor, start: float, span: float) -> None:
        radius = disc.width() * 0.27
        bounds = QRectF(disc.center().x() - radius, disc.center().y() - radius, radius * 2, radius * 2)
        painter.setPen(QPen(color, 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawArc(bounds, int(start * 16), int(span * 16))
        end = math.radians(start + span)
        x = bounds.center().x() + radius * math.cos(end)
        y = bounds.center().y() - radius * math.sin(end)
        direction = 1 if span >= 0 else -1
        tx = -math.sin(end) * direction
        ty = -math.cos(end) * direction
        px, py = -ty, tx
        path = QPainterPath()
        path.moveTo(x + tx * 4.4, y + ty * 4.4)
        path.lineTo(x - tx * 3.1 + px * 3.3, y - ty * 3.1 + py * 3.3)
        path.lineTo(x - tx * 1.2, y - ty * 1.2)
        path.lineTo(x - tx * 3.1 - px * 3.3, y - ty * 3.1 - py * 3.3)
        path.closeSubpath()
        painter.setPen(QPen(color, 0.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(color)
        painter.drawPath(path)

    def _paint_record(self, painter: QPainter, disc: QRectF) -> None:
        center = disc.center()
        color = QRadialGradient(center.x() - 2.2, center.y() - 2.4, 11)
        color.setColorAt(0, QColor("#ffb4ab"))
        color.setColorAt(0.42, QColor("#ff3b30"))
        color.setColorAt(1, QColor("#c4121a"))
        if not self.isEnabled():
            painter.setOpacity(0.4)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        if self._recording:
            painter.drawRoundedRect(QRectF(center.x() - 5.5, center.y() - 5.5, 11, 11), 2.2, 2.2)
        else:
            painter.drawEllipse(QRectF(center.x() - 7.2, center.y() - 7.2, 14.4, 14.4))


class CaptureWindow(QMainWindow):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("captureWindow")
        self.setWindowTitle("音频抓取")
        self.setMinimumSize(960, 860)
        self.resize(1080, 920)
        self.setStyleSheet(DARK_STYLE + CAPTURE_STYLE)
        self._recorder = LoopbackRecorder()
        self._devices: list[LoopbackDevice] = []
        self._name_edited = False
        self._take_ready = False
        self._suggested_name = _suggested_name()
        self._editor: TakeEditor | None = None
        self._playhead_frame: int | None = None
        self._sink: QAudioSink | None = None
        self._play_io = None
        self._play_origin = 0
        self._play_pos = 0
        self._play_int16 = False
        self._playing = False
        self._play_cursor = 0.0
        self._play_speed = 1.0
        self._segment_source_start = 0.0
        self._hit_end = False
        self._marker_undo: list[tuple[float, float, list[Marker]]] = []
        self._marker_redo: list[tuple[float, float, list[Marker]]] = []
        self._generation = 0
        self._load_generation = 0
        self._peak_thread: _PeakThread | None = None
        self._load_thread: _LoadThread | None = None
        self._jobs: list[QThread] = []
        self.setAcceptDrops(True)

        root = QWidget()
        root.setObjectName("captureRoot")
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(28, 22, 28, 20)
        layout.setSpacing(14)
        layout.addWidget(self._build_header())
        layout.addWidget(self._build_device_row())
        self._stack = QStackedWidget()
        self._wave = WaveformView()
        self._wave.playheadPicked.connect(self._on_playhead_picked)
        self._wave.selectionChanged.connect(self._on_selection_changed)
        self._stage = WaveStage()
        self._stage.seekRequested.connect(self._on_seek)
        self._stage.selectionChanged.connect(self._on_stage_selection)
        self._stage.hoverChanged.connect(self._on_hover)
        self._stage.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._stack.addWidget(self._wave)
        self._stack.addWidget(self._stage)
        layout.addWidget(self._stack, 1)
        self._edit_hint = QLabel("录音停止或打开文件后，可以播放、缩放，并移除选区。")
        self._edit_hint.setObjectName("captureHint")
        self._edit_hint.setWordWrap(True)
        layout.addWidget(self._edit_hint)
        layout.addLayout(self._build_meters())
        layout.addWidget(self._build_record_row())
        layout.addWidget(self._build_transport())
        layout.addWidget(self._build_save_card())
        self._status = QLabel("选择播放设备后开始。录的是系统正在播出的声音。")
        self._status.setObjectName("captureHint")
        self._status.setWordWrap(True)
        self._status.setTextFormat(Qt.TextFormat.RichText)
        self._status.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self._status.setOpenExternalLinks(False)
        self._status.linkActivated.connect(self._open_saved_link)
        layout.addWidget(self._status)

        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._play_timer = QTimer(self)
        self._play_timer.setInterval(20)
        self._play_timer.timeout.connect(self._feed_playback)
        self._reload_devices()
        self._apply_saved_directory()
        _sweep_temp_files()

    def _build_header(self) -> QWidget:
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        title = QLabel("音频抓取")
        title.setObjectName("captureTitle")
        layout.addWidget(title)
        hint = QLabel("无损内录电脑正在播放的声音，不使用麦克风。临时文件在确认保存后才会移动到你选的位置。")
        hint.setObjectName("captureHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        return box

    def _build_device_row(self) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        label = QLabel("播放设备")
        layout.addWidget(label)
        self._device = QComboBox()
        self._device.currentIndexChanged.connect(self._on_device_changed)
        layout.addWidget(self._device, 1)
        self._format = QLabel("—")
        self._format.setObjectName("captureMeta")
        layout.addWidget(self._format)
        return row

    def _build_meters(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self._clock = QLabel("00:00:00")
        self._clock.setObjectName("captureClock")
        row.addWidget(self._clock)
        row.addStretch()
        meter_box = QVBoxLayout()
        meter_box.setSpacing(4)
        self._level = QLabel("峰值  -∞ dB")
        self._level.setObjectName("captureLevel")
        self._level.setAlignment(Qt.AlignmentFlag.AlignRight)
        self._meter = LevelMeter()
        meter_box.addWidget(self._level)
        meter_box.addWidget(self._meter)
        row.addLayout(meter_box)
        return row

    def _build_transport(self) -> QWidget:
        box = QWidget()
        outer = QVBoxLayout(box)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(8)
        self._open = QPushButton("打开文件")
        self._open.setObjectName("captureGhost")
        self._open.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open.clicked.connect(self._open_audio)
        self._speed = QComboBox()
        for label, value in (("0.5×", 0.5), ("0.75×", 0.75), ("1×", 1.0), ("1.25×", 1.25), ("1.5×", 1.5), ("2×", 2.0)):
            self._speed.addItem(label, value)
        self._speed.setCurrentIndex(2)
        self._speed.currentIndexChanged.connect(self._on_speed_changed)
        self._volume = QSlider(Qt.Orientation.Horizontal)
        self._volume.setRange(0, 100)
        self._volume.setValue(100)
        self._volume.setFixedWidth(92)
        self._volume.valueChanged.connect(self._on_volume)
        self._follow = QCheckBox("跟随")
        self._follow.setChecked(True)
        self._follow.toggled.connect(self._on_follow)
        self._loop = QCheckBox("循环")
        self._loop.toggled.connect(self._on_loop)
        self._view_mode = QComboBox()
        self._view_mode.addItem("波形", "wave")
        self._view_mode.addItem("频谱", "spectrum")
        self._view_mode.addItem("分屏", "split")
        self._view_mode.currentIndexChanged.connect(self._on_view_mode)
        self._help = QPushButton("?")
        self._help.setObjectName("captureGhost")
        self._help.setFixedWidth(36)
        self._help.setCursor(Qt.CursorShape.PointingHandCursor)
        self._help.clicked.connect(self._show_help)
        self._time_label = QLabel("00:00:00.0 / 00:00:00.0")
        self._time_label.setObjectName("captureMeta")
        row.addWidget(self._open)
        row.addWidget(self._speed)
        row.addWidget(QLabel("音量"))
        row.addWidget(self._volume)
        row.addWidget(self._follow)
        row.addWidget(self._loop)
        row.addWidget(self._view_mode)
        row.addWidget(self._help)
        row.addStretch()
        row.addWidget(self._time_label)
        outer.addLayout(row)
        self._hover = QLabel("")
        self._hover.setObjectName("captureHint")
        outer.addWidget(self._hover)
        self._busy = QProgressBar()
        self._busy.setTextVisible(False)
        self._busy.setFixedHeight(6)
        self._busy.setVisible(False)
        outer.addWidget(self._busy)
        return box

    def _build_record_row(self) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addStretch()
        layout.addWidget(self._build_record_button())
        self._play = _RoundIconButton("play")
        self._remove = _RoundIconButton("cut")
        self._undo = _RoundIconButton("undo")
        self._redo = _RoundIconButton("redo")
        self._play.setToolTip("播放")
        self._remove.setToolTip("移除")
        self._undo.setToolTip("撤销")
        self._redo.setToolTip("反撤销")
        self._play.clicked.connect(self._toggle_playback)
        self._remove.clicked.connect(self._remove_selection)
        self._undo.clicked.connect(self._undo_removal)
        self._redo.clicked.connect(self._redo_removal)
        for button in (self._play, self._remove, self._undo, self._redo):
            button.setEnabled(False)
            layout.addWidget(button)
        layout.addStretch()
        return row

    def _build_record_button(self) -> QPushButton:
        self._record = _RoundIconButton("record")
        self._record.setToolTip("开始录音")
        self._record.clicked.connect(self._toggle_record)
        return self._record

    def _build_save_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("captureSaveCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)
        title = QLabel("保存位置")
        layout.addWidget(title)
        path_row = QHBoxLayout()
        self._path = QLineEdit()
        self._path.setPlaceholderText("录完后选择保存到哪里")
        self._path.textEdited.connect(self._on_path_edited)
        browse = QPushButton("选择位置")
        browse.setObjectName("captureGhost")
        browse.setCursor(Qt.CursorShape.PointingHandCursor)
        browse.clicked.connect(self._browse)
        path_row.addWidget(self._path, 1)
        path_row.addWidget(browse)
        layout.addLayout(path_row)
        self._save_meta = QLabel("录音结束后可以改文件名和文件夹，再点保存。")
        self._save_meta.setObjectName("captureHint")
        self._save_meta.setWordWrap(True)
        layout.addWidget(self._save_meta)
        actions = QHBoxLayout()
        actions.addStretch()
        self._discard = QPushButton("放弃")
        self._discard.setObjectName("captureGhost")
        self._discard.setCursor(Qt.CursorShape.PointingHandCursor)
        self._discard.setEnabled(False)
        self._discard.clicked.connect(self._discard_take)
        self._save = QPushButton("保存录音")
        self._save.setObjectName("capturePrimary")
        self._save.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save.setEnabled(False)
        self._save.clicked.connect(self._save_take)
        self._channel_choice = QComboBox()
        self._channel_choice.addItem("单声道", 1)
        self._channel_choice.addItem("双声道", 2)
        self._channel_choice.setCurrentIndex(0)
        self._channel_choice.currentIndexChanged.connect(self._on_export_changed)
        self._format_choice = QComboBox()
        self._format_choice.addItem("WAV(48 kHz、32位)", "wav32")
        self._format_choice.addItem("WAV(48 kHz、16位)", "wav16")
        self._format_choice.addItem("FLAC", "flac")
        self._format_choice.addItem("MP3", "mp3")
        self._format_choice.currentIndexChanged.connect(self._on_export_changed)
        self._estimate = QLabel("预估 —")
        self._estimate.setObjectName("captureMeta")
        actions.addWidget(self._discard)
        actions.addWidget(self._save)
        actions.addWidget(self._channel_choice)
        actions.addWidget(self._format_choice)
        actions.addWidget(self._estimate)
        layout.addLayout(actions)
        return card

    def _reload_devices(self) -> None:
        self._device.blockSignals(True)
        self._device.clear()
        self._devices = []
        try:
            self._devices = list_loopback_devices()
        except LoopbackError as exc:
            self._status.setText(str(exc))
            self._record.setEnabled(False)
        else:
            if not self._devices:
                self._status.setText("没有找到可内录的播放设备。")
                self._record.setEnabled(False)
            else:
                for device in self._devices:
                    self._device.addItem(device.label, device.index)
                default = next((index for index, item in enumerate(self._devices) if item.is_default), 0)
                self._device.setCurrentIndex(default)
        self._device.blockSignals(False)
        self._on_device_changed()

    def _current_device(self) -> LoopbackDevice | None:
        row = self._device.currentIndex()
        if row < 0 or row >= len(self._devices):
            return None
        return self._devices[row]

    def _on_device_changed(self) -> None:
        device = self._current_device()
        if device is None:
            self._format.setText("—")
            return
        channels = "立体声" if device.channels == 2 else f"{device.channels} 声道"
        self._format.setText(f"{device.sample_rate} Hz · {channels} · 32-bit float WAV")

    def _toggle_record(self) -> None:
        if self._recorder.is_running:
            self._stop_recording()
            return
        if self._take_ready:
            answer = QMessageBox.question(
                self,
                "还有未保存的录音",
                "上一段还没保存。开始新的录音会丢掉它。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            self._stop_playback()
            self._clear_editor()
            self._delete_temp()
        self._start_recording()

    def _start_recording(self) -> None:
        device = self._current_device()
        if device is None:
            return
        if not self._name_edited:
            self._suggested_name = _suggested_name()
            self._show_destination()
        try:
            self._recorder.start(device, _TEMP_DIR)
        except LoopbackError as exc:
            QMessageBox.warning(self, "无法开始", str(exc))
            return
        except Exception as exc:
            QMessageBox.warning(self, "无法开始", f"打开内录设备失败：\n{exc}")
            return
        self._stop_playback()
        self._clear_editor()
        self._take_ready = False
        self._save.setEnabled(False)
        self._discard.setEnabled(False)
        self._device.setEnabled(False)
        self._set_recording_button(True)
        self._stack.setCurrentIndex(0)
        self._wave.set_interactive(False)
        self._status.setText("正在内录。停止后选择保存位置。")

    def _stop_recording(self) -> None:
        self._recorder.stop()
        self._device.setEnabled(True)
        self._set_recording_button(False)
        snapshot = self._recorder.snapshot()
        path = self._recorder.path
        if snapshot.error:
            self._status.setText(f"录音中断：{snapshot.error}")
        if path is None or not path.is_file() or path.stat().st_size <= 44:
            self._status.setText(self._status.text() or "没有录到声音。")
            self._delete_temp()
            return
        try:
            samples, rate = read_float_wav(path)
            self._editor = TakeEditor(samples, rate)
        except EditError as exc:
            self._status.setText(f"录音已停，但暂时不能剪辑：{exc}")
            self._editor = None
        self._take_ready = True
        self._save.setEnabled(True)
        self._discard.setEnabled(True)
        self._playhead_frame = None
        if self._editor is None:
            self._clock.setText(_format_clock(snapshot.seconds))
            self._wave.set_peaks(snapshot.overview_peaks, live=False)
            self._wave.set_interactive(False)
        else:
            self._show_editor(fit=True)
        self._status.setText("录音已停。空格播放或暂停。单击定位，拖动框选，滚轮以光标为中心缩放。")

    def _save_take(self) -> None:
        editor = self._editor
        source = self._recorder.path
        has_source = source is not None and source.is_file()
        if editor is None and not has_source:
            QMessageBox.information(self, "没有录音", "没有可保存的录音。")
            self._reset_take()
            return
        target = self._destination_path()
        if target is None:
            return
        if target.exists():
            answer = QMessageBox.question(
                self,
                "覆盖文件",
                f"{target.name} 已经存在，要覆盖吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        target.parent.mkdir(parents=True, exist_ok=True)
        self._stop_playback()
        try:
            if self._editor is not None:
                samples, rate = self._editor.samples, self._editor.sample_rate
            elif source is not None:
                samples, rate = read_float_wav(source)
            else:
                raise EditError("没有可保存的录音")
            export_take(target, samples, rate, self._export_channels(), self._export_kind())
            self._delete_temp()
        except (OSError, EditError) as exc:
            QMessageBox.warning(self, "保存失败", str(exc))
            return
        self._remember_directory(target.parent)
        self._recorder.path = None
        self._clear_editor()
        self._reset_take()
        self._name_edited = False
        self._suggested_name = _suggested_name()
        self._show_destination()
        shown = escape(str(target))
        self._status.setText(f'已保存到 <a href="{escape(str(target), quote=True)}">{shown}</a>')

    def _open_saved_link(self, href: str) -> None:
        path = Path(href)
        if not path.exists():
            self._status.setText("这个文件已经不在原来的位置。")
            return
        if path.is_file():
            subprocess.Popen(["explorer", f"/select,{path}"])
            return
        os.startfile(path)

    def _discard_take(self) -> None:
        if self._recorder.is_running:
            return
        if not _confirm_discard(self):
            return
        self._stop_playback()
        self._clear_editor()
        self._delete_temp()
        self._reset_take()
        self._wave.set_peaks((), live=False)
        self._status.setText("已放弃这段录音。")

    def _browse(self) -> None:
        current = self._destination_path()
        initial = str(current if current is not None else _default_directory())
        chosen, _ = QFileDialog.getSaveFileName(
            self,
            "选择保存位置",
            initial,
            self._save_filter(),
        )
        if not chosen:
            return
        path = Path(chosen).with_suffix(self._export_suffix())
        self._path.setText(str(path))
        self._name_edited = True
        self._remember_directory(path.parent)
        self._refresh_estimate()

    def _tick(self) -> None:
        snapshot = self._recorder.snapshot()
        if snapshot.running:
            self._clock.setText(_format_clock(snapshot.seconds))
            self._wave.set_peaks(snapshot.live_peaks, live=True)
            self._meter.set_peak(snapshot.peak)
            db = peak_to_db(snapshot.peak)
            clip = "  ·  削波" if snapshot.peak >= 0.98 else ""
            shown = "-∞" if db <= -96 else f"{db:.1f}"
            self._level.setText(f"峰值  {shown} dB{clip}")
            self._refresh_estimate()
        if snapshot.error and not snapshot.running and self._record.property("recording"):
            self._stop_recording()

    def _show_destination(self) -> None:
        directory = _saved_directory()
        name = Path(self._suggested_name).with_suffix(self._export_suffix())
        self._path.setText(str(directory / name))
        self._refresh_estimate()

    def _apply_saved_directory(self) -> None:
        self._show_destination()

    def _destination_path(self) -> Path | None:
        text = self._path.text().strip().strip('"')
        if not text:
            QMessageBox.information(self, "保存位置", "请先选择保存位置。")
            return None
        path = Path(text)
        suffix = self._export_suffix()
        if path.suffix.lower() != suffix:
            path = path.with_suffix(suffix)
            self._path.setText(str(path))
        return path

    def _export_channels(self) -> int:
        value = self._channel_choice.currentData()
        return 1 if value != 2 else 2

    def _export_kind(self) -> str:
        kind = self._format_choice.currentData()
        return str(kind or "wav32")

    def _export_suffix(self) -> str:
        return ".mp3" if self._export_kind() == "mp3" else ".flac" if self._export_kind() == "flac" else ".wav"

    def _save_filter(self) -> str:
        kind = self._export_kind()
        if kind == "flac":
            return "FLAC 音频 (*.flac)"
        if kind == "mp3":
            return "MP3 音频 (*.mp3)"
        return "WAV 音频 (*.wav)"

    def _on_export_changed(self) -> None:
        text = self._path.text().strip().strip('"')
        if text:
            path = Path(text).with_suffix(self._export_suffix())
            if str(path) != text:
                self._path.setText(str(path))
        self._refresh_estimate()

    def _estimate_seconds(self) -> float:
        if self._recorder.is_running:
            return self._recorder.snapshot().seconds
        if self._editor is not None:
            return self._editor.seconds
        return 0.0

    def _refresh_estimate(self) -> None:
        if not hasattr(self, "_estimate"):
            return
        seconds = self._estimate_seconds()
        if seconds <= 0:
            self._estimate.setText("预估 —")
            return
        kind = self._export_kind()
        size = estimate_bytes(seconds, self._export_channels(), kind)
        prefix = "预估约 " if kind in ("flac", "mp3") else "预估 "
        self._estimate.setText(prefix + _format_size(size))

    def _on_path_edited(self) -> None:
        self._name_edited = True

    def _set_recording_button(self, recording: bool) -> None:
        self._record.setProperty("recording", recording)
        self._record.set_recording(recording)

    def _reset_take(self) -> None:
        self._take_ready = False
        self._save.setEnabled(False)
        self._discard.setEnabled(False)
        self._sync_edit_buttons()
        self._save_meta.setText("录音结束后可以改文件名和文件夹，再点保存。")
        self._edit_hint.setText("录音停止或打开文件后，可以播放、缩放，并移除选区。")
        self._refresh_estimate()

    def _delete_temp(self) -> None:
        path = self._recorder.path
        self._recorder.path = None
        if path is not None and path.is_file():
            try:
                path.unlink()
            except OSError:
                pass

    def _remember_directory(self, directory: Path) -> None:
        try:
            _SETTINGS.write_text(
                json.dumps({"save_dir": str(directory)}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass

    def _on_playhead_picked(self, ratio: float) -> None:
        editor = self._editor
        if editor is None or editor.frames <= 0:
            return
        self._seek_seconds(editor.frame_for_ratio(ratio) / editor.sample_rate)

    def _on_selection_changed(self, selection: object) -> None:
        self._sync_edit_buttons()
        editor = self._editor
        if editor is None or not isinstance(selection, tuple):
            if editor is not None and self._playhead_frame is None:
                self._edit_hint.setText("单击波形选择播放起点，拖动则框选要删除的片段。")
            return
        start, end = selection
        left = editor.frame_for_ratio(min(start, end))
        right = editor.frame_for_ratio(max(start, end))
        seconds = abs(right - left) / editor.sample_rate
        self._edit_hint.setText(
            f"选区 {_format_clock(left / editor.sample_rate)} – {_format_clock(right / editor.sample_rate)}"
            f"（{_format_clock(seconds)}）。点移除选区会删掉这段，后面的声音向前补位。"
        )

    def _toggle_playback(self) -> None:
        if self._playing:
            self._stop_playback()
            return
        editor = self._editor
        frame = 0 if self._playhead_frame is None or editor is None else self._playhead_frame
        if editor is not None and frame >= editor.frames - 1:
            frame = 0
        self._start_playback_at(frame)

    def _start_playback_at(self, frame: int) -> None:
        editor = self._editor
        if editor is None or editor.frames <= 0 or self._recorder.is_running:
            return
        self._release_sink()
        frame = min(max(0, int(frame)), editor.frames - 1)
        audio_format = QAudioFormat()
        audio_format.setSampleRate(editor.sample_rate)
        audio_format.setChannelCount(editor.channels)
        audio_format.setSampleFormat(QAudioFormat.SampleFormat.Float)
        device = QMediaDevices.defaultAudioOutput()
        if device.isNull():
            self._status.setText("没有可用的播放设备。")
            return
        self._play_int16 = not device.isFormatSupported(audio_format)
        if self._play_int16:
            audio_format.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        self._sink = QAudioSink(device, audio_format)
        self._sink.setVolume(self._volume.value() / 100)
        try:
            self._play_io = self._sink.start()
        except Exception as exc:
            self._sink = None
            self._status.setText(f"无法播放：{exc}")
            return
        if self._play_io is None:
            self._sink.stop()
            self._sink = None
            self._status.setText("无法打开播放设备。")
            return
        self._play_speed = float(self._speed.currentData() or 1.0)
        self._play_cursor = float(frame)
        self._play_origin_cursor = float(frame)
        self._segment_source_start = frame / editor.sample_rate
        self._hit_end = False
        self._play_tail = 0
        self._playing = True
        self._playhead_frame = frame
        self._play.set_playing(True)
        self._stage.set_playhead(self._segment_source_start, follow=False)
        self._play_timer.start()
        self._sync_edit_buttons()

    def _feed_playback(self) -> None:
        editor = self._editor
        sink = self._sink
        if editor is None or sink is None or self._play_io is None:
            self._stop_playback()
            return
        frame_bytes = editor.channels * (2 if self._play_int16 else 4)
        if frame_bytes <= 0:
            self._stop_playback()
            return
        if not self._hit_end:
            free_frames = sink.bytesFree() // frame_bytes
            count = min(free_frames, 4096)
            if count > 0:
                payload, finished = self._render_chunk(count)
                if payload:
                    self._play_io.write(payload)
                self._hit_end = finished
        position = self._heard_seconds()
        self._clock.setText(_format_clock(position))
        self._time_label.setText(f"{_format_clock(position)} / {_format_clock(editor.seconds)}")
        self._stage.set_playhead(position, follow=self._follow.isChecked())
        if self._hit_end:
            self._play_tail += 1
            heard = sink.processedUSecs() / 1_000_000
            written = max(0.0, (self._play_cursor - self._play_origin_cursor) / editor.sample_rate)
            output = written / self._play_speed if self._play_speed else written
            if heard + 0.08 >= output or self._play_tail > 40:
                self._stop_playback(finished=True)
        else:
            self._play_tail = 0

    def _render_chunk(self, count: int) -> tuple[bytes, bool]:
        editor = self._editor
        if editor is None or count <= 0:
            return b"", True
        speed = self._play_speed if self._play_speed > 0 else 1.0
        start, end = self._loop_span()
        looping = self._loop.isChecked()
        cursor = self._play_cursor
        if looping and (cursor < start or cursor >= end):
            cursor = float(start)
        if not looping and cursor >= end:
            return b"", True
        idx = cursor + np.arange(count, dtype=np.float64) * speed
        if looping:
            span = max(1, end - start)
            idx = start + np.mod(idx - start, span)
            advanced = cursor + count * speed
            new_cursor = start + (advanced - start) % span
            finished = False
        else:
            valid = idx < end
            if not np.any(valid):
                self._play_cursor = float(end)
                return b"", True
            idx = idx[valid]
            new_cursor = float(min(end, cursor + int(idx.size) * speed))
            finished = new_cursor >= end - 0.5
        i0 = np.clip(np.floor(idx).astype(np.int64), 0, editor.frames - 1)
        frac = (idx - i0).astype(np.float32)[:, None]
        i1 = np.clip(i0 + 1, 0, editor.frames - 1)
        mixed = editor.samples[i0] * (1.0 - frac) + editor.samples[i1] * frac
        self._play_cursor = float(new_cursor)
        if self._play_int16:
            payload = np.ascontiguousarray(np.clip(mixed, -1.0, 1.0) * 32767.0, dtype=np.int16).tobytes()
        else:
            payload = np.ascontiguousarray(mixed, dtype=np.float32).tobytes()
        return payload, finished

    def _loop_span(self) -> tuple[int, int]:
        editor = self._editor
        if editor is None or editor.frames <= 0:
            return 0, 1
        if self._loop.isChecked():
            bounds = self._stage.selection_bounds()
            if bounds is not None and editor.sample_rate > 0:
                start = int(round(min(bounds) * editor.sample_rate))
                end = int(round(max(bounds) * editor.sample_rate))
                start = max(0, min(start, editor.frames - 1))
                end = max(start + 1, min(editor.frames, end))
                return start, end
        return 0, editor.frames

    def _heard_seconds(self) -> float:
        editor = self._editor
        if editor is None:
            return 0.0
        if self._sink is None or editor.sample_rate <= 0:
            frame = 0 if self._playhead_frame is None else self._playhead_frame
            return frame / editor.sample_rate if editor.sample_rate else 0.0
        heard = self._sink.processedUSecs() / 1_000_000
        position = self._segment_source_start + heard * self._play_speed
        if self._loop.isChecked():
            start, end = self._loop_span()
            span = (end - start) / editor.sample_rate
            if span > 0:
                base = start / editor.sample_rate
                position = base + ((position - base) % span)
        return min(editor.seconds, max(0.0, position))

    def _release_sink(self) -> None:
        self._play_timer.stop()
        self._playing = False
        sink = self._sink
        self._sink = None
        self._play_io = None
        if sink is not None:
            sink.stop()

    def _stop_playback(self, finished: bool = False) -> None:
        heard = None
        if self._playing and self._sink is not None and self._editor is not None and not finished:
            heard = self._heard_seconds()
        self._release_sink()
        if hasattr(self, "_play"):
            self._play.set_playing(False)
        if hasattr(self, "_wave"):
            self._wave.set_playback(None)
        if heard is not None:
            self._place_playhead(heard)
        elif finished and self._editor is not None:
            self._place_playhead(self._editor.seconds)
        self._sync_edit_buttons()

    def _place_playhead(self, seconds: float) -> None:
        editor = self._editor
        if editor is None or editor.sample_rate <= 0:
            return
        frame = int(round(max(0.0, seconds) * editor.sample_rate))
        self._playhead_frame = min(editor.frames, max(0, frame))
        shown = self._playhead_frame / editor.sample_rate
        if hasattr(self, "_stage"):
            self._stage.set_playhead(shown, follow=False)
        self._clock.setText(_format_clock(shown))
        if hasattr(self, "_time_label"):
            self._time_label.setText(f"{_format_clock(shown)} / {_format_clock(editor.seconds)}")

    def _remove_selection(self) -> None:
        editor = self._editor
        bounds = self._stage.selection_bounds() if self._stack.currentIndex() == 1 else None
        if bounds is None and self._wave.selection is not None and editor is not None:
            left = editor.frame_for_ratio(min(self._wave.selection)) / editor.sample_rate
            right = editor.frame_for_ratio(max(self._wave.selection)) / editor.sample_rate
            bounds = (left, right)
        if editor is None or bounds is None or editor.sample_rate <= 0:
            return
        self._stop_playback()
        start = int(round(min(bounds) * editor.sample_rate))
        end = int(round(max(bounds) * editor.sample_rate))
        playhead = self._playhead_frame
        try:
            cut_at, removed = editor.remove(start, end)
        except EditError as exc:
            self._status.setText(str(exc))
            return
        start_sec = cut_at / editor.sample_rate
        removed_sec = removed / editor.sample_rate
        deleted = [
            Marker(item.name, item.time)
            for item in self._stage.doc.markers
            if start_sec <= item.time < start_sec + removed_sec
        ]
        self._marker_redo.clear()
        self._marker_undo.append((start_sec, removed_sec, deleted))
        self._stage.doc.markers = shift_markers(self._stage.doc.markers, start_sec, removed_sec)
        if playhead is not None:
            self._playhead_frame = map_frame_after_removal(playhead, cut_at, removed)
        self._stage.clear_selection()
        self._wave.clear_selection()
        self._show_editor(fit=False)
        self._status.setText(
            f"已移除 {removed_sec:.2f} 秒，后面的声音已向前补位。还可以撤销。"
        )

    def _undo_removal(self) -> None:
        editor = self._editor
        if editor is None or not editor.can_undo():
            return
        self._stop_playback()
        playhead = self._playhead_frame
        try:
            cut_at, restored = editor.undo()
        except EditError as exc:
            self._status.setText(str(exc))
            return
        start_sec = cut_at / editor.sample_rate if editor.sample_rate else 0.0
        restored_sec = restored / editor.sample_rate if editor.sample_rate else 0.0
        self._stage.doc.markers = unshift_markers(self._stage.doc.markers, start_sec, restored_sec)
        if self._marker_undo:
            record = self._marker_undo.pop()
            self._marker_redo.append(record)
            _start, _removed, deleted = record
            self._stage.doc.markers.extend(deleted)
            self._stage.doc.markers.sort(key=lambda item: item.time)
        if playhead is not None:
            self._playhead_frame = map_frame_after_restore(playhead, cut_at, restored)
        self._stage.clear_selection()
        self._wave.clear_selection()
        self._show_editor(fit=False)
        left = "还可以继续撤销。" if editor.can_undo() else "已经回到最初的录音。"
        self._status.setText(f"已撤销最近一次移除。{left}")

    def _redo_removal(self) -> None:
        editor = self._editor
        if editor is None or not editor.can_redo():
            return
        self._stop_playback()
        playhead = self._playhead_frame
        try:
            cut_at, removed = editor.redo()
        except EditError as exc:
            self._status.setText(str(exc))
            return
        if self._marker_redo:
            start_sec, removed_sec, _deleted = self._marker_redo.pop()
            self._marker_undo.append((start_sec, removed_sec, _deleted))
            self._stage.doc.markers = shift_markers(self._stage.doc.markers, start_sec, removed_sec)
        if playhead is not None:
            self._playhead_frame = map_frame_after_removal(playhead, cut_at, removed)
        self._stage.clear_selection()
        self._wave.clear_selection()
        self._show_editor(fit=False)
        left = "还可以继续反撤销。" if editor.can_redo() else "已经回到最近一次移除之后。"
        self._status.setText(f"已重新移除刚才撤销的片段。{left}")

    def _show_editor(self, *, fit: bool = False) -> None:
        editor = self._editor
        if editor is None:
            return
        self._stack.setCurrentIndex(1)
        if self._playhead_frame is None:
            self._playhead_frame = 0
        seconds = 0.0 if editor.sample_rate <= 0 else self._playhead_frame / editor.sample_rate
        self._stage.playhead = min(editor.seconds, max(0.0, seconds))
        self._stage.view.follow = self._follow.isChecked()
        self._stage.set_editor(editor, PeakPyramid([]), fit=fit)
        self._stage.set_playhead(self._stage.playhead, follow=False)
        self._rebuild_peaks()
        if not self._playing:
            self._clock.setText(_format_clock(seconds))
        self._save_meta.setText(
            f"当前 {_format_clock(editor.seconds)}。"
            "保存后才会写入所选位置，撤销记录也会清除。"
        )
        self._edit_hint.setText("单击定位播放，拖动框选。滚轮缩放，Shift+滚轮平移，空格播放或暂停。")
        self._refresh_estimate()
        self._sync_time_label()
        self._sync_edit_buttons()

    def _clear_editor(self) -> None:
        self._generation += 1
        self._editor = None
        self._playhead_frame = None
        self._marker_undo.clear()
        self._marker_redo.clear()
        if hasattr(self, "_stage"):
            self._stage.doc.selection = None
            self._stage.doc.markers.clear()
            self._stage.editor = None
            self._stage.playhead = 0.0
            self._stage.space_held = False
            self._stage.refresh()
        if hasattr(self, "_stack"):
            self._stack.setCurrentIndex(0)
        if hasattr(self, "_wave"):
            self._wave.set_interactive(False)
        if hasattr(self, "_hover"):
            self._hover.setText("")
        if hasattr(self, "_time_label"):
            self._time_label.setText("00:00:00.0 / 00:00:00.0")
        self._sync_edit_buttons()

    def _sync_edit_buttons(self) -> None:
        if not hasattr(self, "_play"):
            return
        editor = self._editor
        ready = editor is not None and editor.frames > 0 and not self._recorder.is_running
        self._play.setEnabled(ready)
        bounds = None
        if hasattr(self, "_stage") and self._stack.currentIndex() == 1:
            bounds = self._stage.selection_bounds()
        if bounds is None and self._wave.selection is not None:
            bounds = self._wave.selection
        self._remove.setEnabled(ready and bounds is not None)
        self._undo.setEnabled(ready and editor is not None and editor.can_undo())
        self._redo.setEnabled(ready and editor is not None and editor.can_redo())
        if hasattr(self, "_speed"):
            for widget in (self._speed, self._volume, self._follow, self._loop, self._view_mode):
                widget.setEnabled(ready)
            self._open.setEnabled(not self._recorder.is_running)

    def _sync_time_label(self) -> None:
        editor = self._editor
        if editor is None or not hasattr(self, "_time_label"):
            return
        current = 0.0 if self._playhead_frame is None or editor.sample_rate <= 0 else (
            self._playhead_frame / editor.sample_rate
        )
        self._time_label.setText(f"{_format_clock(current)} / {_format_clock(editor.seconds)}")

    def _rebuild_peaks(self) -> None:
        editor = self._editor
        if editor is None:
            return
        self._generation += 1
        thread = _PeakThread(editor.samples, self._generation)
        thread.ready.connect(self._on_peaks)
        self._peak_thread = thread
        self._start_job(thread)

    def _on_peaks(self, generation: int, peaks: object) -> None:
        if generation != self._generation or self._editor is None or not isinstance(peaks, PeakPyramid):
            return
        self._stage.set_peaks(peaks)

    def _on_seek(self, seconds: float) -> None:
        self._seek_seconds(seconds)

    def _on_stage_selection(self, selection: object) -> None:
        self._sync_edit_buttons()
        if not isinstance(selection, tuple):
            return
        start, end = float(selection[0]), float(selection[1])
        if end < start:
            start, end = end, start
        self._edit_hint.setText(
            f"选区 {_format_clock(start)} – {_format_clock(end)}（{_format_clock(end - start)}）。"
            "点移除选区会删掉这段，后面的声音向前补位。"
        )

    def _on_hover(self, text: str) -> None:
        self._hover.setText(text)

    def _seek_seconds(self, seconds: float) -> None:
        was_playing = self._playing
        self._place_playhead(seconds)
        if was_playing and self._playhead_frame is not None:
            self._start_playback_at(self._playhead_frame)

    def _nudge(self, delta: float) -> None:
        editor = self._editor
        if editor is None:
            return
        current = 0.0 if self._playhead_frame is None or editor.sample_rate <= 0 else (
            self._playhead_frame / editor.sample_rate
        )
        self._seek_seconds(min(editor.seconds, max(0.0, current + delta)))

    def _on_speed_changed(self) -> None:
        if not self._playing or self._editor is None:
            self._play_speed = float(self._speed.currentData() or 1.0)
            return
        heard = self._heard_seconds()
        frame = int(round(heard * self._editor.sample_rate))
        self._start_playback_at(frame)

    def _on_volume(self, value: int) -> None:
        if self._sink is not None:
            self._sink.setVolume(value / 100)

    def _on_follow(self, checked: bool) -> None:
        self._stage.view.follow = checked

    def _on_loop(self, _checked: bool) -> None:
        return

    def _on_view_mode(self) -> None:
        mode = self._view_mode.currentData()
        if isinstance(mode, str):
            self._stage.set_mode(mode)

    def _show_help(self) -> None:
        QMessageBox.information(
            self,
            "播放快捷键",
            "空格：播放或暂停。录音过程中空格仍是开始或停止录音。\n"
            "← →：移动 5 秒。按住 Shift 时移动 1 秒。\n"
            "滚轮：以指针下的时间为中心缩放。Shift + 滚轮：左右平移。\n"
            "中键或按住空格拖动：平移。\n"
            "+ -：缩放。0：整段适应窗口。\n"
            "Home / End：到开头或结尾。\n"
            "L：循环选区，没有选区时循环整段。\n"
            "M：在播放头添加标记。Esc：清除选区。\n"
            "Ctrl + Z：撤销上一次移除。Ctrl + Y：反撤销。",
        )

    def _open_audio(self) -> None:
        if self._recorder.is_running:
            return
        if not self._confirm_replace():
            return
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "打开音频",
            str(_saved_directory()),
            "音频 (*.wav *.flac *.mp3 *.m4a *.aac *.ogg *.opus *.wma);;所有文件 (*.*)",
        )
        if chosen:
            self._begin_load(Path(chosen))

    def _confirm_replace(self) -> bool:
        if not self._take_ready:
            return True
        answer = QMessageBox.question(
            self,
            "还有未保存的音频",
            "当前这段还没保存。继续会丢掉它。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _begin_load(self, path: Path) -> None:
        if self._recorder.is_running:
            return
        if not path.is_file():
            self._status.setText("找不到这个文件。")
            return
        self._stop_playback()
        self._load_generation += 1
        self._busy.setVisible(True)
        self._open.setEnabled(False)
        self._status.setText(f"正在打开 {path.name} …")
        thread = _LoadThread(path, self._load_generation)
        thread.loaded.connect(self._on_loaded)
        thread.failed.connect(self._on_load_failed)
        self._load_thread = thread
        self._start_job(thread)

    def _start_job(self, thread: QThread) -> None:
        self._jobs.append(thread)
        thread.finished.connect(lambda done=thread: self._jobs.remove(done) if done in self._jobs else None)
        thread.start()

    def _on_loaded(self, generation: int, samples: object, rate: int) -> None:
        self._busy.setVisible(False)
        self._open.setEnabled(not self._recorder.is_running)
        if generation != self._load_generation:
            return
        try:
            editor = TakeEditor(samples, int(rate))
        except EditError as exc:
            self._status.setText(str(exc))
            return
        self._delete_temp()
        self._editor = editor
        self._take_ready = True
        self._save.setEnabled(True)
        self._discard.setEnabled(True)
        self._playhead_frame = 0
        self._marker_undo.clear()
        self._marker_redo.clear()
        self._stage.doc.markers.clear()
        self._stage.doc.selection = None
        self._stage.playhead = 0.0
        self._show_editor(fit=True)
        self._stage.setFocus()
        self._status.setText("已打开音频。空格播放或暂停，滚轮缩放，拖动可以框选并移除。")

    def _on_load_failed(self, generation: int, message: str) -> None:
        self._busy.setVisible(False)
        self._open.setEnabled(not self._recorder.is_running)
        if generation != self._load_generation:
            return
        self._status.setText(message)

    def _add_marker(self) -> None:
        editor = self._editor
        if editor is None or editor.sample_rate <= 0 or self._stack.currentIndex() != 1:
            return
        seconds = 0.0 if self._playhead_frame is None else self._playhead_frame / editor.sample_rate
        name, ok = QInputDialog.getText(
            self,
            "标记",
            "名称",
            text=f"标记 {len(self._stage.doc.markers) + 1}",
        )
        if not ok or not str(name).strip():
            return
        self._stage.doc.markers.append(Marker(str(name).strip(), seconds))
        self._stage.refresh()

    def _shortcut_blocked(self) -> bool:
        return isinstance(self.focusWidget(), (QLineEdit, QComboBox, QSlider))

    def _audio_from_drop(self, event) -> Path | None:
        mime = event.mimeData()
        if mime is None or not mime.hasUrls():
            return None
        for url in mime.urls():
            path = Path(url.toLocalFile())
            if is_audio_file(path):
                return path
        return None

    def dragEnterEvent(self, event) -> None:
        if self._recorder.is_running or self._audio_from_drop(event) is None:
            event.ignore()
            return
        event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        path = self._audio_from_drop(event)
        if path is None or self._recorder.is_running:
            event.ignore()
            return
        if not self._confirm_replace():
            event.ignore()
            return
        self._begin_load(path)
        event.acceptProposedAction()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self._shortcut_blocked():
            super().keyPressEvent(event)
            return
        key = event.key()
        modifiers = event.modifiers()
        if key == Qt.Key.Key_Z and modifiers & Qt.KeyboardModifier.ControlModifier:
            if modifiers & Qt.KeyboardModifier.ShiftModifier:
                self._redo_removal()
            else:
                self._undo_removal()
            return
        if key == Qt.Key.Key_Y and modifiers & Qt.KeyboardModifier.ControlModifier:
            self._redo_removal()
            return
        playback = (
            self._take_ready
            and self._editor is not None
            and not self._recorder.is_running
            and self._stack.currentIndex() == 1
        )
        if key == Qt.Key.Key_Space:
            if event.isAutoRepeat():
                return
            if not playback:
                self._toggle_record()
                return
            self._stage.space_held = True
            self._stage.space_dragged = False
            return
        if not playback:
            super().keyPressEvent(event)
            return
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        if key == Qt.Key.Key_Left:
            self._nudge(-1.0 if shift else -5.0)
        elif key == Qt.Key.Key_Right:
            self._nudge(1.0 if shift else 5.0)
        elif key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self._stage.zoom_by(self._stage._plot_width() / 2, 1.25)
        elif key == Qt.Key.Key_Minus:
            self._stage.zoom_by(self._stage._plot_width() / 2, 0.8)
        elif key == Qt.Key.Key_0:
            self._stage.fit()
        elif key == Qt.Key.Key_Home:
            self._seek_seconds(0.0)
        elif key == Qt.Key.Key_End and self._editor is not None:
            self._seek_seconds(self._editor.seconds)
        elif key == Qt.Key.Key_L:
            self._loop.setChecked(not self._loop.isChecked())
        elif key == Qt.Key.Key_M:
            self._add_marker()
        elif key == Qt.Key.Key_Escape:
            self._stage.clear_selection()
        elif key in (Qt.Key.Key_Question, Qt.Key.Key_Slash):
            self._show_help()
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Space and self._stage.space_held and not event.isAutoRepeat():
            dragged = self._stage.space_dragged
            self._stage.space_held = False
            if not dragged and not self._shortcut_blocked():
                self._toggle_playback()
            return
        super().keyReleaseEvent(event)

    def closeEvent(self, event) -> None:
        self._load_generation += 1
        self._generation += 1
        self._stop_playback()
        for thread in list(self._jobs):
            if thread.isRunning():
                thread.wait(1500)
        if self._recorder.is_running:
            self._recorder.stop()
        if self._take_ready:
            answer = QMessageBox.question(
                self,
                "录音还没保存",
                "这段内录还在临时文件里。要保存吗？",
                QMessageBox.StandardButton.Save
                | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Save,
            )
            if answer == QMessageBox.StandardButton.Cancel:
                event.ignore()
                return
            if answer == QMessageBox.StandardButton.Save:
                self._save_take()
                if self._take_ready:
                    event.ignore()
                    return
            else:
                self._delete_temp()
        else:
            self._delete_temp()
        event.accept()


def _confirm_discard(parent) -> bool:
    dialog = QDialog(parent)
    dialog.setObjectName("captureDiscardDialog")
    dialog.setWindowTitle("放弃录音")
    dialog.setModal(True)
    dialog.setMinimumWidth(380)
    dialog.setStyleSheet(
        DARK_STYLE
        + """
QDialog#captureDiscardDialog { background-color: #1c2128; }
QLabel#captureDiscardBody {
    color: #f4f6f8;
    font-size: 14px;
    background: transparent;
}
QPushButton#captureDanger {
    color: #ffffff;
    background-color: #e11d48;
    border: none;
    border-radius: 8px;
    padding: 8px 18px;
    min-width: 88px;
    font-weight: 700;
}
QPushButton#captureDanger:hover { background-color: #fb7185; }
QPushButton#captureDanger:pressed { background-color: #be123c; }
QPushButton#captureDiscardCancel {
    color: #f4f6f8;
    background-color: #2a313a;
    border: 1px solid rgba(255, 255, 255, 0.18);
    border-radius: 8px;
    padding: 8px 18px;
    min-width: 88px;
}
QPushButton#captureDiscardCancel:hover { border-color: rgba(255, 255, 255, 0.4); }
QPushButton#captureDiscardCancel:focus { border: 1px solid #5eead4; }
"""
    )
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(22, 20, 22, 18)
    layout.setSpacing(18)
    body = QLabel("这段录音还没保存。放弃后无法恢复，确定要放弃吗？")
    body.setObjectName("captureDiscardBody")
    body.setWordWrap(True)
    layout.addWidget(body)
    buttons = QHBoxLayout()
    buttons.addStretch()
    cancel = QPushButton("取消")
    cancel.setObjectName("captureDiscardCancel")
    cancel.setDefault(True)
    cancel.setAutoDefault(True)
    cancel.clicked.connect(dialog.reject)
    confirm = QPushButton("确定")
    confirm.setObjectName("captureDanger")
    confirm.setDefault(False)
    confirm.setAutoDefault(False)
    confirm.clicked.connect(dialog.accept)
    buttons.addWidget(cancel)
    buttons.addWidget(confirm)
    layout.addLayout(buttons)
    cancel.setFocus()
    return dialog.exec() == QDialog.DialogCode.Accepted


def _suggested_name() -> str:
    return datetime.now().strftime("内录-%Y%m%d-%H%M%S.wav")


def _default_directory() -> Path:
    music = Path.home() / "Music"
    base = music if music.is_dir() else Path.home()
    return base / "音频抓取"


def _saved_directory() -> Path:
    try:
        payload = json.loads(_SETTINGS.read_text(encoding="utf-8"))
        raw = str(payload.get("save_dir") or "").strip()
    except (OSError, json.JSONDecodeError):
        raw = ""
    if raw:
        return Path(raw)
    return _default_directory()


def _format_clock(seconds: float) -> str:
    total_tenths = max(0, int(seconds * 10 + 0.5))
    tenths = total_tenths % 10
    total = total_tenths // 10
    minutes, secs = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{tenths}"


def _format_size(size: int) -> str:
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def _sweep_temp_files() -> None:
    if not _TEMP_DIR.is_dir():
        return
    for path in _TEMP_DIR.glob(".capture-*.wav"):
        try:
            path.unlink()
        except OSError:
            pass
