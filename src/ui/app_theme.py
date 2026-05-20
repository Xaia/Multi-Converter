"""
Shared UI chrome for Multi-Converter — scrollbars, dialogs, and popups.
"""
from __future__ import annotations

# Slim scrollbars (vertical + horizontal) — matches main window look.
SCROLLBAR_STYLESHEET = """
    QScrollBar:vertical {
        background: transparent;
        width: 8px;
        margin: 0;
    }
    QScrollBar::handle:vertical {
        background: #404040;
        border-radius: 4px;
        min-height: 40px;
    }
    QScrollBar::handle:vertical:hover {
        background: #505050;
    }
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
        height: 0;
        border: none;
        background: none;
    }
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
        background: none;
    }

    QScrollBar:horizontal {
        background: transparent;
        height: 8px;
        margin: 0;
    }
    QScrollBar::handle:horizontal {
        background: #404040;
        border-radius: 4px;
        min-width: 40px;
    }
    QScrollBar::handle:horizontal:hover {
        background: #505050;
    }
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
        width: 0;
        border: none;
        background: none;
    }
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
        background: none;
    }
"""

SCROLL_AREA_STYLESHEET = """
    QScrollArea {
        border: none;
        background: transparent;
    }
"""

DIALOG_FORM_STYLESHEET = """
    QLabel {
        color: #cfd3db;
        font-size: 12px;
    }
    QLabel[heading="true"] {
        color: #f3f4f6;
        font-size: 16px;
        font-weight: 600;
    }
    QLabel[hint="true"] {
        color: #9ca3af;
        font-size: 11px;
    }
    QLabel[fieldLabel="true"] {
        color: #666;
        font-size: 10px;
    }
    QLineEdit, QSpinBox, QDoubleSpinBox, QPlainTextEdit {
        background: #242424;
        border: 1px solid #343434;
        border-radius: 8px;
        padding: 8px 12px;
        color: #e5e7eb;
        font-size: 13px;
        min-height: 22px;
    }
    QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {
        border-color: #4a9eff;
    }
    QComboBox {
        background: #242424;
        border: 1px solid #343434;
        border-radius: 8px;
        padding: 8px 12px;
        color: #e5e7eb;
        min-height: 22px;
    }
    QComboBox:focus {
        border-color: #4a9eff;
    }
    QComboBox QAbstractItemView {
        background: #242424;
        border: 1px solid #343434;
        selection-background-color: #343f51;
        color: #e5e7eb;
    }
    QCheckBox {
        color: #b3bac6;
        font-size: 12px;
        spacing: 8px;
    }
    QCheckBox::indicator {
        width: 16px;
        height: 16px;
        border-radius: 4px;
        border: 1px solid #404040;
        background: #242424;
    }
    QCheckBox::indicator:checked {
        background: #4a9eff;
        border-color: #4a9eff;
    }
    QPushButton {
        background: #2a2a2a;
        border: 1px solid #383838;
        border-radius: 8px;
        color: #d1d5db;
        padding: 9px 14px;
        min-height: 22px;
    }
    QPushButton:hover {
        background: #343434;
        color: #fff;
        border-color: #4a4a4a;
    }
    QPushButton[primary="true"] {
        background: #4a9eff;
        color: white;
        border: none;
        font-weight: 600;
    }
    QPushButton[primary="true"]:hover {
        background: #5aabff;
    }
    QDialogButtonBox QPushButton {
        min-width: 96px;
    }
    QFrame[separator="true"] {
        color: #333;
        max-height: 1px;
    }
"""

MESSAGE_BOX_STYLESHEET = """
    QMessageBox {
        background-color: #141414;
    }
    QMessageBox QLabel {
        color: #e0e0e0;
        font-size: 13px;
    }
    QMessageBox QPushButton {
        background: #2a2a2a;
        border: 1px solid #383838;
        border-radius: 8px;
        color: #d1d5db;
        padding: 8px 18px;
        min-width: 80px;
    }
    QMessageBox QPushButton:hover {
        background: #343434;
        color: #fff;
        border-color: #4a9eff;
    }
"""

INPUT_DIALOG_STYLESHEET = """
    QInputDialog {
        background-color: #141414;
    }
    QInputDialog QLabel {
        color: #e0e0e0;
    }
"""


def application_chrome_stylesheet() -> str:
    """Global styles applied at QApplication level (scrollbars + system dialogs)."""
    return (
        SCROLLBAR_STYLESHEET
        + SCROLL_AREA_STYLESHEET
        + MESSAGE_BOX_STYLESHEET
        + INPUT_DIALOG_STYLESHEET
    )


def scroll_area_stylesheet() -> str:
    return SCROLL_AREA_STYLESHEET + SCROLLBAR_STYLESHEET


def dialog_content_stylesheet() -> str:
    return DIALOG_FORM_STYLESHEET + SCROLLBAR_STYLESHEET + SCROLL_AREA_STYLESHEET
