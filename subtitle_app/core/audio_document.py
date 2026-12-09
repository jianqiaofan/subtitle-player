"""波形视图的纯计算：缩放锚点、视口范围、时间刻度。与绘制无关。"""

from __future__ import annotations

from dataclasses import dataclass, field


_TICKS = (
    0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5,
    1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1200,
)


@dataclass
class Marker:
    name: str
    time: float


@dataclass
class ViewState:
    """当前看见的时间范围。start 是左边缘的秒数，px_per_sec 是水平缩放。"""

    start: float = 0.0
    px_per_sec: float = 100.0
    follow: bool = True

    def visible(self, width: float) -> float:
        if self.px_per_sec <= 0 or width <= 0:
            return 0.0
        return width / self.px_per_sec

    def time_at(self, x: float) -> float:
        return self.start + x / self.px_per_sec

    def x_at(self, time: float) -> float:
        return (time - self.start) * self.px_per_sec

    def zoom(
        self,
        anchor_x: float,
        factor: float,
        width: float,
        duration: float,
        min_pps: float,
        max_pps: float,
    ) -> None:
        """以 anchor_x 下的时间为锚点缩放，缩放后该时间仍落在同一个像素上。"""
        anchor_time = self.time_at(anchor_x)
        new_pps = min(max_pps, max(min_pps, self.px_per_sec * factor))
        self.px_per_sec = new_pps
        self.start = anchor_time - anchor_x / new_pps
        self.clamp(width, duration)

    def pan_pixels(self, dx: float, width: float, duration: float) -> None:
        self.start -= dx / self.px_per_sec
        self.clamp(width, duration)

    def fit(self, width: float, duration: float) -> None:
        self.start = 0.0
        if duration > 0 and width > 0:
            self.px_per_sec = width / duration
        self.clamp(width, duration)

    def clamp(self, width: float, duration: float) -> None:
        visible = self.visible(width)
        if duration <= 0:
            self.start = 0.0
            return
        if visible >= duration - 1e-9:
            self.start = 0.0
            if width > 0:
                self.px_per_sec = width / duration
            return
        self.start = min(max(0.0, self.start), duration - visible)

    def ensure_playhead_visible(self, time: float, width: float, duration: float) -> bool:
        """播放头离开视口时把它拉回到左侧约 15% 处。返回是否移动了视口。"""
        if not self.follow or width <= 0:
            return False
        end = self.start + self.visible(width)
        if self.start <= time <= end:
            return False
        self.start = time - self.visible(width) * 0.15
        self.clamp(width, duration)
        return True


def choose_tick(px_per_sec: float, target_px: float = 90.0) -> float:
    if px_per_sec <= 0:
        return 1.0
    raw = target_px / px_per_sec
    for step in _TICKS:
        if step >= raw:
            return step
    return _TICKS[-1]


def format_tick(time: float, step: float) -> str:
    if step < 1:
        sign = "-" if time < 0 else ""
        whole = int(abs(time))
        millis = int(round((abs(time) - whole) * 1000))
        if millis == 1000:
            whole += 1
            millis = 0
        return f"{sign}{whole}.{millis:03d}"
    total = int(round(max(0.0, time)))
    minutes, seconds = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"


def viewport_pixels(start: float, view: float, duration: float, width: float) -> tuple[float, float]:
    if duration <= 0 or width <= 0:
        return 0.0, width
    x0 = start / duration * width
    x1 = (start + view) / duration * width
    return x0, max(x0 + 2, x1)


def shift_markers(markers: list[Marker], start: float, removed: float) -> list[Marker]:
    """删掉一段之后，落在洞里的标记去掉，后面的标记前移。"""
    kept: list[Marker] = []
    for marker in markers:
        if start <= marker.time < start + removed:
            continue
        time = marker.time - removed if marker.time >= start + removed else marker.time
        kept.append(Marker(marker.name, max(0.0, time)))
    return kept


def unshift_markers(markers: list[Marker], start: float, restored: float) -> list[Marker]:
    """把移除之后的标记移回补上的空隙后面。"""
    moved: list[Marker] = []
    for marker in markers:
        time = marker.time + restored if marker.time >= start else marker.time
        moved.append(Marker(marker.name, time))
    return moved


@dataclass
class DocumentView:
    """选区和标记。不保存像素，方便和绘制分开测。"""

    selection: tuple[float, float] | None = None
    markers: list[Marker] = field(default_factory=list)

    def normalized_selection(self) -> tuple[float, float] | None:
        if self.selection is None:
            return None
        left, right = self.selection
        if right < left:
            left, right = right, left
        if right - left <= 1e-4:
            return None
        return left, right
