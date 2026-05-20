"""
Segmented mode switcher (pill buttons) for the Edit tab.
"""
from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QWidget, QHBoxLayout, QPushButton, QButtonGroup


class EditSegmentBar(QWidget):
    """Horizontal pill selector — avoids nested QTabWidget under main tabs."""

    mode_changed = pyqtSignal(int)

    def __init__(self, labels: list[str], parent=None):
        super().__init__(parent)
        self.setObjectName("EditSegmentBar")
        self.setStyleSheet(
            "#EditSegmentBar { background: #1a1a1a; border-top: 1px solid #2a2a2a; }"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(8)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: list[QPushButton] = []

        for index, label in enumerate(labels):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setMinimumHeight(32)
            btn.setMaximumHeight(32)
            self._group.addButton(btn, index)
            self._buttons.append(btn)
            layout.addWidget(btn)

        layout.addStretch()
        self._apply_styles()
        self._group.idClicked.connect(self.mode_changed.emit)
        if self._buttons:
            self._buttons[0].setChecked(True)

    def _apply_styles(self):
        style = """
            QPushButton {
                background: #252525;
                border: 1px solid #333;
                border-radius: 10px;
                padding: 8px 22px;
                color: #777;
                font-size: 13px;
                font-weight: 500;
            }
            QPushButton:hover {
                background: #2e2e2e;
                color: #bbb;
                border-color: #444;
            }
            QPushButton:checked {
                background: #2a3544;
                border-color: #4a9eff;
                color: #f0f0f0;
            }
        """
        for btn in self._buttons:
            btn.setStyleSheet(style)

    def current_index(self) -> int:
        return self._group.checkedId()

    def set_current_index(self, index: int):
        if 0 <= index < len(self._buttons):
            self._buttons[index].setChecked(True)
            self.mode_changed.emit(index)  # programmatic switch (idClicked may not fire)
