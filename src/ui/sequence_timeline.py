"""
Resolve-style sequence timeline — clips as blocks on a video track.
"""
from __future__ import annotations

from dataclasses import dataclass

from PyQt6.QtCore import Qt, pyqtSignal, QRectF, QSize
from PyQt6.QtGui import QPainter, QColor, QPen, QBrush, QFont
from PyQt6.QtWidgets import QSizePolicy, QWidget


@dataclass
class TimelineClip:
    """One clip on the assembly timeline."""

    path: str
    name: str
    duration: float = 0.0
    source_duration: float = 0.0
    color_index: int = 0


class SequenceTimelineWidget(QWidget):
    """Multi-clip timeline with reorder, trim, playhead scrub, and sequence out."""

    clips_changed = pyqtSignal()
    selection_changed = pyqtSignal(int)
    playhead_changed = pyqtSignal(float)
    clip_duration_changed = pyqtSignal(int, float)
    clip_delete_requested = pyqtSignal(int)
    out_point_changed = pyqtSignal(float)

    TRACK_HEIGHT = 56
    RULER_HEIGHT = 22
    MIN_CLIP_WIDTH = 20
    TRIM_HANDLE_PX = 10
    REORDER_DRAG_PX = 14
    OUT_HANDLE_PX = 12
    PIXELS_PER_SECOND = 32.0
    MIN_CLIP_DURATION = 0.04
    SIDE_PAD = 8

    CLIP_COLORS = [
        QColor(74, 158, 255, 200),
        QColor(16, 185, 129, 200),
        QColor(245, 158, 11, 200),
        QColor(139, 92, 246, 200),
        QColor(236, 72, 153, 200),
        QColor(34, 211, 238, 200),
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(120)
        self.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self._clips: list[TimelineClip] = []
        self._selected = -1
        self._playhead = 0.0
        self._duration = 0.0
        self._out_point = 0.0
        self._drag_mode: str | None = None
        self._drag_index = -1
        self._drag_anchor_x = 0.0

    def set_clips(self, clips: list[TimelineClip]):
        self._clips = list(clips)
        self._rebuild_duration()
        self._clamp_out_point()
        self._playhead = min(self._playhead, self.get_export_duration())
        self._update_content_width()
        self.update()

    def update_clip_duration(self, index: int, duration: float):
        """Update one clip length without rebuilding the whole list."""
        if 0 <= index < len(self._clips):
            self._clips[index].duration = max(self.MIN_CLIP_DURATION, float(duration))
            self._rebuild_duration()
            self._clamp_out_point()
            self._playhead = min(self._playhead, self.get_export_duration())
            self._update_content_width()
            self.update()
            self.clip_duration_changed.emit(index, self._clips[index].duration)

    def get_clips(self) -> list[TimelineClip]:
        return list(self._clips)

    def get_playhead(self) -> float:
        return self._playhead

    def set_playhead(self, time_sec: float, *, emit: bool = True):
        self._playhead = max(0.0, min(float(time_sec), self.get_export_duration()))
        self.update()
        if emit:
            self.playhead_changed.emit(self._playhead)

    def get_duration(self) -> float:
        """Sum of all clip durations on the timeline."""
        return self._duration

    def get_out_point(self) -> float:
        """Sequence out — export and playback end (never beyond clip content)."""
        return self._out_point if self._out_point > 0 else self._duration

    def set_out_point(self, time_sec: float, *, emit: bool = True):
        if self._duration <= 0:
            self._out_point = 0.0
        else:
            self._out_point = max(
                self.MIN_CLIP_DURATION,
                min(float(time_sec), self._duration),
            )
        self._playhead = min(self._playhead, self.get_export_duration())
        self._update_content_width()
        self.update()
        if emit:
            self.out_point_changed.emit(self.get_out_point())

    def get_export_duration(self) -> float:
        if not self._clips:
            return 0.0
        return min(self.get_out_point(), self._duration)

    def reset_out_to_content(self, *, emit: bool = True):
        """Set out marker to the end of the last clip."""
        self._out_point = self._duration
        self._update_content_width()
        self.update()
        if emit:
            self.out_point_changed.emit(self.get_out_point())

    def get_selected_index(self) -> int:
        return self._selected

    def get_clip_start_times(self) -> list[float]:
        starts: list[float] = []
        cursor = 0.0
        for clip in self._clips:
            starts.append(cursor)
            cursor += max(self.MIN_CLIP_DURATION, clip.duration)
        return starts

    def _rebuild_duration(self):
        self._duration = sum(max(self.MIN_CLIP_DURATION, c.duration) for c in self._clips)

    def _clamp_out_point(self):
        if self._duration <= 0:
            self._out_point = 0.0
        elif self._out_point <= 0 or self._out_point > self._duration:
            self._out_point = self._duration

    def _content_width_px(self) -> int:
        span = max(self._duration, self.get_out_point())
        return int(span * self.PIXELS_PER_SECOND) + self.SIDE_PAD * 2 + 48

    def _update_content_width(self):
        w = max(200, self._content_width_px())
        self.setMinimumWidth(w)
        self.resize(w, max(self.height(), 120))

    def sizeHint(self) -> QSize:
        return QSize(self._content_width_px(), 120)

    def _track_rect(self) -> QRectF:
        """Track width follows clip content only (not the viewport)."""
        content_w = max(1.0, self._duration * self.PIXELS_PER_SECOND)
        return QRectF(
            self.SIDE_PAD,
            self.RULER_HEIGHT + 8,
            content_w,
            self.TRACK_HEIGHT,
        )

    def _time_to_x(self, t: float, track: QRectF) -> float:
        return track.left() + max(0.0, float(t)) * self.PIXELS_PER_SECOND

    def _x_to_time(self, x: float, track: QRectF, *, max_time: float | None = None) -> float:
        if track.width() <= 0:
            return 0.0
        t = (x - track.left()) / self.PIXELS_PER_SECOND
        cap = self._duration if max_time is None else max_time
        return max(0.0, min(t, cap))

    def _clip_layout(self) -> list[tuple[int, QRectF, float, float]]:
        """Per clip: index, draw rect, true end x, source max duration."""
        track = self._track_rect()
        layout: list[tuple[int, QRectF, float, float]] = []
        cursor = 0.0
        for index, clip in enumerate(self._clips):
            dur = max(self.MIN_CLIP_DURATION, clip.duration)
            x0 = self._time_to_x(cursor, track)
            x1_true = self._time_to_x(cursor + dur, track)
            draw_w = max(self.MIN_CLIP_WIDTH, x1_true - x0)
            rect = QRectF(x0, track.top(), draw_w, track.height())
            max_dur = max(
                self.MIN_CLIP_DURATION,
                clip.source_duration or dur,
            )
            layout.append((index, rect, x1_true, max_dur))
            cursor += dur
        return layout

    def _hit_zone(self, pos_x: float, pos_y: float) -> tuple[str, int]:
        track = self._track_rect()
        ruler = QRectF(track.left(), 4, track.width(), self.RULER_HEIGHT - 4)

        if ruler.contains(pos_x, pos_y):
            out_x = self._time_to_x(self.get_out_point(), track)
            if abs(pos_x - out_x) <= self.OUT_HANDLE_PX:
                return "out_point", -1
            if track.left() <= pos_x <= out_x:
                return "scrub", -1
            return "scrub", -1

        if not track.contains(pos_x, pos_y):
            return "none", -1

        for index, rect, x1_true, _ in self._clip_layout():
            if not rect.contains(pos_x, pos_y):
                continue
            if index == self._selected and pos_x >= x1_true - self.TRIM_HANDLE_PX:
                return "trim_end", index
            return "select", index
        return "scrub", -1

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(18, 18, 18))

        track = self._track_rect()
        ruler = QRectF(track.left(), 4, track.width(), self.RULER_HEIGHT - 4)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(28, 28, 28))
        painter.drawRoundedRect(ruler, 4, 4)
        painter.drawRoundedRect(track, 6, 6)

        if not self._clips:
            painter.setPen(QColor(90, 90, 90))
            painter.drawText(
                track,
                Qt.AlignmentFlag.AlignCenter,
                "Add videos via the file list on the left",
            )
            return

        export_dur = self.get_export_duration()
        painter.setPen(QColor(70, 70, 70))
        font = QFont()
        font.setPointSize(8)
        painter.setFont(font)
        if export_dur > 0:
            step = max(0.5, export_dur / 8)
            t = 0.0
            while t <= export_dur + 0.001:
                x = self._time_to_x(t, track)
                painter.drawLine(int(x), int(ruler.top()), int(x), int(ruler.bottom()))
                painter.drawText(int(x) + 2, int(ruler.center().y() + 4), self._format_time(t))
                t += step

        for index, rect, x1_true, _ in self._clip_layout():
            clip = self._clips[index]
            color = self.CLIP_COLORS[clip.color_index % len(self.CLIP_COLORS)]
            if index == self._selected:
                color = color.lighter(115)
            painter.setBrush(QBrush(color))
            painter.setPen(QPen(QColor(255, 255, 255, 50), 1))
            painter.drawRoundedRect(rect, 5, 5)
            painter.setPen(QColor(255, 255, 255, 230))
            painter.drawText(rect.adjusted(6, 0, -8, 0), Qt.AlignmentFlag.AlignVCenter, clip.name)

            if index == self._selected:
                handle = QRectF(
                    x1_true - 5,
                    rect.top() + 8,
                    5,
                    rect.height() - 16,
                )
                painter.setBrush(QColor(255, 255, 255, 200))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRoundedRect(handle, 2, 2)

        out_x = self._time_to_x(self.get_out_point(), track)
        painter.setPen(QPen(QColor(236, 72, 153), 2))
        painter.drawLine(int(out_x), int(ruler.top()), int(out_x), int(track.bottom() + 6))
        painter.setPen(QColor(236, 72, 153))
        painter.drawText(int(out_x) + 4, int(ruler.top()) + 12, "OUT")

        if self._duration > export_dur + 0.02:
            gap_x0 = self._time_to_x(export_dur, track)
            gap = QRectF(gap_x0, track.top(), self._time_to_x(self._duration, track) - gap_x0, track.height())
            painter.fillRect(gap, QColor(0, 0, 0, 80))

        px = self._time_to_x(self._playhead, track)
        painter.setPen(QPen(QColor(255, 180, 60), 2))
        painter.drawLine(int(px), int(ruler.top()), int(px), int(track.bottom() + 4))

        painter.setPen(QColor(120, 120, 120))
        painter.drawText(
            int(self.width() - 120),
            14,
            f"OUT {self._format_time(export_dur)}",
        )

    @staticmethod
    def _format_time(seconds: float) -> str:
        total_ms = int(round(max(0.0, seconds) * 1000))
        ms = total_ms % 1000
        total_s = total_ms // 1000
        s = total_s % 60
        m = (total_s // 60) % 60
        h = total_s // 3600
        if h:
            return f"{h:02d}:{m:02d}:{s:02d}"
        return f"{m:02d}:{s:02d}.{ms:03d}"

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        x, y = event.position().x(), event.position().y()
        zone, hit = self._hit_zone(x, y)
        self._drag_mode = zone
        self._drag_anchor_x = x
        track = self._track_rect()

        if zone == "out_point":
            self._drag_mode = "out_point"
        elif zone == "trim_end" and hit >= 0:
            self._selected = hit
            self._drag_index = hit
            self.selection_changed.emit(hit)
        elif zone == "select" and hit >= 0:
            self._selected = hit
            self._drag_index = hit
            self.setFocus()
            self.selection_changed.emit(hit)
        elif zone == "scrub":
            self.set_playhead(self._x_to_time(x, track, max_time=self.get_export_duration()))
        self.update()
        event.accept()

    def mouseMoveEvent(self, event):
        x, y = event.position().x(), event.position().y()
        track = self._track_rect()

        if self._drag_mode == "out_point" and (event.buttons() & Qt.MouseButton.LeftButton):
            t = self._x_to_time(x, track, max_time=self._duration)
            self.set_out_point(t)
            return

        if self._drag_mode == "scrub" and (event.buttons() & Qt.MouseButton.LeftButton):
            self.set_playhead(self._x_to_time(x, track, max_time=self.get_export_duration()))
            return

        if self._drag_mode == "trim_end" and (event.buttons() & Qt.MouseButton.LeftButton):
            if self._drag_index < 0:
                return
            clip = self._clips[self._drag_index]
            _, _, _, max_dur = next(
                item for item in self._clip_layout() if item[0] == self._drag_index
            )
            cursor = sum(
                max(self.MIN_CLIP_DURATION, c.duration)
                for c in self._clips[: self._drag_index]
            )
            new_end = self._x_to_time(x, track, max_time=cursor + max_dur)
            new_dur = max(self.MIN_CLIP_DURATION, new_end - cursor)
            clip.duration = min(new_dur, max_dur)
            self._rebuild_duration()
            self._clamp_out_point()
            self._playhead = min(self._playhead, self.get_export_duration())
            self._update_content_width()
            self.clip_duration_changed.emit(self._drag_index, clip.duration)
            self.update()
            return

        if self._drag_mode == "select" and (event.buttons() & Qt.MouseButton.LeftButton):
            if abs(x - self._drag_anchor_x) >= self.REORDER_DRAG_PX:
                self._drag_mode = "reorder"
            else:
                return

        if self._drag_mode == "reorder" and (event.buttons() & Qt.MouseButton.LeftButton):
            hit = self._hit_clip_simple(x, y)
            if hit >= 0 and hit != self._drag_index:
                clip = self._clips.pop(self._drag_index)
                self._clips.insert(hit, clip)
                self._drag_index = hit
                self._selected = hit
                self._rebuild_duration()
                self._clamp_out_point()
                self._update_content_width()
                self.clips_changed.emit()
                self.selection_changed.emit(hit)
                self.update()
            return

        zone, hit = self._hit_zone(x, y)
        if zone == "trim_end":
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        elif zone == "out_point":
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        elif hit >= 0:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def _hit_clip_simple(self, pos_x: float, pos_y: float) -> int:
        track = self._track_rect()
        if not track.contains(pos_x, pos_y):
            return -1
        for index, rect, _, _ in self._clip_layout():
            if rect.contains(pos_x, pos_y):
                return index
        return -1

    def mouseReleaseEvent(self, event):
        if self._drag_mode == "trim_end":
            self.clips_changed.emit()
        elif self._drag_mode == "out_point":
            self.out_point_changed.emit(self.get_out_point())
        self._drag_mode = None
        self.setCursor(Qt.CursorShape.ArrowCursor)
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in {Qt.Key.Key_Delete, Qt.Key.Key_Backspace}:
            if self._selected >= 0:
                self.clip_delete_requested.emit(self._selected)
                event.accept()
                return
        super().keyPressEvent(event)
