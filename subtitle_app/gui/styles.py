DARK_STYLE = """
QMainWindow, QWidget:not(QVideoWidget) {
    background-color: #393939;
    color: #ffffff;
    font-family: "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 13px;
}
QVideoWidget {
    background-color: #000000;
    border: none;
}
QWidget#mediaViewport,
QWidget#subtitleVideoWidget {
    background-color: #000000;
    border: none;
}
QWidget#onscreenSubtitleOverlay {
    background-color: transparent;
    border: none;
}
QGroupBox {
    border: 1px solid rgba(255, 255, 255, 0.25);
    border-radius: 6px;
    margin-top: 12px;
    padding: 12px 10px 10px 10px;
    font-weight: bold;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: #e0e0e0;
}
QTableWidget {
    background-color: #2b2b2b;
    color: white;
    gridline-color: rgba(255, 255, 255, 0.15);
    border: 1px solid rgba(255, 255, 255, 0.2);
    border-radius: 4px;
    selection-background-color: rgba(185, 128, 255, 0.25);
}
QHeaderView::section {
    background-color: #333333;
    color: white;
    padding: 6px;
    border: none;
    border-right: 1px solid rgba(255, 255, 255, 0.15);
    border-bottom: 1px solid rgba(255, 255, 255, 0.15);
}
QPushButton {
    color: #b980ff;
    background-color: #212121;
    border: 1px solid #555555;
    border-radius: 4px;
    padding: 7px 16px;
    min-height: 18px;
}
QPushButton:hover {
    border: 1px solid #b980ff;
    background-color: rgba(185, 128, 255, 0.08);
}
QPushButton:pressed {
    background-color: #1a1a1a;
}
QPushButton:disabled {
    color: #666666;
    border-color: #444444;
}
QPushButton#primaryButton {
    background-color: #6b3fa0;
    color: white;
    border: 1px solid #9060df;
    font-weight: bold;
}
QPushButton#primaryButton:hover {
    background-color: #7d4fbd;
}
QPushButton#iconButton {
    padding: 4px;
    min-width: 28px;
    max-width: 36px;
}
QPushButton#iconButton:checked {
    background-color: rgba(185, 128, 255, 0.18);
    border: 1px solid #b980ff;
}
QPushButton#linkButton {
    color: #d7b3ff;
    background-color: transparent;
    border: none;
    border-radius: 0;
    padding: 0 8px;
    min-height: 0;
    font-weight: normal;
}
QPushButton#linkButton:hover {
    color: #ffffff;
    background-color: transparent;
    border: none;
}
QPushButton#linkButton:pressed {
    color: #b980ff;
    background-color: transparent;
    border: none;
}
QToolButton#toolbarMenuButton {
    color: #b980ff;
    background-color: #212121;
    border: 1px solid #555555;
    border-radius: 4px;
    padding: 6px 10px;
    min-height: 18px;
}
QToolButton#toolbarMenuButton:hover {
    border: 1px solid #b980ff;
    background-color: rgba(185, 128, 255, 0.08);
}
QToolButton#toolbarMenuButton:pressed {
    background-color: #1a1a1a;
}
QMenu {
    background-color: #2b2b2b;
    color: #ffffff;
    border: 1px solid #555555;
    border-radius: 4px;
    padding: 4px 0;
}
QMenu::item {
    padding: 8px 28px 8px 16px;
}
QMenu::item:selected {
    background-color: rgba(185, 128, 255, 0.28);
}
QMenu::item:disabled {
    color: #666666;
}
QMenu::separator {
    height: 1px;
    background-color: rgba(255, 255, 255, 0.12);
    margin: 4px 8px;
}
QComboBox, QLineEdit, QSpinBox {
    background-color: #2b2b2b;
    color: white;
    border: 1px solid #555555;
    border-radius: 4px;
    padding: 5px 8px;
    min-height: 20px;
}
QComboBox::drop-down {
    border: none;
    width: 24px;
}
QComboBox QAbstractItemView {
    background-color: #2b2b2b;
    color: white;
    selection-background-color: rgba(185, 128, 255, 0.35);
}
QPlainTextEdit {
    background-color: #2b2b2b;
    color: #dddddd;
    border: 1px solid rgba(255, 255, 255, 0.2);
    border-radius: 4px;
    padding: 6px;
}
QProgressBar {
    background-color: #2b2b2b;
    border: 1px solid #555555;
    border-radius: 4px;
    text-align: center;
    color: white;
    height: 22px;
}
QProgressBar::chunk {
    background-color: #b980ff;
    border-radius: 3px;
}
QLabel#hintLabel {
    color: #aaaaaa;
    font-size: 12px;
}
QLabel#hintLabel a {
    color: #8ecaff;
}
QLabel#settingsFieldLabel {
    color: #ffffff;
}
QScrollBar:vertical {
    background: #393939;
    width: 10px;
    border-radius: 5px;
}
QScrollBar::handle:vertical {
    background: #b980ff;
    min-height: 30px;
    border-radius: 5px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
"""

