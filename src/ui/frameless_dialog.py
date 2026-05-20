"""
Borderless modal dialogs with a custom title bar — matches the main app chrome.
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import (
    QDialog,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
)

from .app_theme import dialog_content_stylesheet


class DialogTitleBar(QWidget):
    """Draggable title bar with close button for frameless dialogs."""

    def __init__(self, dialog: QDialog, title: str, parent=None):
        super().__init__(parent)
        self._dialog = dialog
        self._drag_pos = None
        self._is_dragging = False
        self.setFixedHeight(44)
        self.setMouseTracking(True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 0, 8, 0)
        layout.setSpacing(0)

        self.title_label = QLabel(title)
        self.title_label.setStyleSheet(
            "color: #e8e8e8; font-size: 13px; font-weight: 600; letter-spacing: 0.3px;"
        )
        layout.addWidget(self.title_label)
        layout.addStretch()

        close_btn = QPushButton("×")
        close_btn.setStyleSheet("""
            QPushButton {
                background: transparent;
                border: none;
                color: #666;
                font-size: 18px;
                min-width: 40px;
                min-height: 40px;
            }
            QPushButton:hover {
                color: #fff;
                background: #e81123;
                border-radius: 6px;
            }
        """)
        close_btn.clicked.connect(self._dialog.reject)
        layout.addWidget(close_btn)

    def set_title(self, title: str):
        self.title_label.setText(title)

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self._dialog.windowHandle()
            if handle is not None and hasattr(handle, "startSystemMove"):
                handle.startSystemMove()
            else:
                self._is_dragging = True
                self._drag_pos = event.globalPosition().toPoint() - self._dialog.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent):
        if self._is_dragging and self._drag_pos is not None:
            if event.buttons() & Qt.MouseButton.LeftButton:
                self._dialog.move(event.globalPosition().toPoint() - self._drag_pos)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent):
        self._is_dragging = False
        self._drag_pos = None
        super().mouseReleaseEvent(event)


class FramelessDialog(QDialog):
    """
    Modal dialog without native window frame.
    Content lives inside a rounded panel; uses unified form + scrollbar styles.
    """

    def __init__(self, parent=None, *, title: str = ""):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.FramelessWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)

        self._panel = QWidget()
        self._panel.setObjectName("dialogPanel")
        self._panel.setStyleSheet("""
            QWidget#dialogPanel {
                background-color: #141414;
                border: 1px solid #2a2a2a;
                border-radius: 12px;
            }
        """)
        panel_layout = QVBoxLayout(self._panel)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        panel_layout.setSpacing(0)

        self._title_bar = DialogTitleBar(self, title)
        panel_layout.addWidget(self._title_bar)

        self._content_host = QWidget()
        self._content_host.setStyleSheet(dialog_content_stylesheet())
        self.content_layout = QVBoxLayout(self._content_host)
        self.content_layout.setContentsMargins(20, 16, 20, 18)
        self.content_layout.setSpacing(12)
        panel_layout.addWidget(self._content_host, 1)

        outer.addWidget(self._panel)

    def set_dialog_title(self, title: str):
        self.setWindowTitle(title)
        self._title_bar.set_title(title)
