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
    color: #5d6772;
    border: none;
    padding: 4px;
}
QFrame#transport {
    background: white;
    border-bottom: 1px solid #e6eaf0;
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
QPushButton#roundButton {
    background: white;
    color: #5c6672;
    border: 1px solid #e1e6ee;
    border-radius: 18px;
    min-width: 36px;
    max-width: 36px;
    min-height: 36px;
    max-height: 36px;
    font-size: 13px;
}
QPushButton#playButton {
    background: #3d6bff;
    color: white;
    border: none;
    border-radius: 20px;
    min-width: 40px;
    max-width: 40px;
    min-height: 40px;
    max-height: 40px;
    font-size: 14px;
}
QPushButton#playButton:disabled, QPushButton#roundButton:disabled {
    background: #eef1f6;
    color: #b0b6c0;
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
QPushButton#shadowSide:disabled { color: #c0c5ce; }
QPushButton#micButton {
    background: #3d6bff;
    color: white;
    border: none;
    border-radius: 32px;
    min-width: 64px;
    max-width: 64px;
    min-height: 64px;
    max-height: 64px;
    font-size: 22px;
}
QPushButton#micButton:disabled { background: #c5d4ff; }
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
QLabel#pageHint {
    color: #8b939e;
    background: transparent;
    padding: 48px;
}
"""
