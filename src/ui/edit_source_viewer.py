"""
Source viewer for the Edit tab: preview, filmstrip timeline, in/out handles.
"""
from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QSize
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QLabel, QSizePolicy

from ..core.process_utils import build_external_tool_env, windows_creation_flags
from ..core.preview_color import PreviewColorProcessor
from .timeline_range import TimelineRangePanel
from .timeline_media import TimelineMediaLoader


class EditSourceViewer(QWidget):
    """Preview + timeline for marking shot in/out on a long take."""

    range_changed = pyqtSignal(float, float)
    playhead_changed = pyqtSignal(float)

    PREVIEW_HEIGHT = 200

    def __init__(self, parent=None):
        super().__init__(parent)
        self._source_path: str | None = None
        self._ffmpeg_path = "ffmpeg"
        self._duration = 0.0
        self._fps = 24.0
        self._base_frame = 1001
        self._syncing = False
        self._preview_settings: dict = {}
        self._display_colorspace = "sRGB - Display"
        self._media_loader = TimelineMediaLoader()
        self._preview_color = PreviewColorProcessor()
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(160)
        self._debounce.timeout.connect(self._render_current_position)
        self._setup_ui()

    def _setup_ui(self):
        self.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.preview_label = QLabel("Load a source take to edit on the timeline")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setFixedHeight(self.PREVIEW_HEIGHT)
        self.preview_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.preview_label.setScaledContents(False)
        self.preview_label.setStyleSheet(
            "background: #141414; border: 1px solid #333; border-radius: 8px; color: #666; font-size: 11px;"
        )
        layout.addWidget(self.preview_label)

        hint = QLabel(
            "I = set in at playhead · O = set out · Enter = add shot · "
            "drag blue/green handles · click to scrub"
        )
        hint.setStyleSheet("color: #555; font-size: 10px;")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.timeline_panel = TimelineRangePanel()
        self.timeline_panel.range_changed.connect(self._on_timeline_range_changed)
        self.timeline_panel.playhead_changed.connect(self._on_playhead_changed)
        self.timeline_panel.set_enabled(False)
        layout.addWidget(self.timeline_panel)

    def set_ffmpeg_path(self, ffmpeg_path: str):
        self._ffmpeg_path = (ffmpeg_path or "ffmpeg").strip().strip("\"'") or "ffmpeg"

    def set_fps(self, fps: float):
        self._fps = max(1.0, float(fps or 24.0))

    def set_base_frame(self, base_frame: int):
        self._base_frame = max(1, int(base_frame))

    def set_display_colorspace(self, colorspace: str):
        self._display_colorspace = colorspace or "sRGB - Display"

    def set_preview_settings(self, settings: dict | None):
        self._preview_settings = dict(settings or {})

    def stop_timeline_media(self):
        self._media_loader.stop()

    def get_range(self) -> tuple[float, float]:
        return self.timeline_panel.timeline.get_range()

    def get_playhead(self) -> float:
        return self.timeline_panel.timeline.get_playhead()

    def set_range(self, start: float, end: float, *, emit: bool = True):
        if self._duration <= 0:
            return
        self.timeline_panel.set_range(start, end, emit=emit)
        if emit:
            self.range_changed.emit(start, end)

    def set_playhead(self, time_sec: float, *, emit: bool = True):
        if self._duration <= 0:
            return
        self.timeline_panel.set_playhead(time_sec, emit=emit)

    def set_shot_regions(self, regions: list[tuple[float, float]]):
        self.timeline_panel.timeline.set_shot_regions(regions)

    def set_in_at_playhead(self):
        if self._duration <= 0:
            return
        playhead = self.get_playhead()
        _, end = self.get_range()
        if playhead >= end - 0.04:
            end = min(self._duration, playhead + 1.0 / self._fps)
        self.set_range(playhead, end)

    def set_out_at_playhead(self):
        if self._duration <= 0:
            return
        start, _ = self.get_range()
        playhead = self.get_playhead()
        if playhead <= start + 0.04:
            start = max(0.0, playhead - 1.0 / self._fps)
        self.set_range(start, playhead)

    def set_source_video(self, video_path: str | None, duration: float = 0.0):
        new_path = video_path if video_path and Path(video_path).exists() else None
        new_duration = max(0.0, float(duration or 0.0))
        if (
            new_path
            and new_path == self._source_path
            and abs(new_duration - self._duration) < 0.001
            and self.timeline_panel.timeline._filmstrip
        ):
            return

        self._source_path = new_path
        self._duration = new_duration
        if not self._source_path or self._duration <= 0:
            self.preview_label.setText("Load a source take to edit on the timeline")
            self.preview_label.setPixmap(QPixmap())
            self.timeline_panel.set_enabled(False)
            self.timeline_panel.set_filmstrip([])
            self.timeline_panel.set_waveform([])
            self.set_shot_regions([])
            return

        self.timeline_panel.set_duration(self._duration)
        self.timeline_panel.set_enabled(True)
        self.set_range(0.0, self._duration)
        self.set_playhead(0.0)
        self._load_timeline_media()
        self._schedule_render()

    def _load_timeline_media(self):
        if not self._source_path or self._duration <= 0:
            return

        def on_done(thumbs, waveform):
            self.timeline_panel.set_filmstrip(thumbs)
            self.timeline_panel.set_waveform(waveform)

        def on_fail(_msg: str):
            self.timeline_panel.set_filmstrip([])
            self.timeline_panel.set_waveform([])

        self._media_loader.start(
            self._source_path,
            self._duration,
            self._ffmpeg_path,
            on_done,
            on_fail,
        )

    def _on_timeline_range_changed(self, start: float, end: float):
        if self._syncing:
            return
        self._schedule_render()
        self.range_changed.emit(start, end)

    def _on_playhead_changed(self, _time: float):
        self._schedule_render()
        self.playhead_changed.emit(_time)

    def _schedule_render(self):
        self._debounce.start()

    def _render_current_position(self):
        if not self._source_path or self._duration <= 0:
            return

        preview_time = self.get_playhead()
        start, _end = self.get_range()
        frame_index = int(round((preview_time - start) * self._fps)) if self._fps > 0 else 0
        output_frame = self._base_frame + max(0, frame_index)

        temp_path = Path(tempfile.gettempdir()) / f"mc_edit_preview_{os.getpid()}.jpg"
        try:
            cmd = [
                self._ffmpeg_path,
                "-y",
                "-ss",
                f"{preview_time:.6f}",
                "-i",
                self._source_path,
                "-frames:v",
                "1",
                "-q:v",
                "2",
                "-vf",
                "scale=720:-1",
                str(temp_path),
            ]
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=12,
                env=build_external_tool_env(),
                creationflags=windows_creation_flags(),
            )
            if result.returncode != 0 or not temp_path.exists():
                self.preview_label.setText("Preview unavailable")
                self.preview_label.setPixmap(QPixmap())
                return

            display_path = temp_path
            display_cs = self._display_colorspace
            if display_cs not in {"Raw (No Conversion)", "Off", ""}:
                ocio_out = Path(tempfile.gettempdir()) / f"mc_edit_preview_ocio_{os.getpid()}.jpg"
                if self._preview_color.apply_display_transform(
                    str(temp_path),
                    str(ocio_out),
                    input_colorspace=PreviewColorProcessor.DEFAULT_INPUT,
                    display_colorspace=display_cs,
                    settings=self._preview_settings,
                ):
                    display_path = ocio_out

            pixmap = QPixmap(str(display_path))
            if pixmap.isNull():
                self.preview_label.setText("Preview unavailable")
                return
            target_w = max(1, self.preview_label.width() - 8)
            target_h = max(1, self.PREVIEW_HEIGHT - 8)
            scaled = pixmap.scaled(
                QSize(target_w, target_h),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.preview_label.setPixmap(scaled)
            self.preview_label.setText("")
            self.timeline_panel.playhead_label.setText(
                f"Playhead {self.timeline_panel.timeline._format_time(preview_time)}  |  "
                f"frame {output_frame}"
            )
        except Exception:
            self.preview_label.setText("Preview unavailable")
            self.preview_label.setPixmap(QPixmap())
        finally:
            for candidate in (
                temp_path,
                Path(tempfile.gettempdir()) / f"mc_edit_preview_ocio_{os.getpid()}.jpg",
            ):
                try:
                    candidate.unlink(missing_ok=True)
                except Exception:
                    pass

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key.Key_I:
            self.set_in_at_playhead()
            event.accept()
            return
        if key == Qt.Key.Key_O:
            self.set_out_at_playhead()
            event.accept()
            return
        super().keyPressEvent(event)
