"""听力精听各页共用的样式表。"""

STYLE = """
QMainWindow, QWidget#listeningRoot {
    background: #f5f7fb;
    color: #2c3138;
    font-family: "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 14px;
}
QLabel#lessonTitle {
    color: #2a2f36;
    font-size: 16px;
    font-weight: 600;
    background: transparent;
}
QPushButton#modeTab {
    background: transparent;
    color: #66707c;
    border: none;
    border-radius: 15px;
    padding: 6px 18px;
    font-size: 14px;
}
QPushButton#modeTab:checked {
    background: #3d6bff;
    color: white;
}
QWidget#tabHost {
    background: #e8edf5;
    border-radius: 18px;
}
QScrollArea { background: transparent; border: none; }
QWidget#listHost, QWidget#listColumn { background: transparent; }
QTextEdit {
    background: transparent;
    border: none;
    color: #2c3138;
    selection-background-color: #c9d8ff;
    selection-color: #1f2a44;
}
QMenu {
    background: white;
    color: #2c3138;
    border: 1px solid #e1e6ee;
    padding: 4px;
}
QMenu::item {
    padding: 6px 18px;
}
QMenu::item:selected {
    background: #e8edf5;
}
QMenu::item:disabled {
    color: #b0b6c0;
}
QFrame#shadowCard {
    background: #f3f5f8;
    border: none;
    border-radius: 16px;
}
QLabel#errorHint {
    color: #e23b3b;
    background: transparent;
    font-size: 13px;
}
QPushButton#shadowSide {
    background: transparent;
    border: none;
    padding: 0;
    min-width: 48px;
    max-width: 48px;
    min-height: 48px;
    max-height: 48px;
}
QFrame#transport {
    background: #f5f7fb;
    border-top: 1px solid #e6eaf0;
}
QSlider::groove:horizontal {
    height: 4px;
    background: #e1e6ee;
    border-radius: 2px;
}
QSlider::sub-page:horizontal {
    background: #3d6bff;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    width: 12px;
    margin: -5px 0;
    background: #3d6bff;
    border-radius: 6px;
}
QPushButton#textButton {
    background: transparent;
    color: #5d6772;
    border: none;
    padding: 4px 8px;
    font-size: 13px;
}
QPushButton#textButton:hover { color: #3d6bff; }
QPushButton#roundButton, QPushButton#playButton {
    background: transparent;
    border: none;
    padding: 0;
}
QPushButton#roundButton {
    min-width: 40px;
    max-width: 40px;
    min-height: 40px;
    max-height: 40px;
}
QPushButton#playButton {
    min-width: 52px;
    max-width: 52px;
    min-height: 52px;
    max-height: 52px;
}
QPushButton#switchButton {
    background: #eef1f6;
    color: #8b939e;
    border: none;
    border-radius: 13px;
    padding: 4px 12px;
    font-size: 13px;
}
QPushButton#switchButton:checked {
    background: #3d6bff;
    color: white;
}
QPushButton#micButton {
    background: transparent;
    border: none;
    padding: 0;
    min-width: 64px;
    max-width: 64px;
    min-height: 64px;
    max-height: 64px;
}
QLabel#shadowCaption {
    color: #66707c;
    background: transparent;
    font-size: 12px;
}
QLabel#counterLabel {
    color: #8b939e;
    background: transparent;
    font-size: 12px;
}
QLabel#intensiveCounter {
    color: #5d6772;
    background: transparent;
    font-size: 14px;
    font-weight: 600;
    min-width: 64px;
}
QFrame#wavePanel {
    background: #ffffff;
    border: 1px solid #e6eaf0;
    border-radius: 12px;
}
QLabel#rangeHint {
    color: #8b939e;
    background: transparent;
    font-size: 12px;
}
QPushButton#timeStampButton {
    background: transparent;
    color: #3d6bff;
    border: none;
    padding: 0;
    font-size: 13px;
    font-weight: 600;
    text-align: left;
}
QPushButton#timeStampButton:hover {
    color: #2c54e0;
}
QPushButton#timeStampButton:disabled {
    color: #b0b6c0;
}
QPushButton#saveTimeButton {
    background: #3d6bff;
    color: white;
    border: none;
    border-radius: 13px;
    padding: 4px 12px;
    font-size: 13px;
}
QPushButton#saveTimeButton:hover { background: #2c54e0; }
QPushButton#saveTimeButton:disabled {
    background: #c5cedb;
    color: white;
}
QScrollBar#waveScroll:horizontal {
    background: #eef1f6;
    height: 14px;
    margin: 0;
    border-radius: 7px;
}
QScrollBar#waveScroll::handle:horizontal {
    background: #b7c3d6;
    min-width: 28px;
    border-radius: 6px;
}
QScrollBar#waveScroll::handle:horizontal:hover { background: #8fa0b8; }
QScrollBar#waveScroll::add-line:horizontal, QScrollBar#waveScroll::sub-line:horizontal {
    width: 0;
    height: 0;
}
QScrollBar#waveScroll::add-page:horizontal, QScrollBar#waveScroll::sub-page:horizontal {
    background: transparent;
}
QComboBox#repeatBox {
    background: #eef1f6;
    color: #3d4654;
    border: none;
    border-radius: 13px;
    padding: 5px 12px;
    min-width: 96px;
    font-size: 13px;
}
QComboBox#repeatBox:hover { background: #e4e9f2; }
QComboBox#repeatBox::drop-down {
    border: none;
    width: 18px;
}
QComboBox#repeatBox QAbstractItemView {
    background: white;
    color: #2c3138;
    selection-background-color: #e8edf5;
    border: 1px solid #e1e6ee;
}
QProgressBar#downloadBar {
    background: #e8edf5;
    border: none;
    border-radius: 8px;
    text-align: center;
    color: #3d4654;
    font-size: 11px;
    height: 16px;
}
QProgressBar#downloadBar::chunk {
    background: #3d6bff;
    border-radius: 8px;
}
QLabel#pageHint {
    color: #8b939e;
    background: transparent;
    padding: 48px;
}
"""
