"""
Timeline range widget with in/out handles, filmstrip, and waveform.
"""
from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal, QRectF
from PyQt6.QtGui import QPainter, QColor, QPen, QBrush, QFont, QPixmap
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QLabel


class TimelineRangeWidget(QWidget):
    """Dual-handle timeline with filmstrip thumbnails and audio waveform."""

    range_changed = pyqtSignal(float, float)
    playhead_changed = pyqtSignal(float)

    HANDLE_WIDTH = 10
    MIN_GAP_SECONDS = 0.04
    FILMSTRIP_HEIGHT = 46
    WAVEFORM_HEIGHT = 30

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(120)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.ArrowCursor)

        self._duration = 0.0
        self._start = 0.0
        self._end = 0.0
        self._playhead = 0.0
        self._enabled = False
        self._updating = False

        self._drag_mode: str | None = None
        self._drag_anchor_x = 0.0
        self._drag_start = 0.0
        self._drag_end = 0.0

        self._filmstrip: list[tuple[float, QPixmap]] = []
        self._waveform: list[float] = []
        self._shot_regions: list[tuple[float, float, int]] = []

    def set_enabled(self, enabled: bool):
        self._enabled = enabled
        self.setEnabled(enabled)
        if not enabled:
            self._drag_mode = None
        self.update()

    def set_filmstrip(self, frames: list[tuple[float, QPixmap]] | None):
        self._filmstrip = list(frames or [])
        self.update()

    def set_waveform(self, peaks: list[float] | None):
        self._waveform = list(peaks or [])
        self.update()

    def set_shot_regions(self, regions: list[tuple[float, float]] | None):
        """Paint saved shot spans (start_sec, end_sec) under the active in/out."""
        indexed = []
        for index, item in enumerate(regions or []):
            if len(item) >= 2:
                indexed.append((float(item[0]), float(item[1]), index))
        self._shot_regions = indexed
        self.update()

    def set_duration(self, duration: float):
        duration = max(0.0, float(duration or 0.0))
        if abs(duration - self._duration) < 1e-6:
            return
        self._duration = duration
        if duration <= 0:
            self._start = 0.0
            self._end = 0.0
            self._playhead = 0.0
        else:
            self._end = min(self._end or duration, duration)
            self._start = min(self._start, self._end)
            self._playhead = min(max(self._playhead, self._start), self._end)
        self.update()

    def set_range(self, start: float, end: float, *, emit: bool = True):
        if self._duration <= 0:
            return
        start = max(0.0, min(float(start), self._duration))
        end = max(start + self.MIN_GAP_SECONDS, min(float(end), self._duration))
        if abs(start - self._start) < 1e-6 and abs(end - self._end) < 1e-6:
            return

        self._updating = True
        self._start = start
        self._end = end
        self._playhead = min(max(self._playhead, self._start), self._end)
        self._updating = False
        self.update()
        if emit:
            self.range_changed.emit(self._start, self._end)

    def set_playhead(self, time_sec: float, *, emit: bool = True):
        if self._duration <= 0:
            return
        clamped = min(max(float(time_sec), self._start), self._end)
        if abs(clamped - self._playhead) < 1e-6:
            return
        self._playhead = clamped
        self.update()
        if emit:
            self.playhead_changed.emit(self._playhead)

    def get_range(self) -> tuple[float, float]:
        return self._start, self._end

    def get_playhead(self) -> float:
        return self._playhead

    def _content_rect(self) -> QRectF:
        margin = 8
        handle = self.HANDLE_WIDTH
        top = self.FILMSTRIP_HEIGHT + self.WAVEFORM_HEIGHT + 6
        return QRectF(
            margin + handle / 2,
            top,
            max(1.0, self.width() - 2 * margin - handle),
            22,
        )

    def _filmstrip_rect(self) -> QRectF:
        margin = 8
        return QRectF(margin, 4, max(1.0, self.width() - 2 * margin), self.FILMSTRIP_HEIGHT)

    def _waveform_rect(self) -> QRectF:
        margin = 8
        return QRectF(
            margin,
            self.FILMSTRIP_HEIGHT + 4,
            max(1.0, self.width() - 2 * margin),
            self.WAVEFORM_HEIGHT,
        )

    def _time_to_x(self, t: float, rect: QRectF | None = None) -> float:
        track = rect or self._content_rect()
        if self._duration <= 0:
            return track.left()
        ratio = min(1.0, max(0.0, t / self._duration))
        return track.left() + ratio * track.width()

    def _x_to_time(self, x: float) -> float:
        track = self._content_rect()
        if track.width() <= 0 or self._duration <= 0:
            return 0.0
        ratio = min(1.0, max(0.0, (x - track.left()) / track.width()))
        return ratio * self._duration

    def _hit_zone(self, pos_x: float, pos_y: float) -> str:
        if not self._enabled or self._duration <= 0:
            return "none"
        track = self._content_rect()
        xs = self._time_to_x(self._start, track)
        xe = self._time_to_x(self._end, track)
        xp = self._time_to_x(self._playhead, track)
        threshold = 8

        if abs(pos_x - xs) <= threshold:
            return "in"
        if abs(pos_x - xe) <= threshold:
            return "out"
        if abs(pos_x - xp) <= threshold:
            return "playhead"
        if xs < pos_x < xe and track.top() <= pos_y <= track.bottom() + 6:
            return "range"
        return "scrub"

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        fs_rect = self._filmstrip_rect()
        wf_rect = self._waveform_rect()
        track = self._content_rect()

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(20, 20, 20))
        painter.drawRoundedRect(fs_rect, 4, 4)
        painter.drawRoundedRect(wf_rect, 4, 4)

        painter.setBrush(QColor(32, 32, 32))
        painter.drawRoundedRect(track, 4, 4)

        if not self._enabled or self._duration <= 0:
            painter.setPen(QColor(100, 100, 100))
            painter.drawText(track, Qt.AlignmentFlag.AlignCenter, "No clip loaded")
            return

        # Filmstrip
        if self._filmstrip:
            slot_w = fs_rect.width() / len(self._filmstrip)
            for index, (t, pixmap) in enumerate(self._filmstrip):
                x = fs_rect.left() + index * slot_w
                target = QRectF(x + 1, fs_rect.top() + 1, max(2.0, slot_w - 2), fs_rect.height() - 2)
                scaled = pixmap.scaled(
                    int(target.width()),
                    int(target.height()),
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                painter.drawPixmap(int(target.left()), int(target.top()), scaled)
        else:
            painter.setPen(QColor(70, 70, 70))
            painter.drawText(fs_rect, Qt.AlignmentFlag.AlignCenter, "Filmstrip loading…")

        # Waveform
        if self._waveform:
            mid_y = wf_rect.center().y()
            step = wf_rect.width() / max(1, len(self._waveform) - 1)
            painter.setPen(QPen(QColor(80, 160, 255, 180), 1))
            for i, peak in enumerate(self._waveform):
                x = wf_rect.left() + i * step
                h = peak * (wf_rect.height() * 0.45)
                painter.drawLine(int(x), int(mid_y - h), int(x), int(mid_y + h))
        else:
            painter.setPen(QColor(55, 55, 55))
            painter.drawText(wf_rect, Qt.AlignmentFlag.AlignCenter, "No audio")

        xs = self._time_to_x(self._start, track)
        xe = self._time_to_x(self._end, track)
        xp = self._time_to_x(self._playhead, track)

        shot_palette = [
            QColor(245, 158, 11, 55),
            QColor(139, 92, 246, 55),
            QColor(236, 72, 153, 55),
            QColor(34, 211, 238, 55),
            QColor(132, 204, 22, 55),
        ]
        for start_t, end_t, shot_index in self._shot_regions:
            for rect in (fs_rect, wf_rect, track):
                x0 = self._time_to_x(start_t, rect)
                x1 = self._time_to_x(end_t, rect)
                region = QRectF(x0, rect.top(), max(2.0, x1 - x0), rect.height())
                color = shot_palette[shot_index % len(shot_palette)]
                painter.setBrush(color)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRect(region)

        # Highlight in/out on filmstrip + waveform
        for rect in (fs_rect, wf_rect):
            sel = QRectF(xs, rect.top(), max(2.0, xe - xs), rect.height())
            painter.setBrush(QColor(74, 158, 255, 45))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRect(sel)
            painter.setBrush(QColor(0, 0, 0, 90))
            if xs > rect.left():
                painter.drawRect(QRectF(rect.left(), rect.top(), xs - rect.left(), rect.height()))
            if xe < rect.right():
                painter.drawRect(QRectF(xe, rect.top(), rect.right() - xe, rect.height()))

        sel = QRectF(xs, track.top(), max(2.0, xe - xs), track.height())
        painter.setBrush(QColor(74, 158, 255, 90))
        painter.drawRoundedRect(sel, 3, 3)

        painter.setBrush(QColor(0, 0, 0, 110))
        if xs > track.left():
            painter.drawRect(QRectF(track.left(), track.top(), xs - track.left(), track.height()))
        if xe < track.right():
            painter.drawRect(QRectF(xe, track.top(), track.right() - xe, track.height()))

        # Playhead across all rows
        painter.setPen(QPen(QColor(255, 180, 60), 2))
        painter.drawLine(int(xp), int(fs_rect.top()), int(xp), int(track.bottom() + 2))

        handle_h = track.height() + 6
        for x, color in ((xs, QColor(74, 158, 255)), (xe, QColor(16, 185, 129))):
            handle_rect = QRectF(x - self.HANDLE_WIDTH / 2, track.top() - 3, self.HANDLE_WIDTH, handle_h)
            painter.setBrush(QBrush(color))
            painter.setPen(QPen(QColor(220, 220, 220), 1))
            painter.drawRoundedRect(handle_rect, 3, 3)

        font = QFont()
        font.setPointSize(8)
        painter.setFont(font)
        painter.setPen(QColor(140, 140, 140))
        painter.drawText(6, 10, self._format_time(0.0))
        painter.drawText(int(self.width() - 56), 10, self._format_time(self._duration))

    @staticmethod
    def _format_time(seconds: float) -> str:
        if seconds < 0:
            seconds = 0.0
        total_ms = int(round(seconds * 1000))
        ms = total_ms % 1000
        total_s = total_ms // 1000
        s = total_s % 60
        total_m = total_s // 60
        m = total_m % 60
        h = total_m // 60
        return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"

    def mousePressEvent(self, event):
        if not self._enabled or self._duration <= 0 or event.button() != Qt.MouseButton.LeftButton:
            return
        x = event.position().x()
        y = event.position().y()
        zone = self._hit_zone(x, y)
        self._drag_mode = zone
        self._drag_anchor_x = x
        self._drag_start = self._start
        self._drag_end = self._end
        if zone in {"scrub", "playhead"}:
            t = self._x_to_time(x)
            t = min(max(t, self._start), self._end)
            self.set_playhead(t)
        event.accept()

    def mouseMoveEvent(self, event):
        if not self._enabled or self._duration <= 0:
            return
        x = event.position().x()

        y = event.position().y()
        if self._drag_mode is None:
            zone = self._hit_zone(x, y)
            if zone in {"in", "out"}:
                self.setCursor(Qt.CursorShape.SizeHorCursor)
            elif zone in {"playhead", "scrub", "range"}:
                self.setCursor(Qt.CursorShape.PointingHandCursor)
            else:
                self.setCursor(Qt.CursorShape.ArrowCursor)
            return

        if not (event.buttons() & Qt.MouseButton.LeftButton):
            return

        t = self._x_to_time(x)
        min_gap = max(self.MIN_GAP_SECONDS, 1.0 / 120.0)

        if self._drag_mode == "in":
            new_start = max(0.0, min(t, self._drag_end - min_gap))
            self.set_range(new_start, self._end, emit=True)
        elif self._drag_mode == "out":
            new_end = min(self._duration, max(t, self._start + min_gap))
            self.set_range(self._start, new_end, emit=True)
        elif self._drag_mode == "range":
            dt = self._x_to_time(x) - self._x_to_time(self._drag_anchor_x)
            new_start = self._drag_start + dt
            new_end = self._drag_end + dt
            if new_start < 0:
                new_end -= new_start
                new_start = 0.0
            if new_end > self._duration:
                shift = new_end - self._duration
                new_start -= shift
                new_end = self._duration
            if new_end - new_start < min_gap:
                return
            self.set_range(new_start, new_end, emit=True)
        elif self._drag_mode in {"playhead", "scrub"}:
            t = min(max(t, self._start), self._end)
            self.set_playhead(t)
        event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_mode = None
        self.setCursor(Qt.CursorShape.ArrowCursor)
        super().mouseReleaseEvent(event)


class TimelineRangePanel(QWidget):
    """Timeline + in/out/playhead labels."""

    range_changed = pyqtSignal(float, float)
    playhead_changed = pyqtSignal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self.timeline = TimelineRangeWidget()
        self.timeline.range_changed.connect(self._on_range)
        self.timeline.playhead_changed.connect(self._on_playhead)
        layout.addWidget(self.timeline)

        labels = QWidget()
        labels.setStyleSheet("background: transparent;")
        row = QVBoxLayout(labels)
        row.setContentsMargins(4, 0, 4, 0)
        row.setSpacing(2)

        self.info_label = QLabel("In —  |  Out —  |  Duration —")
        self.info_label.setStyleSheet("color: #888; font-size: 11px;")
        row.addWidget(self.info_label)

        self.playhead_label = QLabel("Playhead —")
        self.playhead_label.setStyleSheet("color: #666; font-size: 10px;")
        row.addWidget(self.playhead_label)

        layout.addWidget(labels)

    def _on_range(self, start: float, end: float):
        self._update_labels()
        self.range_changed.emit(start, end)

    def _on_playhead(self, playhead: float):
        self._update_labels()
        self.playhead_changed.emit(playhead)

    def _update_labels(self):
        start, end = self.timeline.get_range()
        playhead = self.timeline.get_playhead()
        duration = max(0.0, end - start)
        self.info_label.setText(
            f"In {self.timeline._format_time(start)}  |  "
            f"Out {self.timeline._format_time(end)}  |  "
            f"Duration {self.timeline._format_time(duration)}"
        )
        self.playhead_label.setText(f"Playhead {self.timeline._format_time(playhead)}")

    def set_duration(self, duration: float):
        self.timeline.set_duration(duration)
        self._update_labels()

    def set_range(self, start: float, end: float, *, emit: bool = False):
        self.timeline.set_range(start, end, emit=emit)
        self._update_labels()

    def set_playhead(self, time_sec: float, *, emit: bool = False):
        self.timeline.set_playhead(time_sec, emit=emit)
        self._update_labels()

    def set_enabled(self, enabled: bool):
        self.timeline.set_enabled(enabled)
        self._update_labels()

    def set_filmstrip(self, frames: list[tuple[float, QPixmap]] | None):
        self.timeline.set_filmstrip(frames)

    def set_waveform(self, peaks: list[float] | None):
        self.timeline.set_waveform(peaks)
