"""听力精听窗口的内部状态：当前练习稿、音频、进程和播放位置。

各标签页共用这一个对象，页面只负责显示，播放的推进由这里统一维护。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, QUrl, pyqtSignal
from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer

from core.listening import (
    SentenceCue,
    Transcript,
    next_action,
    resolve_audio,
    seek_settled,
    word_index_at,
)
from core.listening_timestamps import (
    load_transcript_with_overrides,
    override_key,
    save_override,
)


@dataclass
class _Span:
    """一句的播放区间。anchor 是起播位置，lock 表示播完不自动进入下一句。"""

    index: int
    start: float
    end: float
    play_number: int
    lock: bool
    anchor: float
    replay_start: float


class ListeningSession(QObject):
    """练习稿的加载与逐句播放。界面通过信号更新，不直接操作播放器。"""

    transcriptChanged = pyqtSignal()
    currentChanged = pyqtSignal(int, object)  # 句子序号, 当前词序号或 None
    stateChanged = pyqtSignal(str)  # playing / paused / idle / gap
    error = pyqtSignal(str)
    playbackStarted = pyqtSignal(object)  # 本次练习的音频 Path

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._transcript: Transcript | None = None
        self._transcript_path: Path | None = None
        self._audio_path: Path | None = None
        self._rate = 1.0
        self._repeats = 1
        self._lock_sentence = False
        self._gap = 0.0
        self._current = 0
        self._state = "idle"
        self._span: _Span | None = None
        self._await_seek = False
        self._seek_tries = 0

        self._player = QMediaPlayer(self)
        self._audio = QAudioOutput(self)
        self._player.setAudioOutput(self._audio)
        self._player.errorOccurred.connect(self._on_player_error)
        self._player.mediaStatusChanged.connect(self._on_media_status)

        self._tick = QTimer(self)
        self._tick.setInterval(40)
        self._tick.timeout.connect(self._on_tick)
        self._tick.start()
        self._gap_timer = QTimer(self)
        self._gap_timer.setSingleShot(True)
        self._gap_timer.timeout.connect(self._on_gap_done)

    # ---- 只读状态 ----

    @property
    def transcript(self) -> Transcript | None:
        return self._transcript

    @property
    def transcript_path(self) -> Path | None:
        return self._transcript_path

    @property
    def audio_path(self) -> Path | None:
        return self._audio_path

    @property
    def sentences(self) -> tuple[SentenceCue, ...]:
        return self._transcript.sentences if self._transcript else ()

    @property
    def current(self) -> int:
        return self._current

    @property
    def state(self) -> str:
        return self._state

    def sentence(self, index: int) -> SentenceCue | None:
        if self._transcript is None or not 0 <= index < len(self._transcript.sentences):
            return None
        return self._transcript.sentences[index]

    def position(self) -> float:
        """当前播放位置（秒）。"""
        return self._player.position() / 1000

    def duration(self) -> float:
        """整段音频时长（秒）。播放器还没读到时返回 0。"""
        millis = self._player.duration()
        return millis / 1000 if millis > 0 else 0.0

    # ---- 加载 ----

    def load(self, script: Path, audio: Path | None = None) -> bool:
        try:
            transcript = load_transcript_with_overrides(script)
        except (ValueError, OSError) as exc:
            self.error.emit(str(exc))
            return False
        resolved = audio or resolve_audio(script, transcript)
        if resolved is None or not resolved.is_file():
            self.error.emit("练习稿旁边没有找到音频，请和练习稿一起指定。")
            return False
        self.apply(script, transcript, resolved)
        return True

    def apply(self, script: Path, transcript: Transcript, audio: Path) -> None:
        self.stop_all()
        self._transcript = transcript
        self._transcript_path = script
        self._audio_path = audio
        self._current = 0
        self._player.setSource(QUrl.fromLocalFile(str(audio)))
        self.transcriptChanged.emit()
        self.currentChanged.emit(0, None)

    # ---- 播放控制 ----

    def set_rate(self, rate: float) -> None:
        self._rate = rate
        if self._state == "playing":
            self._player.setPlaybackRate(rate)

    def set_repeats(self, repeats: int) -> None:
        """repeats 小于 1 时，当前句或选段会一直重播。"""
        self._repeats = repeats

    def set_sentence_lock(self, lock: bool) -> None:
        """锁住当前句：播完后停在这一句，不自动进入下一句。"""
        self._lock_sentence = lock
        if self._span is not None:
            self._span.lock = lock

    def toggle_play(self, lock: bool = False) -> None:
        if self._transcript is None:
            return
        if self._state == "playing":
            self.pause()
            return
        if self._state == "gap":
            self._gap_timer.stop()
            self._set_state("paused")
            return
        if (
            self._state == "paused"
            and self._span is not None
            and self.position() < self._span.end - 0.08
        ):
            if lock or self._lock_sentence:
                self._span.lock = True
            self._set_state("playing")
            self._player.play()
            return
        sentence = self._transcript.sentences[self._current]
        self.play_sentence(self._current, sentence.start, lock=lock or self._lock_sentence)

    def step(self, delta: int) -> None:
        if self._transcript is None:
            return
        index = min(max(0, self._current + delta), len(self._transcript.sentences) - 1)
        if index == self._current:
            return
        playing = self._state == "playing"
        self._current = index
        sentence = self._transcript.sentences[index]
        if playing:
            locked = self._lock_sentence or (self._span.lock if self._span is not None else False)
            self.play_sentence(index, sentence.start, lock=locked)
            return
        self.pause()
        self._player.setPosition(int(sentence.start * 1000))
        self._span = None
        self.currentChanged.emit(index, None)

    def play_sentence(self, index: int, anchor: float, lock: bool = False) -> None:
        if self._transcript is None:
            return
        self._gap_timer.stop()
        self._current = index
        sentence = self._transcript.sentences[index]
        anchor = min(max(sentence.start, anchor), sentence.end)
        self.play_range(
            index,
            anchor,
            sentence.end,
            lock=lock or self._lock_sentence,
            replay_start=sentence.start,
        )

    def play_range(
        self,
        index: int,
        start: float,
        end: float,
        lock: bool = True,
        replay_start: float | None = None,
        clamp_to_sentence: bool = True,
    ) -> None:
        """播放一段时间。默认夹在当前句里；改时间戳预览时可以播句外的选区。"""
        if self._transcript is None:
            return
        sentence = self.sentence(index)
        if sentence is None:
            return
        self._gap_timer.stop()
        self._current = index
        if clamp_to_sentence:
            start = min(max(sentence.start, start), max(sentence.start, sentence.end - 0.05))
            end = min(max(start + 0.05, end), sentence.end)
            loop_from = start if replay_start is None else min(max(sentence.start, replay_start), end)
        else:
            start = max(0.0, start)
            end = max(start + 0.05, end)
            duration = self.duration()
            if duration > 0:
                end = min(end, duration)
                start = min(start, max(0.0, end - 0.05))
            loop_from = start if replay_start is None else max(0.0, replay_start)
        self._begin_span(_Span(index, start, end, 1, lock or self._lock_sentence, start, loop_from))

    def save_sentence_times(self, index: int, start: float, end: float) -> bool:
        """把这一句的起止时间写到本机，并立刻用于当前练习。"""
        if self._transcript is None or self._transcript_path is None:
            return False
        sentence = self.sentence(index)
        if sentence is None or end <= start:
            return False
        key = override_key(self._transcript_path)
        try:
            save_override(key, sentence.index, start, end)
        except (OSError, ValueError) as exc:
            self.error.emit(str(exc) or "时间戳保存失败")
            return False
        try:
            self._transcript = load_transcript_with_overrides(self._transcript_path)
        except (ValueError, OSError) as exc:
            self.error.emit(str(exc) or "时间戳保存失败")
            return False
        self.pause()
        updated = self.sentence(index)
        if updated is not None:
            self._player.setPosition(int(updated.start * 1000))
        self._span = None
        self.transcriptChanged.emit()
        self.currentChanged.emit(index, None)
        return True

    def play_current(self, lock: bool = True) -> None:
        sentence = self.sentence(self._current)
        if sentence is not None:
            self.play_sentence(self._current, sentence.start, lock=lock)

    def pause(self) -> None:
        self._gap_timer.stop()
        if self._state == "playing":
            self._player.pause()
        self._set_state("paused" if self._transcript is not None else "idle")

    def stop_all(self) -> None:
        self._gap_timer.stop()
        self._player.stop()
        self._set_state("idle")
        self._span = None

    # ---- 内部推进 ----

    def _set_state(self, state: str) -> None:
        if state == self._state:
            return
        self._state = state
        self.stateChanged.emit(state)

    def _begin_span(self, span: _Span) -> None:
        self._span = span
        self._current = span.index
        self._await_seek = True
        self._seek_tries = 0
        self._player.setPlaybackRate(self._rate)
        self._player.setPosition(int(span.start * 1000))
        self._player.play()
        self._set_state("playing")
        self.currentChanged.emit(span.index, None)
        self.playbackStarted.emit(self._audio_path)

    def _on_tick(self) -> None:
        if self._transcript is None or self._state != "playing" or self._span is None:
            return
        position = self.position()
        if self._await_seek:
            if seek_settled(position, self._span.start, self._span.end):
                self._await_seek = False
            else:
                # 跳转后位置可能还停在上一句，别当成已播完而自动切到下一句。
                self._seek_tries += 1
                if self._seek_tries in (8, 20, 40, 80):
                    self._player.setPosition(int(self._span.start * 1000))
                if self._seek_tries <= 120:
                    return
                self._await_seek = False
                self._player.pause()
                self._set_state("paused")
                return
        sentence = self._transcript.sentences[self._span.index]
        self.currentChanged.emit(self._span.index, word_index_at(sentence, position))
        if position >= self._span.end - 0.04:
            self._finish_span()

    def _finish_span(self) -> None:
        span = self._span
        if span is None or self._transcript is None or self._state != "playing":
            return
        has_next = span.index + 1 < len(self._transcript.sentences)
        locked = span.lock or self._lock_sentence
        action = next_action(span.play_number, self._repeats, self._gap, has_next, locked)
        if action == "replay":
            self._begin_span(
                _Span(
                    span.index,
                    span.replay_start,
                    span.end,
                    span.play_number + 1,
                    span.lock,
                    span.replay_start,
                    span.replay_start,
                )
            )
            return
        if action == "advance":
            nxt = self._transcript.sentences[span.index + 1]
            self._begin_span(_Span(span.index + 1, nxt.start, nxt.end, 1, False, nxt.start, nxt.start))
            return
        if action == "gap":
            self._set_state("gap")
            self._player.pause()
            self._gap_timer.start(int(self._gap * 1000))
            return
        self._player.pause()
        self._set_state("paused")

    def _on_gap_done(self) -> None:
        if self._state != "gap" or self._span is None or self._transcript is None:
            return
        nxt = self._span.index + 1
        if nxt >= len(self._transcript.sentences):
            self._set_state("paused")
            return
        sentence = self._transcript.sentences[nxt]
        self._begin_span(_Span(nxt, sentence.start, sentence.end, 1, False, sentence.start, sentence.start))

    def _on_media_status(self, status) -> None:
        if status == QMediaPlayer.MediaStatus.EndOfMedia and self._state == "playing":
            self._finish_span()

    def _on_player_error(self, _error, message: str) -> None:
        if message:
            self.error.emit(message)
