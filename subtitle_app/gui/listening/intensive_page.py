"""逐句精听标签页。

一次只显示一句：上面是句子导航和波形进度，中间是原文，下面可以跟读和回放。
"""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
from PyQt6.QtCore import Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.audio_decode import load_audio
from core.cloud_api import CloudError
from core.listening import sentence_edit_window
from core.listening_cloud import cached_remote_id, sync_listening_script
from core.listening_timestamps import (
    has_unsynced_overrides,
    mark_overrides_synced,
    password_allows_online_save,
    write_transcript_times,
)
from core.subtitle import format_timestamp
from gui.listening.materials_page import listening_client
from gui.listening.page import ListeningPage
from gui.listening.recorder import MicRecorder
from gui.listening.waveform import WaveformBar
from gui.listening.widgets import CircleActionButton, SentenceView, TransportButton

_VOICE_PEAK = 0.06
_REPEAT_CHOICES = (("播放1次", 1), ("播放3次", 3), ("连续播放", 0))


class _DecodeThread(QThread):
    """后台把整段音频读成样本，避免打开练习稿时卡住界面。"""

    finished_ok = pyqtSignal(object, int, str)
    failed = pyqtSignal(str)

    def __init__(self, path: Path, parent=None) -> None:
        super().__init__(parent)
        self._path = path

    def run(self) -> None:
        try:
            samples, rate = load_audio(self._path)
        except Exception as exc:
            self.failed.emit(str(exc).strip() or "波形加载失败")
            return
        self.finished_ok.emit(samples, rate, str(self._path))


