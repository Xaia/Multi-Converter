"""
Resolve-style assemble page: viewer + sequence timeline (uses main file list).
"""
from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import Qt, QTimer, QSize, pyqtSignal
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QFileDialog,
    QSplitter,
    QFrame,
    QComboBox,
    QDoubleSpinBox,
    QSpinBox,
    QScrollArea,
)

from ..core.process_utils import build_external_tool_env, windows_creation_flags
from .app_theme import scroll_area_stylesheet
from .conversion_panel import ConversionPanel
from .sequence_timeline import SequenceTimelineWidget, TimelineClip


class AssembleEditor(QWidget):
    """NLE-style assembly: viewer, timeline, deliver settings."""

    clips_changed = pyqtSignal()

    BTN = """
        QPushButton {
            background: #2a2a2a; border: 1px solid #383838; border-radius: 6px;
            padding: 6px 12px; color: #bbb; font-size: 11px;
        }
        QPushButton:hover { background: #363636; color: #fff; border-color: #4a9eff; }
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._clips: list[dict] = []
        self._durations: dict[str, float] = {}
        self._ffmpeg_path = "ffmpeg"
        self._probe_duration: Callable[[str], float] | None = None
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(200)
        self._debounce.timeout.connect(self._render_preview)
        self._play_timer = QTimer(self)
        self._play_timer.timeout.connect(self._playback_tick)
        self._playing = False
        self._syncing_inspector = False
        self._setup_ui()

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        hint = QLabel(
            "Files from the list on the left · drag clips to reorder · "
            "trim a selected clip at its right edge · drag the pink OUT marker to set export length"
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #666; font-size: 11px; padding: 4px 0 8px 0;")
        root.addWidget(hint)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        center = QFrame()
        center.setStyleSheet("background: #121212;")
        center_layout = QVBoxLayout(center)
        center_layout.setContentsMargins(12, 10, 12, 10)
        center_layout.setSpacing(10)

        viewer_row = QHBoxLayout()
        viewer_row.addStretch()
        self.viewer_label = QLabel("Viewer")
        self.viewer_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.viewer_label.setFixedHeight(240)
        self.viewer_label.setMinimumWidth(480)
        self.viewer_label.setStyleSheet(
            "background: #0a0a0a; border: 1px solid #2a2a2a; border-radius: 4px; color: #555;"
        )
        viewer_row.addWidget(self.viewer_label, 1)
        viewer_row.addStretch()
        center_layout.addLayout(viewer_row)

        transport = QHBoxLayout()
        transport.setSpacing(8)
        self.timecode_label = QLabel("00:00.000")
        self.timecode_label.setStyleSheet(
            "color: #f59e0b; font-family: Consolas, monospace; font-size: 13px; font-weight: 600;"
        )
        transport.addWidget(self.timecode_label)
        transport.addStretch()
        refresh_btn = QPushButton("↻ Sync from file list")
        refresh_btn.setStyleSheet(self.BTN)
        refresh_btn.setToolTip("Reload timeline order from the main file list on the left")
        refresh_btn.clicked.connect(self.request_sync_from_drop)
        transport.addWidget(refresh_btn)
        self.prev_shot_btn = QPushButton("⏮ Shot")
        self.prev_shot_btn.setStyleSheet(self.BTN)
        self.prev_shot_btn.setToolTip("Previous shot")
        self.prev_shot_btn.clicked.connect(self._jump_prev_shot)
        transport.addWidget(self.prev_shot_btn)

        self.play_btn = QPushButton("▶ Play")
        self.play_btn.setStyleSheet(self.BTN)
        self.play_btn.setToolTip("Play / pause sequence preview")
        self.play_btn.clicked.connect(self._toggle_playback)
        transport.addWidget(self.play_btn)

        self.next_shot_btn = QPushButton("Shot ⏭")
        self.next_shot_btn.setStyleSheet(self.BTN)
        self.next_shot_btn.setToolTip("Next shot")
        self.next_shot_btn.clicked.connect(self._jump_next_shot)
        transport.addWidget(self.next_shot_btn)
        self.duration_label = QLabel("/ 00:00.000")
        self.duration_label.setStyleSheet("color: #666; font-family: Consolas, monospace; font-size: 12px;")
        transport.addWidget(self.duration_label)
        center_layout.addLayout(transport)

        timeline_header = QHBoxLayout()
        tl_title = QLabel("Timeline")
        tl_title.setStyleSheet("color: #aaa; font-size: 11px; font-weight: 600;")
        timeline_header.addWidget(tl_title)
        timeline_header.addStretch()
        for text, slot in (("Remove", self._remove_timeline_clip), ("Clear", self._clear_timeline)):
            b = QPushButton(text)
            b.setStyleSheet(self.BTN)
            b.clicked.connect(slot)
            timeline_header.addWidget(b)
        center_layout.addLayout(timeline_header)

        self.timeline_scroll = QScrollArea()
        self.timeline_scroll.setWidgetResizable(False)
        self.timeline_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.timeline_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.timeline_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.timeline_scroll.setStyleSheet(scroll_area_stylesheet())
        self.timeline_scroll.setMinimumHeight(148)

        self.sequence_timeline = SequenceTimelineWidget()
        self.sequence_timeline.setMinimumHeight(140)
        self.sequence_timeline.clips_changed.connect(self._on_timeline_changed)
        self.sequence_timeline.selection_changed.connect(self._on_timeline_select)
        self.sequence_timeline.playhead_changed.connect(self._on_playhead)
        self.sequence_timeline.clip_duration_changed.connect(self._on_clip_duration_changed)
        self.sequence_timeline.clip_delete_requested.connect(self._remove_clip_at_index)
        self.sequence_timeline.out_point_changed.connect(self._on_out_point_changed)
        self.sequence_timeline.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.timeline_scroll.setWidget(self.sequence_timeline)
        center_layout.addWidget(self.timeline_scroll, 1)

        splitter.addWidget(center)

        inspector = QFrame()
        inspector.setMinimumWidth(200)
        inspector.setMaximumWidth(260)
        inspector.setStyleSheet("background: #161616; border-left: 1px solid #2a2a2a;")
        insp_layout = QVBoxLayout(inspector)
        insp_layout.setContentsMargins(10, 10, 10, 10)
        insp_layout.setSpacing(10)

        clip_title = QLabel("Selected Clip")
        clip_title.setStyleSheet("color: #ccc; font-size: 12px; font-weight: 600;")
        insp_layout.addWidget(clip_title)

        self.clip_name_label = QLabel("—")
        self.clip_name_label.setStyleSheet("color: #888; font-size: 11px;")
        self.clip_name_label.setWordWrap(True)
        insp_layout.addWidget(self.clip_name_label)

        self.clip_duration_spin = QDoubleSpinBox()
        self.clip_duration_spin.setStyleSheet(ConversionPanel.SPINBOX_STYLE)
        self.clip_duration_spin.setDecimals(3)
        self.clip_duration_spin.setRange(0.04, 86_400.0)
        self.clip_duration_spin.setSuffix(" s")
        self.clip_duration_spin.valueChanged.connect(self._on_inspector_duration_changed)
        insp_layout.addWidget(QLabel("Duration"))
        insp_layout.addWidget(self.clip_duration_spin)

        self.default_frames_spin = QSpinBox()
        self.default_frames_spin.setStyleSheet(ConversionPanel.SPINBOX_STYLE)
        self.default_frames_spin.setRange(1, 100_000)
        self.default_frames_spin.setValue(100)
        self.default_frames_spin.setToolTip("Default length for each clip when loading from the file list")
        insp_layout.addWidget(QLabel("Default Frames / Clip"))
        insp_layout.addWidget(self.default_frames_spin)

        self.clip_frames_spin = QSpinBox()
        self.clip_frames_spin.setStyleSheet(ConversionPanel.SPINBOX_STYLE)
        self.clip_frames_spin.setRange(1, 1_000_000)
        self.clip_frames_spin.valueChanged.connect(self._on_inspector_frames_changed)
        insp_layout.addWidget(QLabel("Selected Frames"))
        insp_layout.addWidget(self.clip_frames_spin)

        self.clip_max_label = QLabel("Source max: —")
        self.clip_max_label.setStyleSheet("color: #555; font-size: 10px;")
        insp_layout.addWidget(self.clip_max_label)

        self.sequence_out_spin = QDoubleSpinBox()
        self.sequence_out_spin.setStyleSheet(ConversionPanel.SPINBOX_STYLE)
        self.sequence_out_spin.setDecimals(3)
        self.sequence_out_spin.setRange(0.04, 86_400.0)
        self.sequence_out_spin.setSuffix(" s")
        self.sequence_out_spin.setToolTip("Export ends here — drag the pink OUT marker on the ruler")
        self.sequence_out_spin.valueChanged.connect(self._on_sequence_out_spin_changed)
        insp_layout.addWidget(QLabel("Sequence Out"))
        insp_layout.addWidget(self.sequence_out_spin)

        reset_out_btn = QPushButton("Out → End of clips")
        reset_out_btn.setStyleSheet(self.BTN)
        reset_out_btn.setToolTip("Move OUT marker to the end of the last clip")
        reset_out_btn.clicked.connect(self._reset_sequence_out)
        insp_layout.addWidget(reset_out_btn)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color: #333;")
        insp_layout.addWidget(sep)

        insp_title = QLabel("Deliver")
        insp_title.setStyleSheet("color: #ccc; font-size: 12px; font-weight: 600;")
        insp_layout.addWidget(insp_title)

        self.output_edit = QLineEdit()
        self.output_edit.setPlaceholderText("Output sequence path…")
        self.output_edit.setStyleSheet(ConversionPanel.INPUT_STYLE)
        insp_layout.addWidget(self.output_edit)
        browse_out = QPushButton("Browse Output")
        browse_out.setStyleSheet(self.BTN)
        browse_out.clicked.connect(self._browse_output)
        insp_layout.addWidget(browse_out)

        self.fps_spin = QDoubleSpinBox()
        self.fps_spin.setStyleSheet(ConversionPanel.SPINBOX_STYLE)
        self.fps_spin.setRange(1, 120)
        self.fps_spin.setValue(24)
        insp_layout.addWidget(QLabel("Frame Rate"))
        insp_layout.addWidget(self.fps_spin)

        self.codec_combo = QComboBox()
        self.codec_combo.setStyleSheet(ConversionPanel.COMBO_STYLE)
        self.codec_combo.addItems(["libx264", "libx265"])
        insp_layout.addWidget(QLabel("Codec"))
        insp_layout.addWidget(self.codec_combo)

        insp_layout.addStretch()
        splitter.addWidget(inspector)

        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        root.addWidget(splitter, 1)

    sync_requested = pyqtSignal()

    def request_sync_from_drop(self):
        self.sync_requested.emit()

    def set_ffmpeg_path(self, path: str):
        self._ffmpeg_path = (path or "ffmpeg").strip().strip("\"'") or "ffmpeg"

    def set_duration_probe(self, probe: Callable[[str], float]):
        self._probe_duration = probe

    def _probe(self, path: str) -> float:
        if path in self._durations:
            return self._durations[path]
        duration = 0.0
        if self._probe_duration:
            duration = float(self._probe_duration(path) or 0)
        if duration <= 0:
            duration = 5.0
        self._durations[path] = duration
        return duration

    def get_clips(self) -> list[dict]:
        return list(self._clips)

    def _source_duration(self, path: str) -> float:
        return self._durations.get(path) or self._probe(path)

    def _effective_duration(self, clip: dict) -> float:
        if clip.get("duration") is not None:
            return max(0.04, float(clip["duration"]))
        return self._source_duration(clip["path"])

    def get_assemble_settings(self) -> dict:
        self._ensure_assemble_output_default()
        specs = self._build_export_clip_specs()
        return {
            "edit_action": "assemble",
            "assemble_clips": [c["path"] for c in self._clips],
            "assemble_clip_specs": specs,
            "assemble_output_path": self.output_edit.text().strip(),
            "assemble_fps": self.fps_spin.value(),
            "assemble_sequence_out": self.sequence_timeline.get_export_duration(),
            "edit_codec": self.codec_combo.currentText(),
        }

    def _build_export_clip_specs(self) -> list[dict]:
        """Clip durations trimmed to sequence OUT (no black past last used frame)."""
        export_end = self.sequence_timeline.get_export_duration()
        specs: list[dict] = []
        cursor = 0.0
        for clip in self._clips:
            path = clip["path"]
            dur = self._effective_duration(clip)
            source_dur = self._source_duration(path)
            if cursor >= export_end - 0.001:
                break
            remaining = export_end - cursor
            if dur > remaining:
                dur = max(0.04, remaining)
            specs.append(
                {
                    "path": path,
                    "duration": dur,
                    "source_duration": source_dur,
                }
            )
            cursor += dur
        return specs

    def validate(self) -> list[str]:
        errors = []
        if not self._clips:
            errors.append(
                "Add video files to the list on the left (or cut shots and use Send to Assemble)."
            )
        self._ensure_assemble_output_default()
        if not self.output_edit.text().strip():
            errors.append("Choose an output path for the joined sequence.")
        return errors

    @staticmethod
    def default_assemble_output_path(first_clip_path: str) -> str:
        """First clip folder + Edit + assembly.mp4."""
        if not first_clip_path:
            return ""
        parent = Path(first_clip_path).resolve().parent
        return str(parent / "Edit" / "assembly.mp4")

    def _ensure_assemble_output_default(self):
        if not self.output_edit.text().strip() and self._clips:
            self.output_edit.setText(self.default_assemble_output_path(self._clips[0]["path"]))

    def _default_clip_duration(self, source_dur: float) -> float:
        fps = max(1.0, self.fps_spin.value())
        frames = self.default_frames_spin.value()
        return min(source_dur, max(0.04, frames / fps))

    def load_from_file_list(self, paths: list[str]):
        """Build timeline from ordered paths (main drop-area list)."""
        self._clips = []
        for p in paths:
            if not p or not Path(p).exists():
                continue
            source_dur = self._probe(p)
            use_dur = self._default_clip_duration(source_dur)
            self._clips.append(
                {
                    "path": p,
                    "name": Path(p).stem,
                    "duration": use_dur,
                    "source_duration": source_dur,
                }
            )
        self._ensure_assemble_output_default()
        self._sync_timeline(preserve_selection=False)
        self.clips_changed.emit()

    def load_from_folder(self, folder: str):
        exts = {".mp4", ".mov", ".mkv", ".avi", ".mxf", ".webm", ".m4v"}
        paths = sorted(
            str(p) for p in Path(folder).iterdir() if p.suffix.lower() in exts
        )
        self.load_from_file_list(paths)

    def _sync_timeline(self, preserve_selection: bool = True):
        selected = self.sequence_timeline.get_selected_index() if preserve_selection else -1
        t_clips = []
        for index, clip in enumerate(self._clips):
            source_dur = float(clip.get("source_duration") or self._probe(clip["path"]))
            clip["source_duration"] = source_dur
            dur = min(self._effective_duration(clip), source_dur)
            clip["duration"] = dur
            t_clips.append(
                TimelineClip(
                    path=clip["path"],
                    name=clip.get("name", Path(clip["path"]).stem),
                    duration=dur,
                    source_duration=source_dur,
                    color_index=index,
                )
            )
        self.sequence_timeline.set_clips(t_clips)
        self.sequence_timeline.reset_out_to_content(emit=False)
        if 0 <= selected < len(self._clips):
            self.sequence_timeline._selected = selected
            self._update_inspector_for_clip(selected)
        self._refresh_duration_labels()
        self._sync_sequence_out_spin()
        if t_clips:
            self._debounce.start()
        else:
            self.viewer_label.setText("Add videos to the file list on the left")
            self.viewer_label.setPixmap(QPixmap())

    def _on_timeline_changed(self):
        ordered = []
        for tc in self.sequence_timeline.get_clips():
            for clip in self._clips:
                if clip["path"] == tc.path:
                    clip["duration"] = tc.duration
                    ordered.append(clip)
                    break
        if ordered:
            self._clips = ordered
        self._refresh_duration_labels()
        self.clips_changed.emit()

    def _on_clip_duration_changed(self, index: int, duration: float):
        if 0 <= index < len(self._clips):
            self._clips[index]["duration"] = duration
            self._refresh_duration_labels()
            if not self._syncing_inspector:
                self._update_inspector_for_clip(index)

    def _on_out_point_changed(self, _t: float):
        self._sync_sequence_out_spin()
        self._refresh_duration_labels()

    def _on_sequence_out_spin_changed(self, value: float):
        if self._syncing_inspector:
            return
        self.sequence_timeline.set_out_point(value)

    def _reset_sequence_out(self):
        self.sequence_timeline.reset_out_to_content()

    def _refresh_duration_labels(self):
        export_dur = self.sequence_timeline.get_export_duration()
        self.duration_label.setText(f"/ {self.sequence_timeline._format_time(export_dur)}")

    def _sync_sequence_out_spin(self):
        self._syncing_inspector = True
        export_dur = self.sequence_timeline.get_export_duration()
        content_dur = self.sequence_timeline.get_duration()
        self.sequence_out_spin.setMaximum(max(0.04, content_dur))
        self.sequence_out_spin.setValue(export_dur)
        self._syncing_inspector = False

    def _on_timeline_select(self, index: int):
        if 0 <= index < len(self._clips):
            self._update_inspector_for_clip(index)
            self._debounce.start()

    def _on_playhead(self, t: float):
        self.timecode_label.setText(self.sequence_timeline._format_time(t))
        if not self._playing:
            self._debounce.start()

    def _update_inspector_for_clip(self, index: int):
        if index < 0 or index >= len(self._clips):
            self.clip_name_label.setText("—")
            return
        clip = self._clips[index]
        self._syncing_inspector = True
        self.clip_name_label.setText(clip.get("name", Path(clip["path"]).stem))
        dur = self._effective_duration(clip)
        max_dur = float(clip.get("source_duration") or self._source_duration(clip["path"]))
        self.clip_duration_spin.setMaximum(max_dur)
        self.clip_duration_spin.setValue(dur)
        fps = max(1.0, self.fps_spin.value())
        max_frames = max(1, int(round(max_dur * fps)))
        self.clip_frames_spin.setMaximum(max_frames)
        self.clip_frames_spin.setValue(max(1, int(round(dur * fps))))
        self.clip_max_label.setText(f"Source max: {max_dur:.3f} s")
        self._syncing_inspector = False

    def _on_inspector_duration_changed(self, value: float):
        if self._syncing_inspector:
            return
        index = self.sequence_timeline.get_selected_index()
        if index < 0 or index >= len(self._clips):
            return
        clip = self._clips[index]
        max_dur = float(clip.get("source_duration") or self._source_duration(clip["path"]))
        clip["duration"] = min(max(0.04, value), max_dur)
        self._syncing_inspector = True
        fps = max(1.0, self.fps_spin.value())
        self.clip_frames_spin.setValue(max(1, int(round(clip["duration"] * fps))))
        self._syncing_inspector = False
        self.sequence_timeline.update_clip_duration(index, clip["duration"])
        self.sequence_timeline._selected = index

    def _on_inspector_frames_changed(self, frames: int):
        if self._syncing_inspector:
            return
        index = self.sequence_timeline.get_selected_index()
        if index < 0 or index >= len(self._clips):
            return
        clip = self._clips[index]
        fps = max(1.0, self.fps_spin.value())
        max_dur = float(clip.get("source_duration") or self._source_duration(clip["path"]))
        clip["duration"] = min(max_dur, max(0.04, frames / fps))
        self._syncing_inspector = True
        self.clip_duration_spin.setValue(clip["duration"])
        self._syncing_inspector = False
        self.sequence_timeline.update_clip_duration(index, clip["duration"])
        self.sequence_timeline._selected = index

    def _set_playhead(self, t: float):
        self.sequence_timeline.set_playhead(t)

    def _jump_next_shot(self):
        if not self._clips:
            return
        playhead = self.sequence_timeline.get_playhead()
        starts = self.sequence_timeline.get_clip_start_times()
        for index, start in enumerate(starts):
            end = start + self._effective_duration(self._clips[index])
            if playhead < end - 0.02:
                if index + 1 < len(self._clips):
                    self._set_playhead(starts[index + 1])
                return

    def _jump_prev_shot(self):
        if not self._clips:
            return
        playhead = self.sequence_timeline.get_playhead()
        starts = self.sequence_timeline.get_clip_start_times()
        for i in range(len(starts) - 1, -1, -1):
            if starts[i] < playhead - 0.05:
                self._set_playhead(starts[i])
                return
        self._set_playhead(0.0)

    def _toggle_playback(self):
        if self._playing:
            self._stop_playback()
        else:
            self._start_playback()

    def _start_playback(self):
        if not self._clips:
            return
        self._playing = True
        self.play_btn.setText("⏸ Pause")
        fps = max(1.0, self.fps_spin.value())
        interval = max(16, int(1000 / fps))
        self._play_timer.start(interval)
        self._playback_tick()

    def _stop_playback(self):
        self._playing = False
        self._play_timer.stop()
        self.play_btn.setText("▶ Play")

    def _playback_tick(self):
        if not self._clips:
            self._stop_playback()
            return
        fps = max(1.0, self.fps_spin.value())
        step = 1.0 / fps
        t = self.sequence_timeline.get_playhead() + step
        total = self.sequence_timeline.get_export_duration()
        if t >= total - 0.001:
            self._stop_playback()
            self._set_playhead(0.0)
            return
        self._set_playhead(t)
        self._render_preview()

    def _remove_timeline_clip(self):
        self._remove_clip_at_index(self.sequence_timeline.get_selected_index())

    def _remove_clip_at_index(self, index: int):
        if 0 <= index < len(self._clips):
            self._clips.pop(index)
            self._sync_timeline(preserve_selection=False)
            if self._clips:
                self._update_inspector_for_clip(min(index, len(self._clips) - 1))
            self.clips_changed.emit()

    def _clear_timeline(self):
        self._clips.clear()
        self._sync_timeline()
        self.clips_changed.emit()

    def _browse_output(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Sequence", "", "MP4 (*.mp4);;MOV (*.mov)"
        )
        if path:
            self.output_edit.setText(path)

    def _locate_at_playhead(self) -> tuple[str, float]:
        playhead = min(
            self.sequence_timeline.get_playhead(),
            self.sequence_timeline.get_export_duration(),
        )
        cursor = 0.0
        target_path = self._clips[0]["path"] if self._clips else ""
        local_t = 0.0
        for clip in self._clips:
            dur = self._effective_duration(clip)
            if playhead < cursor + dur - 0.001:
                target_path = clip["path"]
                local_t = max(0.0, min(playhead - cursor, dur))
                break
            cursor += dur
        return target_path, local_t

    def _render_preview(self):
        if not self._clips:
            self.viewer_label.setText("Add videos to the file list on the left")
            self.viewer_label.setPixmap(QPixmap())
            return

        target_path, local_t = self._locate_at_playhead()
        if not target_path:
            return

        temp = Path(tempfile.gettempdir()) / f"mc_asm_prev_{os.getpid()}.jpg"
        try:
            cmd = [
                self._ffmpeg_path, "-y",
                "-ss", f"{max(0.0, local_t):.6f}",
                "-i", target_path,
                "-frames:v", "1", "-q:v", "2",
                "-vf", "scale=640:-1",
                str(temp),
            ]
            result = subprocess.run(
                cmd, capture_output=True, timeout=12,
                env=build_external_tool_env(),
                creationflags=windows_creation_flags(),
            )
            if result.returncode == 0 and temp.exists():
                pix = QPixmap(str(temp))
                if not pix.isNull():
                    scaled = pix.scaled(
                        QSize(self.viewer_label.width() - 8, self.viewer_label.height() - 8),
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    self.viewer_label.setPixmap(scaled)
                    self.viewer_label.setText("")
                    return
        except Exception:
            pass
        finally:
            try:
                temp.unlink(missing_ok=True)
            except Exception:
                pass
        self.viewer_label.setText(Path(target_path).name)

    def stop_playback(self):
        self._stop_playback()
