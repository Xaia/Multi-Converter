"""
Batch shot creator dialog — auto name resolver from first/second name + count.
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSpinBox,
    QComboBox,
    QCheckBox,
    QPushButton,
    QDialogButtonBox,
    QFrame,
)

from ..core.shot_naming import preview_shot_names, resolve_shot_names
from .frameless_dialog import FramelessDialog


class ShotBatchDialog(FramelessDialog):
    """Create many shots with sequential naming (Resolve-style add shots)."""

    def __init__(self, parent=None, *, default_fps: float = 24.0, source_duration: float = 0.0):
        super().__init__(parent, title="Create Shots")
        self.setMinimumWidth(540)
        self._source_duration = max(0.0, float(source_duration))
        self._result: dict | None = None
        self._setup_ui(default_fps)

    def _setup_ui(self, default_fps: float):
        layout = self.content_layout
        layout.setSpacing(14)

        title = QLabel("Create Shots")
        title.setProperty("heading", True)
        layout.addWidget(title)

        row = QHBoxLayout()
        row.setSpacing(10)

        self.type_combo = QComboBox()
        self.type_combo.addItems(["Shot"])
        row.addWidget(self._field("Type", self.type_combo))

        arrow = QLabel("→")
        arrow.setProperty("hint", True)
        arrow.setStyleSheet("padding-top: 22px;")
        row.addWidget(arrow)

        self.prefix_check = QCheckBox("Prefix")
        self.prefix_check.setChecked(True)
        self.prefix_check.stateChanged.connect(self._update_preview)
        prefix_wrap = QVBoxLayout()
        prefix_wrap.addWidget(self.prefix_check)
        prefix_wrap.addStretch()
        row.addLayout(prefix_wrap)

        self.first_edit = QLineEdit("sh0010")
        self.first_edit.textChanged.connect(self._update_preview)
        row.addWidget(self._field("First Name", self.first_edit), 1)

        arrow2 = QLabel("→")
        arrow2.setProperty("hint", True)
        arrow2.setStyleSheet("padding-top: 22px;")
        row.addWidget(arrow2)

        self.second_edit = QLineEdit("sh0020")
        self.second_edit.textChanged.connect(self._update_preview)
        row.addWidget(self._field("Second Name", self.second_edit), 1)

        arrow3 = QLabel("→")
        arrow3.setProperty("hint", True)
        arrow3.setStyleSheet("padding-top: 22px;")
        row.addWidget(arrow3)

        self.count_spin = QSpinBox()
        self.count_spin.setRange(1, 500)
        self.count_spin.setValue(10)
        self.count_spin.valueChanged.connect(self._update_preview)
        row.addWidget(self._field("Count", self.count_spin))

        layout.addLayout(row)

        self.example_label = QLabel()
        self.example_label.setProperty("hint", True)
        self.example_label.setWordWrap(True)
        layout.addWidget(self.example_label)

        sep = QFrame()
        sep.setProperty("separator", True)
        sep.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(sep)

        timing_row = QHBoxLayout()
        timing_row.setSpacing(12)

        self.length_mode_combo = QComboBox()
        self.length_mode_combo.addItems(["Frames per shot", "Seconds per shot", "Fill source evenly"])
        self.length_mode_combo.currentIndexChanged.connect(self._on_length_mode)
        timing_row.addWidget(self._field("Length", self.length_mode_combo), 2)

        self.frames_spin = QSpinBox()
        self.frames_spin.setRange(1, 100_000)
        self.frames_spin.setValue(100)
        timing_row.addWidget(self._field("Frames", self.frames_spin), 1)

        self.seconds_spin = QSpinBox()
        self.seconds_spin.setRange(1, 86_400)
        self.seconds_spin.setValue(int(round(100 / default_fps)) or 4)
        self.seconds_spin.setVisible(False)
        timing_row.addWidget(self._field("Seconds", self.seconds_spin), 1)

        layout.addLayout(timing_row)

        self.sequence_check = QCheckBox("Place sequentially on timeline from start")
        self.sequence_check.setChecked(True)
        layout.addWidget(self.sequence_check)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok
        )
        create_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        create_btn.setText("Create Shots")
        create_btn.setProperty("primary", True)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._update_preview()

    @staticmethod
    def _field(label: str, widget) -> QWidget:
        wrap = QVBoxLayout()
        container = QWidget()
        container.setLayout(wrap)
        wrap.setContentsMargins(0, 0, 0, 0)
        wrap.setSpacing(4)
        lbl = QLabel(label)
        lbl.setProperty("fieldLabel", True)
        wrap.addWidget(lbl)
        wrap.addWidget(widget)
        return container

    def _on_length_mode(self):
        mode = self.length_mode_combo.currentIndex()
        self.frames_spin.setVisible(mode == 0)
        self.seconds_spin.setVisible(mode == 1)

    def _update_preview(self):
        text = preview_shot_names(
            self.first_edit.text(),
            self.second_edit.text(),
            self.count_spin.value(),
            use_prefix=self.prefix_check.isChecked(),
        )
        self.example_label.setText(f"Example: {text}")

    def _accept(self):
        names = resolve_shot_names(
            self.first_edit.text(),
            self.second_edit.text(),
            self.count_spin.value(),
            use_prefix=self.prefix_check.isChecked(),
        )
        mode = self.length_mode_combo.currentIndex()
        self._result = {
            "names": names,
            "sequential": self.sequence_check.isChecked(),
            "length_mode": ["frames", "seconds", "fill"][mode],
            "frames_per_shot": self.frames_spin.value(),
            "seconds_per_shot": float(self.seconds_spin.value()),
        }
        self.accept()

    def result_data(self) -> dict | None:
        return self._result
