"""试题答案标签页。

这里用来对照练习题的答案和解析：按题号列出答案、原文出处和讲解。
具体的题目结构和解析内容后面再补。
"""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QVBoxLayout

from gui.listening.page import ListeningPage


class AnswersPage(ListeningPage):
    """试题答案。目前只有空状态。"""

    def build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 8, 24, 24)
        self._empty = QLabel("打开练习材料后，这里会显示各题的答案和解析。")
        self._empty.setObjectName("pageHint")
        self._empty.setWordWrap(True)
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        outer.addWidget(self._empty, 1)
