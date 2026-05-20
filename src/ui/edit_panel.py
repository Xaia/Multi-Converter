"""
Edit tab — cut long takes into shots and assemble clips in order.
"""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal, QEvent
from PyQt6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QComboBox,
    QSpinBox,
    QDoubleSpinBox,
    QLineEdit,
    QPushButton,
    QFileDialog,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QAbstractItemView,
    QSplitter,
    QFrame,
    QMessageBox,
)

from ..core.edit_shot import EditShot, time_range_to_frames, frames_to_time_range
from .conversion_panel import ConversionPanel, SectionCard
from .edit_source_viewer import EditSourceViewer
from .shot_batch_dialog import ShotBatchDialog
from .assemble_editor import AssembleEditor


class EditPanel(QWidget):
    """Film-style editor: multi-shot cut from one take + ordered assembly."""

    VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".mxf", ".webm", ".m4v"}

    source_loaded = pyqtSignal(str, float)
    assemble_mode_requested = pyqtSignal()

    BTN_STYLE = """
        QPushButton {
            background: #2a2a2a;
            border: 1px solid #383838;
            border-radius: 8px;
            padding: 8px 14px;
            color: #ccc;
            font-size: 12px;
        }
        QPushButton:hover {
            background: #363636;
            color: #fff;
            border-color: #4a9eff;
        }
        QPushButton:disabled {
            color: #555;
            border-color: #333;
        }
    """

    PRIMARY_BTN = """
        QPushButton {
            background: #4a9eff;
            border: none;
            border-radius: 8px;
            padding: 8px 16px;
            color: white;
            font-size: 12px;
            font-weight: 600;
        }
        QPushButton:hover { background: #5aabff; }
        QPushButton:disabled { background: #404040; color: #666; }
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._source_path: str | None = None
        self._source_duration = 0.0
        self._shots: list[EditShot] = []
        self._updating_table = False
        self._syncing_spec = False
        self._setup_ui()

    def _setup_ui(self):
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 8)
        root.setSpacing(8)

        self.mode_stack = QStackedWidget()
        self.mode_stack.setStyleSheet("QStackedWidget { background: transparent; }")
        self.mode_stack.addWidget(self._build_cut_page())
        self.assemble_editor = AssembleEditor()
        self.mode_stack.addWidget(self.assemble_editor)
        self.assemble_editor.sequence_timeline.installEventFilter(self)
        root.addWidget(self.mode_stack, 1)

    def set_submode_index(self, index: int):
        """Switch Cut Shots / Assemble (controlled from main window bar)."""
        if 0 <= index < self.mode_stack.count():
            self.mode_stack.setCurrentIndex(index)

    def submode_index(self) -> int:
        return self.mode_stack.currentIndex()

    def _build_cut_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(8)

        source_card = SectionCard("Source Take", "#4a9eff")
        source_row = QWidget()
        source_row.setStyleSheet("background: transparent;")
        source_h = QHBoxLayout(source_row)
        source_h.setContentsMargins(0, 0, 0, 0)
        source_h.setSpacing(8)
        self.cut_source_edit = QLineEdit()
        self.cut_source_edit.setStyleSheet(ConversionPanel.INPUT_STYLE)
        self.cut_source_edit.setPlaceholderText("One long MP4/MOV take…")
        self.cut_source_edit.textChanged.connect(self._on_source_path_typed)
        source_h.addWidget(self.cut_source_edit, 1)
        browse_src = QPushButton("Browse")
        browse_src.setCursor(Qt.CursorShape.PointingHandCursor)
        browse_src.setStyleSheet(self.BTN_STYLE)
        browse_src.clicked.connect(self._browse_cut_source)
        source_h.addWidget(browse_src)
        source_card.add_widget(source_row)
        layout.addWidget(source_card)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        left = QFrame()
        left.setStyleSheet("background: transparent;")
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 8, 0)

        shots_card = SectionCard("Shots", "#f59e0b")
        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)

        def _tool(text: str, slot, tip: str = ""):
            btn = QPushButton(text)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(self.BTN_STYLE)
            btn.clicked.connect(slot)
            if tip:
                btn.setToolTip(tip)
            toolbar.addWidget(btn)
            return btn

        _tool("Add Shot", self._add_shot_from_range, "Add current in/out as a new shot")
        _tool("Create Shots…", self._open_shot_batch_dialog, "Auto-name resolver — batch create shots")
        _tool("Split", self._split_at_playhead, "Split at playhead")
        _tool("Remove", self._remove_selected_shots, "Remove selected shot(s)")
        toolbar.addStretch()
        shots_card.content_layout.addLayout(toolbar)

        self.shot_table = QTableWidget(0, 5)
        self.shot_table.setHorizontalHeaderLabels(
            ["#", "Shot Name", "Frames", "Length", "Duration"]
        )
        self.shot_table.setStyleSheet("""
            QTableWidget {
                background: #1a1a1a;
                border: 1px solid #333;
                border-radius: 8px;
                gridline-color: #2a2a2a;
                color: #ddd;
                font-size: 12px;
            }
            QHeaderView::section {
                background: #252525;
                color: #888;
                padding: 6px;
                border: none;
            }
        """)
        self.shot_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.shot_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.shot_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.shot_table.itemSelectionChanged.connect(self._on_shot_selection_changed)
        self.shot_table.itemChanged.connect(self._on_shot_item_changed)
        self.shot_table.installEventFilter(self)
        shots_card.add_widget(self.shot_table)
        left_layout.addWidget(shots_card)

        export_card = SectionCard("Export Shots", "#ec4899")
        self.cut_output_edit = QLineEdit()
        self.cut_output_edit.setStyleSheet(ConversionPanel.INPUT_STYLE)
        self.cut_output_edit.setPlaceholderText("Same folder as source / Edit")
        out_row = QWidget()
        out_h = QHBoxLayout(out_row)
        out_h.setContentsMargins(0, 0, 0, 0)
        out_h.addWidget(self.cut_output_edit, 1)
        out_browse = QPushButton("Browse")
        out_browse.setStyleSheet(self.BTN_STYLE)
        out_browse.clicked.connect(self._browse_cut_output)
        out_h.addWidget(out_browse)
        export_card.add_widget(out_row)

        self.cut_fps_spin = QDoubleSpinBox()
        self.cut_fps_spin.setStyleSheet(ConversionPanel.SPINBOX_STYLE)
        self.cut_fps_spin.setRange(1.0, 120.0)
        self.cut_fps_spin.setDecimals(3)
        self.cut_fps_spin.setValue(24.0)
        self.cut_fps_spin.valueChanged.connect(self._on_cut_timing_changed)
        export_card.add_row("Frame Rate", self.cut_fps_spin)

        self.cut_base_frame_spin = QSpinBox()
        self.cut_base_frame_spin.setStyleSheet(ConversionPanel.SPINBOX_STYLE)
        self.cut_base_frame_spin.setRange(1, 999_999)
        self.cut_base_frame_spin.setValue(1001)
        self.cut_base_frame_spin.valueChanged.connect(self._on_cut_timing_changed)
        export_card.add_row("First Frame #", self.cut_base_frame_spin)

        self.cut_codec_combo = QComboBox()
        self.cut_codec_combo.setStyleSheet(ConversionPanel.COMBO_STYLE)
        self.cut_codec_combo.addItems(["libx264", "libx265"])
        export_card.add_row("Codec", self.cut_codec_combo)

        self.cut_reencode_check = QPushButton("Fast cut (stream copy)")
        self.cut_reencode_check.setCheckable(True)
        self.cut_reencode_check.setChecked(False)
        self.cut_reencode_check.setStyleSheet(self.BTN_STYLE)
        self.cut_reencode_check.setToolTip(
            "Stream copy is fast but cuts on keyframes only. Uncheck for frame-accurate re-encode."
        )
        export_card.add_widget(self.cut_reencode_check)

        to_asm = QPushButton("Send Shots to Assemble →")
        to_asm.setCursor(Qt.CursorShape.PointingHandCursor)
        to_asm.setStyleSheet(self.PRIMARY_BTN)
        to_asm.clicked.connect(self._send_to_assemble)
        export_card.add_widget(to_asm)

        left_layout.addWidget(export_card)
        splitter.addWidget(left)

        right = QFrame()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)

        viewer_card = SectionCard("Timeline", "#06b6d4")
        self.source_viewer = EditSourceViewer()
        self.source_viewer.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.source_viewer.range_changed.connect(self._on_viewer_range_changed)
        viewer_card.add_widget(self.source_viewer)

        range_row = QHBoxLayout()
        range_row.setSpacing(8)
        self.cut_in_spin = QDoubleSpinBox()
        self.cut_in_spin.setStyleSheet(ConversionPanel.SPINBOX_STYLE)
        self.cut_in_spin.setDecimals(3)
        self.cut_in_spin.setSuffix(" s")
        self.cut_in_spin.setRange(0, 86400)
        self.cut_in_spin.valueChanged.connect(self._on_spin_range_changed)
        self.cut_out_spin = QDoubleSpinBox()
        self.cut_out_spin.setStyleSheet(ConversionPanel.SPINBOX_STYLE)
        self.cut_out_spin.setDecimals(3)
        self.cut_out_spin.setSuffix(" s")
        self.cut_out_spin.setRange(0, 86400)
        self.cut_out_spin.valueChanged.connect(self._on_spin_range_changed)
        range_row.addWidget(QLabel("In"))
        range_row.addWidget(self.cut_in_spin, 1)
        range_row.addWidget(QLabel("Out"))
        range_row.addWidget(self.cut_out_spin, 1)
        in_btn = QPushButton("In ← Playhead")
        in_btn.setStyleSheet(self.BTN_STYLE)
        in_btn.clicked.connect(self.source_viewer.set_in_at_playhead)
        out_btn = QPushButton("Out ← Playhead")
        out_btn.setStyleSheet(self.BTN_STYLE)
        out_btn.clicked.connect(self.source_viewer.set_out_at_playhead)
        range_row.addWidget(in_btn)
        range_row.addWidget(out_btn)
        viewer_card.content_layout.addLayout(range_row)

        spec_row = QHBoxLayout()
        spec_row.setSpacing(8)
        self.cut_spec_mode_combo = QComboBox()
        self.cut_spec_mode_combo.setStyleSheet(ConversionPanel.COMBO_STYLE)
        self.cut_spec_mode_combo.addItems([
            "Range (In / Out)",
            "Duration (seconds)",
            "Frame count",
        ])
        self.cut_spec_mode_combo.currentIndexChanged.connect(self._on_spec_mode_changed)
        spec_row.addWidget(QLabel("Mode"))
        spec_row.addWidget(self.cut_spec_mode_combo, 1)

        self.cut_length_spin = QDoubleSpinBox()
        self.cut_length_spin.setStyleSheet(ConversionPanel.SPINBOX_STYLE)
        self.cut_length_spin.setDecimals(3)
        self.cut_length_spin.setRange(0.04, 86_400.0)
        self.cut_length_spin.setValue(4.0)
        self.cut_length_spin.valueChanged.connect(self._on_length_spin_changed)
        self.cut_length_label = QLabel("Length")
        spec_row.addWidget(self.cut_length_label)
        spec_row.addWidget(self.cut_length_spin, 1)

        self.cut_frame_count_spin = QSpinBox()
        self.cut_frame_count_spin.setStyleSheet(ConversionPanel.SPINBOX_STYLE)
        self.cut_frame_count_spin.setRange(1, 1_000_000)
        self.cut_frame_count_spin.setValue(100)
        self.cut_frame_count_spin.valueChanged.connect(self._on_frame_count_spin_changed)
        self.cut_frame_count_label = QLabel("Frames")
        spec_row.addWidget(self.cut_frame_count_label)
        spec_row.addWidget(self.cut_frame_count_spin, 1)
        self.cut_frame_count_spin.setVisible(False)
        self.cut_frame_count_label.setVisible(False)
        viewer_card.content_layout.addLayout(spec_row)

        self.cut_frame_label = QLabel("Frames: —")
        self.cut_frame_label.setStyleSheet("color: #777; font-size: 11px;")
        viewer_card.add_widget(self.cut_frame_label)

        self.cut_preview_display_combo = QComboBox()
        self.cut_preview_display_combo.setStyleSheet(ConversionPanel.COMBO_STYLE)
        self.cut_preview_display_combo.addItems([
            "sRGB - Display",
            "Rec.1886 Rec.709 - Display",
            "Raw (No Conversion)",
        ])
        self.cut_preview_display_combo.currentTextChanged.connect(
            lambda: self.source_viewer._schedule_render()
        )
        viewer_card.add_row("Preview", self.cut_preview_display_combo)

        right_layout.addWidget(viewer_card, 1)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 5)
        layout.addWidget(splitter, 1)

        return page

    # --- Source / viewer ---

    def set_ffmpeg_path(self, path: str):
        self.source_viewer.set_ffmpeg_path(path)
        self.assemble_editor.set_ffmpeg_path(path)

    def set_preview_settings(self, settings: dict):
        self.source_viewer.set_preview_settings(settings)

    @staticmethod
    def default_cut_output_folder(source_path: str | None) -> str:
        """Source file directory + ``Edit`` subfolder."""
        if not source_path:
            return ""
        return str(Path(source_path).resolve().parent / "Edit")

    def _apply_default_cut_output(self, source_path: str | None = None):
        default = self.default_cut_output_folder(source_path or self._source_path)
        if default:
            self.cut_output_edit.setText(default)

    def _ensure_cut_output_default(self):
        if not self.cut_output_edit.text().strip():
            self._apply_default_cut_output()

    def get_cut_output_dir(self) -> Path:
        """Resolved output directory (applies default next to source if empty)."""
        self._ensure_cut_output_default()
        text = self.cut_output_edit.text().strip()
        if text:
            return Path(text)
        return Path(self.default_cut_output_folder(self._source_path))

    def load_source(self, path: str, duration: float = 0.0):
        self._source_path = path
        self._source_duration = duration
        self.cut_source_edit.blockSignals(True)
        self.cut_source_edit.setText(path)
        self.cut_source_edit.blockSignals(False)
        self._apply_default_cut_output(path)
        self._sync_viewer()

    def _browse_cut_source(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Source Take",
            "",
            "Video (*.mp4 *.mov *.mkv *.avi *.mxf);;All (*.*)",
        )
        if path:
            self.load_source(path)

    def _on_source_path_typed(self):
        path = self.cut_source_edit.text().strip()
        if path and Path(path).exists():
            self._source_path = path
            self._apply_default_cut_output(path)
            self.source_loaded.emit(path, 0.0)

    def _sync_viewer(self):
        fps = self.cut_fps_spin.value()
        base = self.cut_base_frame_spin.value()
        self.source_viewer.set_fps(fps)
        self.source_viewer.set_base_frame(base)
        self.source_viewer.set_display_colorspace(
            self.cut_preview_display_combo.currentText()
        )
        self.source_viewer.set_source_video(self._source_path, self._source_duration)
        self._refresh_shot_regions()
        start, end = self.source_viewer.get_range()
        self._update_range_spinboxes(start, end)

    def _on_cut_timing_changed(self):
        self.source_viewer.set_fps(self.cut_fps_spin.value())
        self.source_viewer.set_base_frame(self.cut_base_frame_spin.value())
        self._rebuild_shot_table()
        self._update_frame_label()

    def _on_viewer_range_changed(self, start: float, end: float):
        self._update_range_spinboxes(start, end)

    def _on_spin_range_changed(self):
        if self._source_duration <= 0 or self._syncing_spec:
            return
        start = self.cut_in_spin.value()
        end = self.cut_out_spin.value()
        if self.cut_spec_mode_combo.currentIndex() != 0:
            self._apply_length_to_out()
            end = self.cut_out_spin.value()
        self.source_viewer._syncing = True
        self.source_viewer.set_range(start, end, emit=False)
        self.source_viewer._syncing = False
        self._sync_spec_from_range()
        self._update_frame_label()
        self.source_viewer._schedule_render()

    def _on_spec_mode_changed(self):
        mode = self.cut_spec_mode_combo.currentIndex()
        is_range = mode == 0
        is_frames = mode == 2
        self.cut_out_spin.setEnabled(is_range)
        self.cut_length_spin.setVisible(not is_range and not is_frames)
        self.cut_length_label.setVisible(not is_range and not is_frames)
        self.cut_frame_count_spin.setVisible(is_frames)
        self.cut_frame_count_label.setVisible(is_frames)
        if not is_range:
            self._apply_length_to_out()
        else:
            self._sync_spec_from_range()

    def _on_length_spin_changed(self):
        if self.cut_spec_mode_combo.currentIndex() == 1:
            self._apply_length_to_out()

    def _on_frame_count_spin_changed(self):
        if self.cut_spec_mode_combo.currentIndex() == 2:
            self._apply_length_to_out()

    def _apply_length_to_out(self):
        if self._source_duration <= 0:
            return
        self._syncing_spec = True
        fps = self.cut_fps_spin.value()
        start = self.cut_in_spin.value()
        mode = self.cut_spec_mode_combo.currentIndex()
        if mode == 1:
            length = self.cut_length_spin.value()
        else:
            frames = self.cut_frame_count_spin.value()
            length = frames / max(1.0, fps)
            self.cut_length_spin.blockSignals(True)
            self.cut_length_spin.setValue(length)
            self.cut_length_spin.blockSignals(False)
        end = min(self._source_duration, start + max(1.0 / fps, length))
        self.cut_out_spin.blockSignals(True)
        self.cut_out_spin.setValue(end)
        self.cut_out_spin.blockSignals(False)
        self.source_viewer.set_range(start, end, emit=False)
        self._syncing_spec = False
        self._update_frame_label()
        self.source_viewer._schedule_render()

    def _sync_spec_from_range(self):
        if self._syncing_spec or self._source_duration <= 0:
            return
        fps = self.cut_fps_spin.value()
        start = self.cut_in_spin.value()
        end = self.cut_out_spin.value()
        duration = max(0.0, end - start)
        frames = max(1, int(round(duration * fps)))
        self._syncing_spec = True
        self.cut_length_spin.blockSignals(True)
        self.cut_length_spin.setValue(duration)
        self.cut_length_spin.blockSignals(False)
        self.cut_frame_count_spin.blockSignals(True)
        self.cut_frame_count_spin.setValue(frames)
        self.cut_frame_count_spin.blockSignals(False)
        self._syncing_spec = False

    def _update_range_spinboxes(self, start: float, end: float):
        self.cut_in_spin.blockSignals(True)
        self.cut_out_spin.blockSignals(True)
        self.cut_in_spin.setMaximum(max(0.0, self._source_duration))
        self.cut_out_spin.setMaximum(max(0.0, self._source_duration))
        self.cut_in_spin.setValue(start)
        self.cut_out_spin.setValue(end)
        self.cut_in_spin.blockSignals(False)
        self.cut_out_spin.blockSignals(False)
        self._sync_spec_from_range()
        self._update_frame_label()

    def _update_frame_label(self):
        fps = self.cut_fps_spin.value()
        base = self.cut_base_frame_spin.value()
        start, end = self.cut_in_spin.value(), self.cut_out_spin.value()
        sf, ef, count = time_range_to_frames(start, end, fps, base)
        self.cut_frame_label.setText(f"Frames: {sf}–{ef}  ({count} frames @ {fps:g} fps)")

    def stop_timeline_media(self):
        self.source_viewer.stop_timeline_media()

    def set_duration_probe(self, probe):
        self.assemble_editor.set_duration_probe(probe)

    def eventFilter(self, obj, event):
        if (
            event.type() == QEvent.Type.KeyPress
            and event.key() in {Qt.Key.Key_Delete, Qt.Key.Key_Backspace}
        ):
            if obj is self.shot_table and self.submode_index() == 0:
                self._remove_selected_shots()
                return True
            if (
                obj is self.assemble_editor.sequence_timeline
                and self.submode_index() == 1
            ):
                self.assemble_editor._remove_timeline_clip()
                return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        if event.key() in {Qt.Key.Key_Delete, Qt.Key.Key_Backspace}:
            if self.submode_index() == 1:
                self.assemble_editor._remove_timeline_clip()
            else:
                self._remove_selected_shots()
            event.accept()
            return
        super().keyPressEvent(event)

    # --- Shots ---

    def _current_range_shot(self) -> EditShot | None:
        if self._source_duration <= 0:
            return None
        start, end = self.cut_in_spin.value(), self.cut_out_spin.value()
        if end <= start:
            return None
        fps = self.cut_fps_spin.value()
        base = self.cut_base_frame_spin.value()
        sf, ef, _ = time_range_to_frames(start, end, fps, base)
        name = f"shot_{len(self._shots) + 1:03d}"
        return EditShot(name=name, start_time=start, end_time=end, start_frame=sf, end_frame=ef)

    def _add_shot_from_range(self):
        shot = self._current_range_shot()
        if not shot:
            QMessageBox.warning(self, "Add Shot", "Set a valid in/out range first.")
            return
        shot.name = f"shot_{len(self._shots) + 1:03d}"
        self._shots.append(shot)
        self._rebuild_shot_table()
        self._refresh_shot_regions()

    def _split_at_playhead(self):
        if self._source_duration <= 0:
            return
        playhead = self.source_viewer.get_playhead()
        start, end = self.source_viewer.get_range()
        if playhead <= start + 0.04 or playhead >= end - 0.04:
            QMessageBox.information(
                self,
                "Split",
                "Move the playhead inside the current in/out range to split.",
            )
            return
        fps = self.cut_fps_spin.value()
        base = self.cut_base_frame_spin.value()
        left_sf, left_ef, _ = time_range_to_frames(start, playhead, fps, base)
        right_sf, right_ef, _ = time_range_to_frames(playhead, end, fps, base)
        index = len(self._shots) + 1
        self._shots.append(
            EditShot(f"shot_{index:03d}a", start, playhead, left_sf, left_ef)
        )
        self._shots.append(
            EditShot(f"shot_{index:03d}b", playhead, end, right_sf, right_ef)
        )
        self._rebuild_shot_table()
        self._refresh_shot_regions()

    def _open_shot_batch_dialog(self):
        if self._source_duration <= 0:
            QMessageBox.warning(self, "Create Shots", "Load a source take first.")
            return
        dialog = ShotBatchDialog(
            self,
            default_fps=self.cut_fps_spin.value(),
            source_duration=self._source_duration,
        )
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        data = dialog.result_data()
        if not data:
            return
        self._apply_batch_shots(data)

    def _apply_batch_shots(self, data: dict):
        names = data.get("names") or []
        if not names:
            return
        fps = self.cut_fps_spin.value()
        base = self.cut_base_frame_spin.value()
        count = len(names)
        length_mode = data.get("length_mode", "frames")

        if length_mode == "fill":
            step = self._source_duration / count
            frames_per = None
        elif length_mode == "seconds":
            step = float(data.get("seconds_per_shot", 4))
            frames_per = int(round(step * fps))
        else:
            frames_per = int(data.get("frames_per_shot", 100))
            step = frames_per / fps

        self._shots.clear()
        time_cursor = 0.0
        frame_cursor = base
        for index, name in enumerate(names):
            if length_mode == "fill":
                t0 = index * step
                t1 = self._source_duration if index == count - 1 else (index + 1) * step
            else:
                t0 = time_cursor
                t1 = min(self._source_duration, t0 + step)
                time_cursor = t1
            sf, ef, _ = time_range_to_frames(t0, t1, fps, frame_cursor)
            if frames_per and length_mode != "fill":
                ef = sf + frames_per - 1
                t1 = min(self._source_duration, t0 + frames_per / fps)
            self._shots.append(
                EditShot(name=name, start_time=t0, end_time=t1, start_frame=sf, end_frame=ef)
            )
            frame_cursor = ef + 1

        self._rebuild_shot_table()
        self._refresh_shot_regions()
        if self._shots and data.get("sequential"):
            first = self._shots[0]
            self.source_viewer.set_range(first.start_time, first.end_time)
            self._update_range_spinboxes(first.start_time, first.end_time)

    def _remove_selected_shots(self):
        rows = sorted({idx.row() for idx in self.shot_table.selectedIndexes()}, reverse=True)
        for row in rows:
            if 0 <= row < len(self._shots):
                self._shots.pop(row)
        self._rebuild_shot_table()
        self._refresh_shot_regions()

    def _on_shot_selection_changed(self):
        rows = sorted({idx.row() for idx in self.shot_table.selectedIndexes()})
        if len(rows) != 1 or rows[0] >= len(self._shots):
            return
        shot = self._shots[rows[0]]
        self.source_viewer.set_range(shot.start_time, shot.end_time)
        self.source_viewer.set_playhead(shot.start_time)
        self._update_range_spinboxes(shot.start_time, shot.end_time)

    def _on_shot_item_changed(self, item: QTableWidgetItem):
        if self._updating_table:
            return
        row = item.row()
        col = item.column()
        if row < 0 or row >= len(self._shots):
            return
        shot = self._shots[row]
        if col == 1:
            shot.name = item.text().strip() or shot.name
        elif col == 2:
            text = item.text().strip()
            if "-" in text:
                parts = text.split("-", 1)
                try:
                    sf = int(parts[0].strip())
                    ef = int(parts[1].strip())
                    st, en = frames_to_time_range(
                        sf, ef, self.cut_fps_spin.value(), self.cut_base_frame_spin.value()
                    )
                    shot.start_frame, shot.end_frame = sf, ef
                    shot.start_time, shot.end_time = st, en
                    self._refresh_shot_regions()
                except ValueError:
                    pass

    def _rebuild_shot_table(self):
        self._updating_table = True
        self.shot_table.setRowCount(len(self._shots))
        fps = self.cut_fps_spin.value()
        for row, shot in enumerate(self._shots):
            self.shot_table.setItem(row, 0, QTableWidgetItem(str(row + 1)))
            name_item = QTableWidgetItem(shot.name)
            self.shot_table.setItem(row, 1, name_item)
            frames = f"{shot.start_frame}-{shot.end_frame}"
            self.shot_table.setItem(row, 2, QTableWidgetItem(frames))
            self.shot_table.setItem(row, 3, QTableWidgetItem(str(shot.frame_count)))
            dur = f"{shot.duration:.2f}s"
            self.shot_table.setItem(row, 4, QTableWidgetItem(dur))
            for col in (0, 3, 4):
                it = self.shot_table.item(row, col)
                if it:
                    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
            for col in (1, 2):
                it = self.shot_table.item(row, col)
                if it:
                    it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
        self._updating_table = False

    def _refresh_shot_regions(self):
        regions = [(s.start_time, s.end_time) for s in self._shots]
        self.source_viewer.set_shot_regions(regions)

    def _browse_cut_output(self):
        path = QFileDialog.getExistingDirectory(self, "Output Folder for Shots")
        if path:
            self.cut_output_edit.setText(path)

    def sync_from_drop_files(self, files: list[str]):
        """Use the main drop-area file list for cut source and assemble timeline."""
        videos = [
            f for f in files
            if Path(f).suffix.lower() in self.VIDEO_EXTENSIONS and Path(f).exists()
        ]
        if videos and (not self._source_path or self._source_path not in videos):
            self.load_source(videos[0], 0.0)
            self.source_loaded.emit(videos[0], 0.0)
        self.assemble_editor.load_from_file_list(videos)

    def _send_to_assemble(self):
        """Switch to assemble and load cut output folder into the timeline."""
        self.assemble_mode_requested.emit()
        folder = self.cut_output_edit.text().strip()
        if folder and Path(folder).exists():
            exts = self.VIDEO_EXTENSIONS
            paths = sorted(
                str(p) for p in Path(folder).iterdir() if p.suffix.lower() in exts
            )
            if paths:
                self.assemble_editor.load_from_file_list(paths)
            else:
                QMessageBox.information(self, "Assemble", "No video files found in the output folder.")
        else:
            QMessageBox.information(
                self,
                "Assemble",
                "Export shots first, or add videos to the file list on the left.",
            )

    # --- Job building / validation ---

    def get_workflow_mode(self) -> str:
        return "assemble" if self.submode_index() == 1 else "cut"

    def validate(self) -> list[str]:
        errors = []
        if self.get_workflow_mode() == "cut":
            if not self._source_path or not Path(self._source_path).exists():
                errors.append("Load a source take on the Cut Shots tab.")
            if not self._shots:
                errors.append("Add at least one shot to the shot list.")
            self._ensure_cut_output_default()
            out = self.cut_output_edit.text().strip()
            if not out:
                errors.append("Choose an output folder for cut shots.")
        else:
            errors.extend(self.assemble_editor.validate())
        return errors

    def build_cut_jobs(self) -> list[dict]:
        """One job dict per shot (for job queue)."""
        out_dir = self.get_cut_output_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        codec = self.cut_codec_combo.currentText()
        reencode = not self.cut_reencode_check.isChecked()
        jobs = []
        for shot in self._shots:
            ext = ".mp4"
            safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in shot.name)
            output_path = out_dir / f"{safe_name}{ext}"
            jobs.append(
                {
                    "edit_action": "cut_shot",
                    "edit_source_path": self._source_path,
                    "edit_shot": shot.to_dict(),
                    "edit_output_path": str(output_path),
                    "edit_codec": codec,
                    "edit_reencode": reencode,
                }
            )
        return jobs

    def get_assemble_settings(self) -> dict:
        return self.assemble_editor.get_assemble_settings()

    def get_settings(self) -> dict:
        """Flat settings snapshot for presets."""
        asm = self.assemble_editor.get_assemble_settings()
        return {
            "edit_workflow": self.get_workflow_mode(),
            "cut_source": self.cut_source_edit.text(),
            "cut_output": self.cut_output_edit.text(),
            "cut_fps": self.cut_fps_spin.value(),
            "cut_base_frame": self.cut_base_frame_spin.value(),
            "cut_codec": self.cut_codec_combo.currentText(),
            "shots": [s.to_dict() for s in self._shots],
            "assemble_output": asm.get("assemble_output_path", ""),
            "assemble_fps": asm.get("assemble_fps", 24),
            "assemble_codec": asm.get("edit_codec", "libx264"),
            "assemble_clips": self.assemble_editor.get_clips(),
        }