PLAYER_LIST_STYLE = """
QListWidget {
    background-color: #2b2b2b;
    color: #eeeeee;
    border: 1px solid rgba(255, 255, 255, 0.2);
    border-radius: 4px;
    padding: 4px;
    font-size: 13px;
}
QListWidget::item {
    padding: 0px;
    border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}
QListWidget#subtitleListCompact::item {
    padding: 0px;
}
QListWidget::item:selected {
    background-color: rgba(185, 128, 255, 0.28);
    color: #ffffff;
}
QListWidget::item:hover {
    background-color: rgba(185, 128, 255, 0.12);
}
QPushButton#subtitleDensityButton {
    color: #b980ff;
    background-color: #212121;
    border: 1px solid #555555;
    border-radius: 4px;
    padding: 2px 8px;
    min-height: 18px;
    max-height: 24px;
    font-size: 12px;
}
QPushButton#subtitleDensityButton:hover {
    border: 1px solid #b980ff;
    background-color: rgba(185, 128, 255, 0.08);
}
QComboBox#subtitleLanguageCombo {
    color: #b980ff;
    background-color: #212121;
    border: 1px solid #555555;
    border-radius: 4px;
    padding: 2px 8px;
    min-height: 18px;
    max-height: 24px;
    font-size: 12px;
}
QComboBox#subtitleLanguageCombo:enabled:hover {
    border: 1px solid #b980ff;
}
QComboBox#subtitleLanguageCombo:disabled {
    color: #777777;
    background-color: #2a2a2a;
    border: 1px solid #3f3f3f;
}
QComboBox#subtitleLanguageCombo QAbstractItemView {
    background-color: #212121;
    color: #eeeeee;
    selection-background-color: rgba(185, 128, 255, 0.28);
}
QPushButton#subtitleTagButton {
    color: #dddddd;
    background-color: #212121;
    border: 1px solid #555555;
    border-radius: 4px;
    padding: 2px 8px;
    min-height: 18px;
    max-height: 24px;
    font-size: 12px;
}
QPushButton#subtitleTagButton:hover {
    border: 1px solid #b980ff;
}
QPushButton#subtitleTagButton:checked {
    color: #ffffff;
    background-color: rgba(185, 128, 255, 0.28);
    border: 1px solid #b980ff;
}
QPushButton#subtitleTagBanner {
    color: #ffd78a;
    background: transparent;
    border: none;
    text-align: left;
    padding: 2px 6px;
    font-size: 12px;
}
QSplitter::handle {
    background-color: rgba(255, 255, 255, 0.15);
    width: 4px;
}
"""

IMMERSIVE_SUBTITLE_PANEL_STYLE = ""  # use build_immersive_subtitle_panel_style()


def build_immersive_subtitle_panel_style(
    opacity: float,
    side: str = "right",
    *,
    compact: bool = False,
) -> str:
    """Build translucent styles for immersive subtitle list overlay."""
    opacity = max(0.0, min(1.0, float(opacity)))
    panel_alpha = int(round(opacity * 255))
    list_alpha = int(round(opacity * 0.7 * 255))
    edge = "left" if (side or "right").lower() != "left" else "right"
    item_padding = "padding: 0px;"
    return f"""
QWidget#subtitlePanel {{
    background-color: rgba(12, 12, 12, {panel_alpha});
    border: none;
    border-{edge}: 1px solid rgba(255, 255, 255, 0.18);
}}
QWidget#subtitlePanel QLabel {{
    color: #ffffff;
    background: transparent;
}}
QListWidget#immersiveSubtitleList {{
    background-color: rgba(20, 20, 20, {list_alpha});
    color: #ffffff;
    border: none;
    border-radius: 0;
    padding: 4px;
    font-size: 13px;
    outline: none;
}}
QListWidget#immersiveSubtitleList::item {{
    {item_padding}
    border-bottom: 1px solid rgba(255, 255, 255, 0.10);
    background: transparent;
}}
QListWidget#immersiveSubtitleList::item:selected {{
    background-color: rgba(185, 128, 255, 0.48);
    color: #ffffff;
}}
QListWidget#immersiveSubtitleList::item:hover {{
    background-color: rgba(185, 128, 255, 0.24);
}}
QListWidget#unmatchedTagList {{
    background-color: rgba(20, 20, 20, {list_alpha});
    color: #ffffff;
    border: none;
    font-size: 13px;
}}
QPushButton#subtitleTagButton {{
    color: #ffffff;
    background-color: rgba(0, 0, 0, 0.35);
    border: 1px solid rgba(255, 255, 255, 0.28);
    border-radius: 4px;
    padding: 2px 8px;
    font-size: 12px;
}}
QPushButton#subtitleTagButton:checked {{
    background-color: rgba(185, 128, 255, 0.48);
    border: 1px solid #b980ff;
}}
QPushButton#subtitleTagBanner {{
    color: #ffd78a;
    background: transparent;
    border: none;
    text-align: left;
    padding: 2px 6px;
}}
QWidget#immersiveResizeHandle {{
    background-color: rgba(185, 128, 255, 0.45);
    border: none;
}}
QWidget#immersiveResizeHandle:hover {{
    background-color: rgba(185, 128, 255, 0.75);
}}
"""
