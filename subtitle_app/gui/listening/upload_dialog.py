"""上传一套听力试题：选资料集、音频、字幕、答案，并填写试题名。"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.listening_cloud import LISTENING_COLLECTIONS, ListeningUpload, default_test_name

_DIALOG_STYLE = """
QDialog {
    background: #f5f7fb;
    color: #2c3138;
    font-family: "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 14px;
}
QLabel#uploadTitle {
    color: #2a2f36;
    font-size: 16px;
    font-weight: 600;
    background: transparent;
}
QLabel#uploadHint {
    color: #8b939e;
    background: transparent;
    font-size: 12px;
}
QLabel#fieldLabel {
    color: #5d6772;
    background: transparent;
    min-width: 72px;
}
QLineEdit, QComboBox {
    background: white;
    color: #2c3138;
    border: 1px solid #e1e6ee;
    border-radius: 8px;
    padding: 6px 10px;
    min-height: 28px;
}
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView {
    background: white;
    color: #2c3138;
    selection-background-color: #e8edf5;
    border: 1px solid #e1e6ee;
}
QPushButton#pickButton {
    background: #eef1f6;
    color: #3d4654;
    border: none;
    border-radius: 8px;
    padding: 6px 12px;
}
QPushButton#pickButton:hover { background: #e4e9f2; }
QPushButton#uploadSubmit {
    background: #3d6bff;
    color: white;
    border: none;
    border-radius: 14px;
    padding: 6px 18px;
    min-width: 88px;
}
QPushButton#uploadCancel {
    background: transparent;
    color: #5d6772;
    border: none;
    padding: 6px 12px;
}
"""


class UploadListeningDialog(QDialog):
    """收集一套试题的资料集、三个文件和试题名。点上传后才关闭并交出结果。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("上传资料")
        self.setModal(True)
        self.setMinimumWidth(560)
        self.setStyleSheet(_DIALOG_STYLE)
        self._audio: Path | None = None
        self._subtitle: Path | None = None
        self._html: Path | None = None
        self._name_follows_audio = True
        self._payload: ListeningUpload | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 16)
        layout.setSpacing(12)

        title = QLabel("上传资料")
        title.setObjectName("uploadTitle")
        layout.addWidget(title)
        hint = QLabel("先选资料集，再选 MP3、字幕和试题答案。试题名称默认与 MP3 文件同名。")
        hint.setObjectName("uploadHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self._collection = QComboBox()
        self._collection.addItems(list(LISTENING_COLLECTIONS))
        layout.addLayout(self._field_row("资料集", self._collection))

        self._audio_label = self._path_label("尚未选择 MP3 音频")
        audio_btn = self._pick_button("选择MP3音频")
        audio_btn.clicked.connect(self._pick_audio)
        layout.addLayout(self._file_row("MP3音频", self._audio_label, audio_btn))

        self._subtitle_label = self._path_label("尚未选择字幕文件")
        subtitle_btn = self._pick_button("选择字幕文件")
        subtitle_btn.clicked.connect(self._pick_subtitle)
        layout.addLayout(self._file_row("字幕文件", self._subtitle_label, subtitle_btn))

        self._html_label = self._path_label("尚未选择试题答案文件")
        html_btn = self._pick_button("选择试题答案")
        html_btn.clicked.connect(self._pick_html)
        layout.addLayout(self._file_row("试题答案", self._html_label, html_btn))

        self._name = QLineEdit()
        self._name.setPlaceholderText("默认与 MP3 文件同名")
        self._name.textEdited.connect(self._on_name_edited)
        layout.addLayout(self._field_row("试题名称", self._name))

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("取消")
        cancel.setObjectName("uploadCancel")
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        submit = QPushButton("上传")
        submit.setObjectName("uploadSubmit")
        submit.setCursor(Qt.CursorShape.PointingHandCursor)
        submit.clicked.connect(self._submit)
        buttons.addWidget(cancel)
        buttons.addWidget(submit)
        layout.addLayout(buttons)

    def payload(self) -> ListeningUpload | None:
        return self._payload

    def _field_row(self, label: str, widget: QWidget) -> QHBoxLayout:
        row = QHBoxLayout()
        caption = QLabel(label)
        caption.setObjectName("fieldLabel")
        row.addWidget(caption)
        row.addWidget(widget, 1)
        return row

    def _file_row(self, label: str, path_label: QLabel, button: QPushButton) -> QHBoxLayout:
        row = QHBoxLayout()
        caption = QLabel(label)
        caption.setObjectName("fieldLabel")
        row.addWidget(caption)
        row.addWidget(path_label, 1)
        row.addWidget(button)
        return row

    def _path_label(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("uploadHint")
        label.setWordWrap(True)
        return label

    def _pick_button(self, text: str) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("pickButton")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    def _pick_audio(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(self, "选择MP3音频", "", "MP3 音频 (*.mp3)")
        if not path:
            return
        self._audio = Path(path)
        self._audio_label.setText(self._audio.name)
        if self._name_follows_audio or not self._name.text().strip():
            self._name.setText(default_test_name(self._audio))
            self._name_follows_audio = True

    def _pick_subtitle(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self,
            "选择字幕文件",
            "",
            "字幕文件 (*.srt *.vtt *.json)",
        )
        if not path:
            return
        self._subtitle = Path(path)
        self._subtitle_label.setText(self._subtitle.name)

    def _pick_html(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self,
            "选择试题答案文件",
            "",
            "试题答案 (*.html *.htm)",
        )
        if not path:
            return
        self._html = Path(path)
        self._html_label.setText(self._html.name)

    def _on_name_edited(self, _text: str) -> None:
        self._name_follows_audio = False

    def _submit(self) -> None:
        name = self._name.text().strip()
        if not name and self._audio is not None:
            name = default_test_name(self._audio)
            self._name.setText(name)
        try:
            self._payload = ListeningUpload.from_fields(
                collection=self._collection.currentText(),
                test_name=name,
                audio=self._audio,
                subtitle=self._subtitle,
                html=self._html,
            )
        except ValueError as exc:
            QMessageBox.warning(self, "无法上传", str(exc))
            return
        self.accept()
