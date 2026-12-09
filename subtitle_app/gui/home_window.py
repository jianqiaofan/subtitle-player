"""功能主页：左侧切换模块，右侧打开当前工具。"""

from __future__ import annotations

import math
from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QFontInfo,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core.app_version import VERSION_NAME
from core.console_window import (
    add_console_visibility_listener,
    console_button_label,
    toggle_console,
)
from gui.app_update_ui import run_update_check
from gui.styles import DARK_STYLE, HOME_STYLE
from modules import REGISTRY, launch_context
from modules.base import ModuleInfo

WINDOW_TITLE = "字幕播放器"
_TEAL = QColor("#2dd4bf")
_ICON_KIND = {
    "player": "play",
    "listening": "listen",
    "download": "download",
    "transcribe": "waveform",
    "capture": "capture",
}


def _icon(kind: str, px: int, variant: str) -> QPixmap:
    """variant: nav 只有符号；mini 线框方块；feature 实心方块。"""
    if kind in ("gear", "refresh"):
        glyph = "\uE713" if kind == "gear" else "\uE72C"
        drawn = _mdl2_icon(glyph, px)
        if drawn is not None:
            return drawn
    scale = 2
    pixmap = QPixmap(px * scale, px * scale)
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    side = float(px)
    box = QRectF(1.0, 1.0, side - 2.0, side - 2.0)
    radius = side * 0.22
    if variant == "feature":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_TEAL)
        painter.drawRoundedRect(box, radius, radius)
        glyph = QColor("#f7fffd")
        inset = side * 0.24
    elif variant == "mini":
        pen = QPen(_TEAL, max(1.4, side / 18))
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(box.adjusted(1, 1, -1, -1), radius, radius)
        glyph = _TEAL
        inset = side * 0.28
    else:
        glyph = _TEAL
        inset = side * 0.12
    _draw_glyph(painter, kind, QRectF(inset, inset, side - inset * 2, side - inset * 2), glyph)
    if variant == "feature" and kind == "play":
        _draw_caption_badge(painter, side)
    painter.end()
    return pixmap


def _mdl2_icon(glyph: str, px: int) -> QPixmap | None:
    font = QFont("Segoe MDL2 Assets")
    if QFontInfo(font).family() != "Segoe MDL2 Assets":
        return None
    scale = 2
    pixmap = QPixmap(px * scale, px * scale)
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    painter.setPen(_TEAL)
    font.setPixelSize(max(10, int(px * 0.92)))
    painter.setFont(font)
    painter.drawText(QRectF(0, 0, px, px), Qt.AlignmentFlag.AlignCenter, glyph)
    painter.end()
    return pixmap