class IntensivePage(ListeningPage):
    """逐句精听：单句展示、波形定位、跟读录音、录音回放。"""

    def build(self) -> None:
        self._recordings: dict[int, Path] = {}
        self._record_player = QMediaPlayer(self)
        self._record_audio = QAudioOutput(self)
        self._record_player.setAudioOutput(self._record_audio)
        self._recorder = MicRecorder(self)
        self._recorder.failed.connect(self._on_record_failed)
        self._recorder.finished.connect(self._on_recorded)
        self._samples: np.ndarray | None = None
        self._sample_rate = 0
        self._decoded_path = ""
        self._decoder: _DecodeThread | None = None
        self._show_zh = True
        self._editing_times = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        host = QWidget()
        host_row = QHBoxLayout(host)
        host_row.setContentsMargins(24, 12, 24, 24)
        host_row.addStretch()
        card = QFrame()
        card.setObjectName("shadowCard")
        card.setMaximumWidth(820)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(28, 20, 28, 22)
        layout.setSpacing(12)

        layout.addLayout(self._build_nav())
        layout.addWidget(self._build_wave_panel())

        self._time_btn = QPushButton("")
        self._time_btn.setObjectName("timeStampButton")
        self._time_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._time_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._time_btn.setToolTip("修改这句的起止时间")
        self._time_btn.clicked.connect(self._begin_time_edit)
        layout.addWidget(self._time_btn, 0, Qt.AlignmentFlag.AlignLeft)

        self._view_host = QVBoxLayout()
        layout.addLayout(self._view_host)
        self._view: SentenceView | None = None

        actions = QHBoxLayout()
        actions.setSpacing(28)
        actions.addStretch()
        self._mic_btn, self._mic_caption = self._action("mic", "开始跟读", big=True)
        self._mine_btn, self._mine_caption = self._action("wave", "我的录音", big=False)
        self._mic_btn.clicked.connect(self._toggle_record)
        self._mine_btn.clicked.connect(self._play_mine)
        actions.addLayout(self._stack_action(self._mic_btn, self._mic_caption))
        actions.addLayout(self._stack_action(self._mine_btn, self._mine_caption))
        actions.addStretch()
        layout.addSpacing(4)
        layout.addLayout(actions)
        self._error = QLabel("")
        self._error.setObjectName("errorHint")
        self._error.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._error.setWordWrap(True)
        layout.addWidget(self._error)
        host_row.addWidget(card, 1)
        host_row.addStretch()
        outer.addWidget(host)
        outer.addStretch(1)

        self._playhead = QTimer(self)
        self._playhead.setInterval(40)
        self._playhead.timeout.connect(self._sync_playhead)
        self._playhead.start()
        self._sync()

    def _build_nav(self) -> QHBoxLayout:
        """句子导航放在卡片顶部：左边上一句，中间计数，右边下一句和译文。"""
        row = QHBoxLayout()
        row.setSpacing(10)
        self._prev_btn = TransportButton("prev", "上一句")
        self._next_btn = TransportButton("next", "下一句")
        self._counter = QLabel("0/0")
        self._counter.setObjectName("intensiveCounter")
        self._counter.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._zh_btn = QPushButton("译文")
        self._zh_btn.setObjectName("switchButton")
        self._zh_btn.setCheckable(True)
        self._zh_btn.setChecked(True)
        self._zh_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._zh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._prev_btn.clicked.connect(lambda: self._session.step(-1))
        self._next_btn.clicked.connect(lambda: self._session.step(1))
        self._zh_btn.toggled.connect(self._on_zh_toggled)
        self._sync_btn = QPushButton("同步线上")
        self._sync_btn.setObjectName("switchButton")
        self._sync_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._sync_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sync_btn.setToolTip("把本机改过的时间戳写回云端文档，需要密码")
        self._sync_btn.clicked.connect(self._sync_times_online)
        self._sync_btn.hide()
        row.addWidget(self._prev_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addStretch()
        row.addWidget(self._counter)
        row.addStretch()
        row.addWidget(self._next_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self._sync_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self._zh_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        return row

    def _build_wave_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("wavePanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)
        self._wave = WaveformBar()
        self._wave.seeked.connect(self._on_wave_seek)
        self._wave.rangeChanged.connect(self._on_range_changed)
        layout.addWidget(self._wave)

        controls = QHBoxLayout()
        controls.setSpacing(10)
        self._play_btn = TransportButton("play", "播放 / 暂停")
        self._play_btn.clicked.connect(self._toggle_wave_play)
        self._repeat_box = QComboBox()
        self._repeat_box.setObjectName("repeatBox")
        self._repeat_box.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._repeat_box.setCursor(Qt.CursorShape.PointingHandCursor)
        for label, _repeats in _REPEAT_CHOICES:
            self._repeat_box.addItem(label)
        self._repeat_box.currentIndexChanged.connect(self._on_repeat_changed)
        self._range_hint = QLabel(self._hint_text())
        self._range_hint.setObjectName("rangeHint")
        self._range_hint.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._range_hint.setWordWrap(True)

        left = QWidget()
        left_layout = QHBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(self._range_hint, 1)

        right = QWidget()
        right_layout = QHBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(10)
        right_layout.addWidget(self._repeat_box, 0, Qt.AlignmentFlag.AlignVCenter)
        right_layout.addStretch()

        controls.addWidget(left, 1)
        controls.addWidget(self._play_btn, 0, Qt.AlignmentFlag.AlignCenter)
        controls.addWidget(right, 1)
        layout.addLayout(controls)

        edit_row = QHBoxLayout()
        edit_row.setSpacing(10)
        self._edit_hint = QLabel("拖动两端或重新框选；波形不够时拖动下方滚动条，播放检查范围是否完整")
        self._edit_hint.setObjectName("rangeHint")
        self._cancel_time_btn = QPushButton("取消")
        self._cancel_time_btn.setObjectName("switchButton")
        self._cancel_time_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_time_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._save_time_btn = QPushButton("保存")
        self._save_time_btn.setObjectName("saveTimeButton")
        self._save_time_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save_time_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._cancel_time_btn.clicked.connect(self._cancel_time_edit)
        self._save_time_btn.clicked.connect(self._save_time_edit)
        edit_row.addWidget(self._edit_hint, 1)
        edit_row.addWidget(self._cancel_time_btn)
        edit_row.addWidget(self._save_time_btn)
        self._edit_bar = QWidget()
        self._edit_bar.setLayout(edit_row)
        self._edit_bar.hide()
        layout.addWidget(self._edit_bar)
        return panel

    def _action(self, kind: str, caption: str, big: bool) -> tuple[CircleActionButton, QLabel]:
        button = CircleActionButton(kind, caption, primary=big)
        label = QLabel(caption)
        label.setObjectName("shadowCaption")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        return button, label

    @staticmethod
    def _stack_action(button: CircleActionButton, label: QLabel) -> QVBoxLayout:
        layout = QVBoxLayout()
        layout.setSpacing(6)
        layout.addWidget(button, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(label)
        return layout

    # ---- 会话信号 ----

    def on_activated(self) -> None:
        self._session.set_sentence_lock(True)
        self._apply_repeats()
        self._ensure_waveform()

    def on_transcript_changed(self) -> None:
        path = self._session.audio_path
        same_audio = path is not None and str(path) == self._decoded_path and self._samples is not None
        if not same_audio:
            self._recordings.clear()
            self._samples = None
            self._sample_rate = 0
            self._decoded_path = ""
        self._editing_times = False
        self.rebuild()
        self._ensure_waveform()
        self._sync()

    def on_current_changed(self, index: int, word_index: int | None) -> None:
        if self._editing_times and (self._view is None or self._view.sentence.index - 1 != index):
            self._editing_times = False
        if self._view is not None and self._view.sentence.index - 1 != index:
            self.rebuild()
        elif self._view is None:
            self.rebuild()
        elif not self._editing_times:
            self._refresh_timestamp()
        self._sync()

    def on_state_changed(self, state: str) -> None:
        self._play_btn.set_kind("pause" if state == "playing" else "play")
        self._sync()

    def rebuild(self) -> None:
        while self._view_host.count():
            item = self._view_host.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self._view = None
        sentence = self._session.sentence(self._session.current)
        total = len(self._session.sentences)
        current = self._session.current + 1 if sentence is not None else 0
        self._counter.setText(f"{current}/{total}")
        self._prev_btn.setEnabled(sentence is not None and self._session.current > 0)
        self._next_btn.setEnabled(sentence is not None and self._session.current + 1 < total)
        if sentence is None:
            self._wave.set_span(0.0, 1.0, None, 0)
            self._time_btn.hide()
            self._edit_bar.hide()
            return
        self._time_btn.show()
        view = SentenceView(sentence, show_index=False, center=False, font_px=18)
        view.set_visibility(True, self._show_zh)
        self._view = view
        self._view_host.addWidget(view)
        self._refresh_timestamp()
        if self._editing_times:
            self._show_edit_wave()
        else:
            self._edit_bar.hide()
            self._reload_wave(sentence.start, sentence.end)

    # ---- 波形与播放 ----

    def _ensure_waveform(self) -> None:
        path = self._session.audio_path
        if path is None:
            return
        key = str(path)
        if self._decoded_path == key and self._samples is not None:
            sentence = self._session.sentence(self._session.current)
            if sentence is not None:
                if self._editing_times:
                    self._show_edit_wave()
                else:
                    self._reload_wave(sentence.start, sentence.end)
            return
        if self._decoder is not None and self._decoder.isRunning():
            return
        self._decoder = _DecodeThread(path, self)
        self._decoder.finished_ok.connect(self._on_decoded)
        self._decoder.failed.connect(self._on_decode_failed)
        self._decoder.start()

    def _on_decoded(self, samples: object, rate: int, path: str) -> None:
        if self._session.audio_path is None or str(self._session.audio_path) != path:
            return
        self._samples = samples if isinstance(samples, np.ndarray) else None
        self._sample_rate = rate
        self._decoded_path = path
        sentence = self._session.sentence(self._session.current)
        if sentence is not None:
            if self._editing_times:
                self._show_edit_wave()
            else:
                self._reload_wave(sentence.start, sentence.end)

    def _on_decode_failed(self, message: str) -> None:
        self._error.setText(message)

    def _hint_text(self, selected: tuple[float, float] | None = None) -> str:
        sentence = self._session.sentence(self._session.current)
        if sentence is None:
            return "拖动波形可选中一小段"
        if self._editing_times:
            chosen = selected or self._wave.selected_range() or (sentence.start, sentence.end)
            millis = int(round(max(0.0, chosen[1] - chosen[0]) * 1000))
            prefix = f"{millis // 1000}.{millis % 1000:03d}秒"
            return f"{prefix}  拖动两端调整这句起止"
        millis = int(round(max(0.0, sentence.end - sentence.start) * 1000))
        prefix = f"{millis // 1000}.{millis % 1000:03d}秒"
        if selected is None:
            return f"{prefix}  拖动波形可选中一小段"
        start, end = selected
        return f"{prefix}  已选 {end - start:.1f} 秒，播放时只播这一段"

    def _reload_wave(self, start: float, end: float) -> None:
        samples = self._samples if self._samples is not None and self._sample_rate > 0 else None
        rate = self._sample_rate if samples is not None else 0
        self._wave.set_span(start, end, samples, rate)
        self._range_hint.setText(self._hint_text())

    def _audio_duration(self) -> float:
        if self._samples is not None and self._sample_rate > 0:
            frames = int(self._samples.shape[0])
            return frames / self._sample_rate
        return self._session.duration()

    def _refresh_timestamp(self, selected: tuple[float, float] | None = None) -> None:
        sentence = self._session.sentence(self._session.current)
        if sentence is None:
            self._time_btn.setText("")
            return
        start, end = selected or (sentence.start, sentence.end)
        self._time_btn.setText(f"{format_timestamp(start)} --> {format_timestamp(end)}")

    def _show_edit_wave(self) -> None:
        sentence = self._session.sentence(self._session.current)
        if sentence is None:
            return
        samples = self._samples if self._samples is not None and self._sample_rate > 0 else None
        rate = self._sample_rate if samples is not None else 0
        duration = self._audio_duration()
        win_start, win_end = sentence_edit_window(sentence.start, sentence.end, duration)
        self._wave.set_edit_span(
            win_start,
            win_end,
            (sentence.start, sentence.end),
            samples,
            rate,
            content_start=0.0,
            content_end=duration or win_end,
        )
        self._edit_bar.show()
        self._range_hint.setText(self._hint_text((sentence.start, sentence.end)))
        self._refresh_timestamp((sentence.start, sentence.end))

    def _begin_time_edit(self) -> None:
        if self._recorder.recording:
            return
        sentence = self._session.sentence(self._session.current)
        if sentence is None:
            return
        self._session.pause()
        self._record_player.stop()
        self._editing_times = True
        self._show_edit_wave()
        self._sync()

    def _cancel_time_edit(self) -> None:
        self._editing_times = False
        self._session.pause()
        sentence = self._session.sentence(self._session.current)
        self._edit_bar.hide()
        if sentence is not None:
            self._reload_wave(sentence.start, sentence.end)
            self._refresh_timestamp()
        self._sync()

    def _save_time_edit(self) -> None:
        selected = self._wave.selected_range()
        sentence = self._session.sentence(self._session.current)
        if selected is None or sentence is None:
            return
        start, end = selected
        if end - start < 0.08:
            self._error.setText("选中的时间太短，请重新拖动起止位置。")
            return
        if not self._session.save_sentence_times(self._session.current, start, end):
            return
        self._error.setText("")
        self._editing_times = False
        self._edit_bar.hide()
        self.rebuild()
        self._sync()

    def _sync_times_online(self) -> None:
        script = self._session.transcript_path
        if script is None or not self._session.sentences:
            return
        if cached_remote_id(script) is None:
            QMessageBox.information(self, "不能同步", "这套试题不是从云端打开的，只能改本地数据。")
            return
        if not has_unsynced_overrides(script):
            QMessageBox.information(self, "不用同步", "当前没有需要同步的本地时间修改。")
            return
        password, ok = QInputDialog.getText(
            self,
            "同步线上",
            "同步线上文档需要密码。密码不正确时，只会保留本地修改。",
            QLineEdit.EchoMode.Password,
        )
        if not ok:
            return
        if not password_allows_online_save(password):
            QMessageBox.warning(self, "不能同步", "密码不正确，只能修改本地的数据。")
            return
        try:
            write_transcript_times(script, self._session.sentences)
            sync_listening_script(listening_client(), script)
            mark_overrides_synced(script)
        except (CloudError, OSError, ValueError) as exc:
            QMessageBox.warning(self, "同步失败", str(exc) or "线上文档没有更新，本地修改仍保留。")
            return
        QMessageBox.information(self, "已同步", "线上文档的时间戳已更新。")
        self._sync()

    def _on_wave_seek(self, seconds: float) -> None:
        if self._recorder.recording or self._editing_times:
            return
        sentence = self._session.sentence(self._session.current)
        if sentence is None:
            return
        self._record_player.stop()
        self._wave.clear_range()
        self._session.play_range(
            self._session.current,
            seconds,
            sentence.end,
            lock=True,
            replay_start=sentence.start,
        )

    def _on_range_changed(self, selected: object) -> None:
        if self._editing_times:
            if isinstance(selected, tuple):
                self._range_hint.setText(self._hint_text(selected))
                self._refresh_timestamp(selected)
            return
        if not isinstance(selected, tuple):
            self._range_hint.setText(self._hint_text())
            return
        start, end = selected
        self._range_hint.setText(self._hint_text((start, end)))
        if self._recorder.recording:
            return
        self._record_player.stop()
        self._session.play_range(self._session.current, start, end, lock=True)

    def _toggle_wave_play(self) -> None:
        if self._recorder.recording:
            return
        sentence = self._session.sentence(self._session.current)
        if sentence is None:
            return
        self._record_player.stop()
        if self._session.state == "playing":
            self._session.pause()
            return
        selected = self._wave.selected_range()
        if selected is not None:
            start, end = selected
            paused_inside = (
                self._session.state == "paused"
                and start <= self._session.position() < end - 0.08
            )
            if paused_inside:
                self._session.toggle_play(lock=True)
                return
            self._session.play_range(
                self._session.current,
                start,
                end,
                lock=True,
                clamp_to_sentence=not self._editing_times,
            )
            return
        if self._session.state == "paused":
            self._session.toggle_play(lock=True)
            return
        self._session.play_current(lock=True)

    def _on_repeat_changed(self, _index: int) -> None:
        self._apply_repeats()

    def _apply_repeats(self) -> None:
        index = max(0, self._repeat_box.currentIndex())
        self._session.set_repeats(_REPEAT_CHOICES[index][1])

    def _sync_playhead(self) -> None:
        if self._session.sentence(self._session.current) is None:
            return
        if self._session.state in {"playing", "paused"}:
            self._wave.set_position(
                self._session.position(),
                follow=self._editing_times and self._session.state == "playing",
            )

    def _on_zh_toggled(self, checked: bool) -> None:
        self._show_zh = checked
        if self._view is not None:
            self._view.set_visibility(True, checked)

    # ---- 跟读 ----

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
        self._mic_btn.setEnabled(ready)
        self._mine_btn.setEnabled(ready and not recording and self._session.current in self._recordings)
        self._play_btn.setEnabled(ready and not recording)
        self._repeat_box.setEnabled(ready and not recording)
        self._wave.setEnabled(ready and not recording)
        self._time_btn.setEnabled(ready and not recording)
        self._save_time_btn.setEnabled(ready and not recording)
        self._cancel_time_btn.setEnabled(ready and not recording)
        script = self._session.transcript_path
        can_sync = (
            ready
            and not recording
            and script is not None
            and cached_remote_id(script) is not None
            and has_unsynced_overrides(script)
        )
        self._sync_btn.setVisible(can_sync)
        self._sync_btn.setEnabled(can_sync)
        self._prev_btn.setEnabled(ready and self._session.current > 0 and not recording)
        self._next_btn.setEnabled(ready and self._session.current + 1 < len(self._session.sentences) and not recording)
        self._mic_btn.set_kind("stop" if recording else "mic")
        self._mic_btn.setToolTip("停止跟读" if recording else "开始跟读")
        self._mic_caption.setText("停止跟读" if recording else "开始跟读")
        self._play_btn.set_kind("pause" if self._session.state == "playing" else "play")
