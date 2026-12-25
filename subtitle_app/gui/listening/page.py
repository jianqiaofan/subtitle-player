"""听力精听的标签页基类。

每个标签页都是一个独立模块，只负责自己的一页界面；练习稿、播放状态都从
ListeningSession 读取，页面之间不直接互相调用。
"""

from __future__ import annotations

from PyQt6.QtWidgets import QWidget

from gui.listening.session import ListeningSession


class ListeningPage(QWidget):
    """一页的公共部分：持有会话对象，并响应它的信号。"""

    def __init__(self, session: ListeningSession, parent=None) -> None:
        super().__init__(parent)
        self._session = session
        session.transcriptChanged.connect(self.on_transcript_changed)
        session.currentChanged.connect(self.on_current_changed)
        session.stateChanged.connect(self.on_state_changed)
        session.playbackStarted.connect(self.on_playback_started)
        self.build()

    def build(self) -> None:
        """子类在这里搭界面。"""

    def on_transcript_changed(self) -> None:
        """练习稿换了。"""

    def on_current_changed(self, index: int, word_index: int | None) -> None:
        """播放位置变了。"""

    def on_state_changed(self, state: str) -> None:
        """播放状态变了。"""

    def on_playback_started(self, audio_path: Path) -> None:
        """这套音频开始播放了。"""

    def on_activated(self) -> None:
        """标签页被切到前台。"""