def _draw_glyph(painter: QPainter, kind: str, rect: QRectF, color: QColor) -> None:
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if kind == "play":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        path = QPainterPath()
        path.moveTo(rect.left() + rect.width() * 0.28, rect.top() + rect.height() * 0.18)
        path.lineTo(rect.left() + rect.width() * 0.82, rect.center().y())
        path.lineTo(rect.left() + rect.width() * 0.28, rect.bottom() - rect.height() * 0.18)
        path.closeSubpath()
        painter.drawPath(path)
        return
    pen = QPen(color, max(1.5, rect.width() * 0.09))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    if kind == "download":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        shaft = QRectF(
            rect.center().x() - rect.width() * 0.08,
            rect.top(),
            rect.width() * 0.16,
            rect.height() * 0.46,
        )
        painter.drawRect(shaft)
        head = QPainterPath()
        neck = rect.top() + rect.height() * 0.38
        head.moveTo(rect.center().x() - rect.width() * 0.28, neck)
        head.lineTo(rect.center().x() + rect.width() * 0.28, neck)
        head.lineTo(rect.center().x(), rect.top() + rect.height() * 0.72)
        head.closeSubpath()
        painter.drawPath(head)
        tray = QPen(color, max(1.6, rect.width() * 0.1))
        tray.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(tray)
        tray_y = rect.bottom() - rect.height() * 0.06
        painter.drawLine(QPointF(rect.left(), tray_y), QPointF(rect.right(), tray_y))
        return
    if kind == "waveform":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        heights = (0.38, 0.72, 1.0, 0.5, 0.82)
        gap = rect.width() * 0.1
        bar_w = (rect.width() - gap * (len(heights) - 1)) / len(heights)
        for index, ratio in enumerate(heights):
            bar_h = rect.height() * ratio
            x = rect.left() + index * (bar_w + gap)
            y = rect.center().y() - bar_h / 2
            painter.drawRoundedRect(QRectF(x, y, bar_w, bar_h), bar_w / 2, bar_w / 2)
        return
    if kind == "listen":
        cup_w = rect.width() * 0.22
        cup_h = rect.height() * 0.34
        top = rect.center().y() - cup_h * 0.15
        painter.drawArc(
            QRectF(rect.left() + cup_w * 0.7, rect.top() + rect.height() * 0.08, rect.width() - cup_w * 1.4, rect.height() * 0.62),
            20 * 16,
            140 * 16,
        )
        painter.setBrush(color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(QRectF(rect.left(), top, cup_w, cup_h), cup_w * 0.35, cup_w * 0.35)
        painter.drawRoundedRect(QRectF(rect.right() - cup_w, top, cup_w, cup_h), cup_w * 0.35, cup_w * 0.35)
        return
    if kind == "capture":
        stroke = max(1.6, rect.width() * 0.08)
        ring = QPen(color, stroke)
        ring.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(ring)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        margin = rect.width() * 0.06
        painter.drawEllipse(rect.adjusted(margin, margin, -margin, -margin))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        dot = rect.width() * 0.16
        center = rect.center()
        painter.drawEllipse(QRectF(center.x() - dot, center.y() - dot, dot * 2, dot * 2))
        return
    if kind == "sparkle":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        _draw_spark(painter, rect.center().x() - rect.width() * 0.06, rect.center().y(), rect.width() * 0.42)
        _draw_spark(painter, rect.right() - rect.width() * 0.22, rect.top() + rect.height() * 0.28, rect.width() * 0.2)
        return
    if kind == "gear":
        _draw_gear(painter, rect, color)
        return
    if kind == "refresh":
        arc = rect.adjusted(rect.width() * 0.08, rect.height() * 0.08, -rect.width() * 0.08, -rect.height() * 0.08)
        painter.drawArc(arc, 35 * 16, 290 * 16)
        angle = math.radians(35)
        tip = QPointF(
            arc.center().x() + arc.width() / 2 * math.cos(angle),
            arc.center().y() - arc.height() / 2 * math.sin(angle),
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        head = QPainterPath()
        head.moveTo(tip + QPointF(rect.width() * 0.02, -rect.height() * 0.02))
        head.lineTo(tip + QPointF(-rect.width() * 0.28, -rect.height() * 0.02))
        head.lineTo(tip + QPointF(-rect.width() * 0.02, rect.height() * 0.26))
        head.closeSubpath()
        painter.drawPath(head)


def _draw_spark(painter: QPainter, cx: float, cy: float, radius: float) -> None:
    path = QPainterPath()
    path.moveTo(cx, cy - radius)
    path.quadTo(cx, cy, cx + radius, cy)
    path.quadTo(cx, cy, cx, cy + radius)
    path.quadTo(cx, cy, cx - radius, cy)
    path.quadTo(cx, cy, cx, cy - radius)
    painter.drawPath(path)


def _draw_gear(painter: QPainter, rect: QRectF, color: QColor) -> None:
    center = rect.center()
    outer = min(rect.width(), rect.height()) / 2
    tooth_base = outer * 0.72
    hole = outer * 0.34
    path = QPainterPath()
    teeth = 8
    for index in range(teeth):
        base = (index / teeth) * math.tau - math.pi / 2
        sweep = math.tau / teeth
        for offset, radius in (
            (0.08, outer),
            (0.42, outer),
            (0.50, tooth_base),
            (0.92, tooth_base),
        ):
            angle = base + sweep * offset
            point = QPointF(center.x() + radius * math.cos(angle), center.y() + radius * math.sin(angle))
            if index == 0 and offset == 0.08:
                path.moveTo(point)
            else:
                path.lineTo(point)
    path.closeSubpath()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawPath(path)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
    painter.drawEllipse(QRectF(center.x() - hole, center.y() - hole, hole * 2, hole * 2))
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)


def _draw_caption_badge(painter: QPainter, side: float) -> None:
    badge = QRectF(side * 0.56, side * 0.56, side * 0.36, side * 0.36)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#083c38"))
    painter.drawRoundedRect(badge, side * 0.08, side * 0.08)
    font = QFont("Microsoft YaHei", max(6, int(side * 0.16)))
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QColor("#f7fffd"))
    painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, "T")


def _icon_label(kind: str, px: int, variant: str) -> QLabel:
    label = QLabel()
    label.setPixmap(_icon(kind, px, variant))
    label.setFixedSize(px, px)
    label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    return label


