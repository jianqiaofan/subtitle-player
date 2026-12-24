"""可复用的问AI对话框。其他页面传入选中文本即可打开。"""

from __future__ import annotations

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.ask_ai import DEFAULT_SYSTEM_PROMPT, ask_model, build_ask_messages
from core.config import is_deepseek_configured, load_config
from gui.llm_settings_dialog import LlmSettingsDialog

_DIALOG_STYLE = """
QDialog {
    background: #f5f7fb;
    color: #2c3138;
    font-family: "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 14px;
}
QLabel#askTitle {
    color: #5d6772;
    font-size: 12px;
    background: transparent;
}
QLabel#askCost {
    color: #8b939e;
    font-size: 12px;
    background: transparent;
}
QTextEdit {
    background: white;
    color: #2c3138;
    border: 1px solid #e1e6ee;
    border-radius: 8px;
    padding: 8px;
    selection-background-color: #c9d8ff;
}
QPushButton#askSend {
    background: #3d6bff;
    color: white;
    border: none;
    border-radius: 14px;
    padding: 6px 18px;
}
QPushButton#askSend:disabled { background: #c5d4ff; }
QPushButton#askClose {
    background: #eef1f6;
    color: #3d4654;
    border: none;
    border-radius: 14px;
    padding: 6px 18px;
}
"""


def open_ask_ai(
    selected: str,
    context: str = "",
    parent: QWidget | None = None,
    *,
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
) -> None:
    """打开问AI对话框。selected 为选中文本，context 为可选上下文。"""
    text = selected.strip()
    if not text:
        return
    dialog = AskAiDialog(text, context, parent, system_prompt=system_prompt)
    dialog.exec()


def text_edit_height_for_lines(edit: QTextEdit, lines: int) -> int:
    """按当前字体计算文本框显示指定行数所需的高度。"""
    edit.ensurePolished()
    spacing = edit.fontMetrics().lineSpacing()
    document_margin = int(edit.document().documentMargin())
    chrome = edit.contentsMargins().top() + edit.contentsMargins().bottom()
    if chrome <= 0:
        chrome = edit.frameWidth() * 2 + 16
    viewport = spacing * lines + document_margin * 2
    return viewport + chrome


class _AskThread(QThread):
    finished_ok = pyqtSignal(str, str)
    failed = pyqtSignal(str)

    def __init__(self, messages: list[dict[str, str]], parent=None) -> None:
        super().__init__(parent)
        self._messages = messages

    def run(self) -> None:
        try:
            answer, cost_text = ask_model(self._messages)
        except Exception as exc:
            self.failed.emit(str(exc).strip() or "询问失败")
            return
        self.finished_ok.emit(answer, cost_text)


class AskAiDialog(QDialog):
    """上面显示选中内容，下面写提示词，发送后显示大模型回答。"""

    def __init__(
        self,
        selected: str,
        context: str = "",
        parent=None,
        *,
        system_prompt: str = DEFAULT_SYSTEM_PROMPT,
    ) -> None:
        super().__init__(parent)
        self._selected = selected.strip()
        self._context = context.strip()
        self._system_prompt = system_prompt
        self._worker: _AskThread | None = None
        self.setWindowTitle("问AI")
        self.resize(560, 560)
        self.setStyleSheet(_DIALOG_STYLE)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(8)

        layout.addWidget(self._caption("选中内容"))
        self._selected_view = self._readonly_box(self._selected, lines=2)
        layout.addWidget(self._selected_view)

        if self._context and self._context != self._selected:
            layout.addWidget(self._caption("所在句子"))
            self._context_view = self._readonly_box(self._context, lines=2)
            layout.addWidget(self._context_view)

        layout.addWidget(self._caption("提示词"))
        self._prompt = QTextEdit()
        self._prompt.setPlaceholderText("写下你想问的问题，例如：这个短语是什么意思？")
        self._prompt.setFixedHeight(96)
        layout.addWidget(self._prompt)

        layout.addWidget(self._caption("回答"))
        self._answer = QTextEdit()
        self._answer.setReadOnly(True)
        self._answer.setPlaceholderText("发送后，大模型的回答会显示在这里。")
        self._answer.setFixedHeight(text_edit_height_for_lines(self._answer, 10))
        self._answer.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._answer.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(self._answer)
        self._cost = QLabel("")
        self._cost.setObjectName("askCost")
        layout.addWidget(self._cost)

        buttons = QHBoxLayout()
        buttons.addStretch()
        self._send_btn = QPushButton("发送")
        self._send_btn.setObjectName("askSend")
        self._send_btn.clicked.connect(self._send)
        close_btn = QPushButton("关闭")
        close_btn.setObjectName("askClose")
        close_btn.clicked.connect(self.reject)
        buttons.addWidget(self._send_btn)
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)
        self._apply_box_heights()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._apply_box_heights()

    def _apply_box_heights(self) -> None:
        self._selected_view.setFixedHeight(text_edit_height_for_lines(self._selected_view, 2))
        context_view = getattr(self, "_context_view", None)
        if context_view is not None:
            context_view.setFixedHeight(text_edit_height_for_lines(context_view, 2))
        self._answer.setFixedHeight(text_edit_height_for_lines(self._answer, 10))
        self.adjustSize()

    def _readonly_box(self, text: str, *, lines: int) -> QTextEdit:
        view = QTextEdit()
        view.setReadOnly(True)
        view.setPlainText(text)
        view.setFixedHeight(text_edit_height_for_lines(view, lines))
        view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        return view

    @staticmethod
    def _caption(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("askTitle")
        return label

    def _send(self) -> None:
        prompt = self._prompt.toPlainText().strip()
        if not prompt:
            QMessageBox.information(self, "提示", "请先写下提示词。")
            return
        if not self._ensure_configured():
            return
        if self._worker is not None and self._worker.isRunning():
            return
        self._send_btn.setEnabled(False)
        self._answer.setPlainText("正在询问...")
        self._cost.setText("")
        messages = build_ask_messages(
            self._selected,
            self._context,
            prompt,
            system_prompt=self._system_prompt,
        )
        self._worker = _AskThread(messages, self)
        self._worker.finished_ok.connect(self._on_answer)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _ensure_configured(self) -> bool:
        config = load_config()
        if is_deepseek_configured(config):
            return True
        answer = QMessageBox.question(
            self,
            "未配置大模型",
            "问AI需要配置 DeepSeek API Key，与字幕播放器共用同一份配置。\n是否现在打开「大模型配置」？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        updated = LlmSettingsDialog.open_settings(config, self)
        return updated is not None and is_deepseek_configured(updated)

    def _on_answer(self, text: str, cost_text: str) -> None:
        self._answer.setPlainText(text or "大模型没有返回内容。")
        self._cost.setText(cost_text)
        self._send_btn.setEnabled(True)

    def _on_failed(self, message: str) -> None:
        self._answer.setPlainText("")
        self._cost.setText("")
        self._send_btn.setEnabled(True)
        QMessageBox.warning(self, "询问失败", message)