class NavRow(QFrame):
    clicked = pyqtSignal(str)

    def __init__(self, info: ModuleInfo, parent=None) -> None:
        super().__init__(parent)
        self._key = info.key
        self._selected = False
        self.setObjectName("homeNav")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(44)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 12, 0)
        layout.setSpacing(10)
        self._accent = QFrame()
        self._accent.setFixedWidth(3)
        layout.addWidget(self._accent)
        layout.addWidget(_icon_label(_ICON_KIND.get(info.key, "play"), 18, "nav"))
        self._label = QLabel(info.title)
        self._label.setObjectName("homeNavLabel")
        layout.addWidget(self._label, 1)
        self._apply()

    @property
    def key(self) -> str:
        return self._key

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        self._apply()

    def _apply(self) -> None:
        background = "#262c33" if self._selected else "transparent"
        radius = "0" if self._selected else "8"
        accent = "#2dd4bf" if self._selected else "transparent"
        text = "#ffffff" if self._selected else "#c5ccd4"
        self.setStyleSheet(
            f"QFrame#homeNav {{ background: {background}; border: none; border-radius: {radius}px; }}"
        )
        self._accent.setStyleSheet(f"background: {accent}; border: none;")
        self._label.setStyleSheet(
            f"color: {text}; background: transparent; font-size: 13px;"
        )

    def enterEvent(self, event) -> None:
        if not self._selected:
            self.setStyleSheet(
                "QFrame#homeNav { background: rgba(255,255,255,0.05); border: none; border-radius: 8px; }"
            )
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._apply()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(self._key)
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit(self._key)
            return
        super().keyPressEvent(event)


class MiniCard(QFrame):
    clicked = pyqtSignal(str)

    def __init__(self, info: ModuleInfo, parent=None) -> None:
        super().__init__(parent)
        self._key = info.key
        self.setObjectName("homeMiniCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.setMinimumHeight(132)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        layout.addWidget(
            _icon_label(_ICON_KIND.get(info.key, "play"), 42, "mini"),
            alignment=Qt.AlignmentFlag.AlignTop,
        )

        body = QVBoxLayout()
        body.setSpacing(6)
        title = QLabel(info.title)
        title.setObjectName("homeMiniTitle")
        body.addWidget(title)
        summary = QLabel(info.summary)
        summary.setObjectName("homeMiniSummary")
        summary.setWordWrap(True)
        body.addWidget(summary)
        link = QLabel("打开  >")
        link.setObjectName("homeOpenLink")
        body.addWidget(link)
        body.addStretch()
        layout.addLayout(body, 1)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(self._key)
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit(self._key)
            return
        super().keyPressEvent(event)


class HomeWindow(QMainWindow):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("homeWindow")
        self.setWindowTitle(WINDOW_TITLE)
        self.setMinimumSize(980, 600)
        self.resize(1120, 700)
        self.setAcceptDrops(True)
        self.setStyleSheet(DARK_STYLE + HOME_STYLE)
        self._selected_key = REGISTRY.all()[0].info.key
        self._nav_rows: list[NavRow] = []

        central = QWidget()
        central.setObjectName("homeRoot")
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_sidebar())
        root.addWidget(self._build_stage(), 1)
        self._select(self._selected_key)

    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("homeSidebar")
        sidebar.setFixedWidth(228)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        brand_wrap = QWidget()
        brand_layout = QHBoxLayout(brand_wrap)
        brand_layout.setContentsMargins(18, 22, 16, 8)
        brand_layout.setSpacing(10)
        brand_layout.addWidget(_icon_label("sparkle", 22, "nav"), alignment=Qt.AlignmentFlag.AlignTop)
        names = QVBoxLayout()
        names.setSpacing(2)
        brand = QLabel(WINDOW_TITLE)
        brand.setObjectName("homeBrand")
        names.addWidget(brand)
        version = QLabel(f"v{VERSION_NAME}")
        version.setObjectName("homeVersion")
        names.addWidget(version)
        brand_layout.addLayout(names)
        layout.addWidget(brand_wrap)

        nav = QVBoxLayout()
        nav.setContentsMargins(0, 12, 0, 8)
        nav.setSpacing(2)
        for module in REGISTRY.all():
            row = NavRow(module.info)
            row.clicked.connect(self._select)
            self._nav_rows.append(row)
            nav.addWidget(row)
        layout.addLayout(nav)
        layout.addStretch()

        console_wrap = QWidget()
        console_layout = QVBoxLayout(console_wrap)
        console_layout.setContentsMargins(16, 8, 16, 18)
        self._console_btn = QPushButton(console_button_label())
        self._console_btn.setObjectName("homeConsoleButton")
        self._console_btn.setIcon(QIcon(_icon("gear", 16, "nav")))
        self._console_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._console_btn.setToolTip("显示或隐藏后台命令窗口")
        self._console_btn.clicked.connect(toggle_console)
        add_console_visibility_listener(self._on_console_visibility_changed)
        console_layout.addWidget(self._console_btn)
        layout.addWidget(console_wrap)
        return sidebar

    def _build_stage(self) -> QWidget:
        stage = QWidget()
        stage.setObjectName("homeStage")
        layout = QVBoxLayout(stage)
        layout.setContentsMargins(22, 18, 22, 16)
        layout.setSpacing(14)

        header = QHBoxLayout()
        header.addStretch()
        self._update_btn = QPushButton("检查更新")
        self._update_btn.setObjectName("homeUpdateButton")
        self._update_btn.setIcon(QIcon(_icon("refresh", 15, "nav")))
        self._update_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._update_btn.clicked.connect(
            lambda: run_update_check(self, self._update_btn, automatic=False)
        )
        header.addWidget(self._update_btn)
        layout.addLayout(header)

        self._featured_host = QVBoxLayout()
        self._featured_host.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(self._featured_host)

        self._mini_row = QGridLayout()
        self._mini_row.setSpacing(14)
        self._mini_row.setColumnStretch(0, 1)
        self._mini_row.setColumnStretch(1, 1)
        layout.addLayout(self._mini_row)
        layout.addStretch()

        hint = QLabel("也可以把音视频文件拖到窗口里，会自动匹配可处理的模块。")
        hint.setObjectName("homeHint")
        hint.setWordWrap(True)
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(hint)
        return stage

    def _select(self, key: str) -> None:
        if key not in REGISTRY.keys():
            return
        self._selected_key = key
        for row in self._nav_rows:
            row.set_selected(row.key == key)
        self._show_featured(key)
        self._show_minis(key)

    def _show_featured(self, key: str) -> None:
        self._clear_layout(self._featured_host)
        info = REGISTRY.get(key).info
        card = QFrame()
        card.setObjectName("homeFeatured")
        card.setMinimumHeight(188)
        outer = QHBoxLayout(card)
        outer.setContentsMargins(22, 22, 22, 22)
        outer.setSpacing(18)

        left = QVBoxLayout()
        left.setSpacing(16)
        left.addWidget(_icon_label(_ICON_KIND.get(info.key, "play"), 64, "feature"))
        open_btn = QPushButton("打开")
        open_btn.setObjectName("homeOpenButton")
        open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_btn.setFixedSize(88, 36)
        open_btn.clicked.connect(lambda: self._open_module(info.key))
        left.addWidget(open_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        left.addStretch()
        outer.addLayout(left)

        right = QVBoxLayout()
        right.setSpacing(8)
        title = QLabel(info.title)
        title.setObjectName("homeFeatureTitle")
        right.addWidget(title)
        summary = QLabel(info.summary)
        summary.setObjectName("homeSummary")
        summary.setWordWrap(True)
        right.addWidget(summary)
        right.addStretch()
        outer.addLayout(right, 1)
        self._featured_host.addWidget(card)

    def _show_minis(self, key: str) -> None:
        self._clear_layout(self._mini_row)
        others = [module for module in REGISTRY.all() if module.info.key != key]
        if not others:
            return
        columns = 2 if len(others) > 2 else len(others)
        for index, module in enumerate(others):
            card = MiniCard(module.info)
            card.clicked.connect(self._open_module)
            row = index // columns
            column = index % columns
            span = columns if column == 0 and index == len(others) - 1 and columns > 1 else 1
            self._mini_row.addWidget(card, row, column, 1, span)

    @staticmethod
    def _clear_layout(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _on_console_visibility_changed(self, visible: bool) -> None:
        if hasattr(self, "_console_btn"):
            self._console_btn.setText("隐藏后台" if visible else "查看后台")

    def _open_module(self, key: str) -> None:
        module = REGISTRY.get(key)
        try:
            result = REGISTRY.launch(key, launch_context())
        except OSError as exc:
            QMessageBox.warning(self, "无法启动", f"启动 {module.info.title} 失败：\n{exc}")
            return
        if result.already_running:
            QMessageBox.information(self, "提示", f"{module.info.title} 已在运行。")

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = [
            Path(url.toLocalFile())
            for url in event.mimeData().urls()
            if url.isLocalFile()
        ]
        matches = [m for m in REGISTRY.all() if m.accepts_files(paths)]
        if not matches:
            QMessageBox.information(self, "提示", "没有可处理这些文件的模块。")
            event.acceptProposedAction()
            return
        chosen = matches[0] if len(matches) == 1 else self._choose_module(matches)
        if chosen is None:
            event.acceptProposedAction()
            return
        try:
            REGISTRY.launch(chosen.info.key, launch_context(paths))
        except OSError as exc:
            QMessageBox.warning(self, "无法启动", f"启动 {chosen.info.title} 失败：\n{exc}")
        event.acceptProposedAction()

    def _choose_module(self, matches):
        box = QMessageBox(self)
        box.setWindowTitle("选择模块")
        box.setText("这些文件可以被多个模块处理，请选择：")
        buttons = {
            box.addButton(module.info.title, QMessageBox.ButtonRole.AcceptRole): module
            for module in matches
        }
        box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return buttons.get(box.clickedButton())
