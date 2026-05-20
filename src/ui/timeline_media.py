"""
Filmstrip thumbnails and audio waveform extraction for timeline UI.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PyQt6.QtCore import QObject, QThread, pyqtSignal
from PyQt6.QtGui import QImage, QPixmap

from ..core.process_utils import build_external_tool_env, windows_creation_flags


class TimelineMediaWorker(QObject):
    """Background worker to build filmstrip + waveform data."""

    finished = pyqtSignal(int, list, list)
    failed = pyqtSignal(int, str)

    def __init__(
        self,
        load_id: int,
        video_path: str,
        duration: float,
        ffmpeg_path: str = "ffmpeg",
        thumb_count: int = 16,
    ):
        super().__init__()
        self.load_id = load_id
        self._cancelled = False
        self.video_path = video_path
        self.duration = max(0.001, float(duration))
        self.ffmpeg_path = ffmpeg_path
        self.thumb_count = max(4, min(24, int(thumb_count)))

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            thumbs = self._extract_thumbnails()
            if self._cancelled:
                return
            waveform = self._extract_waveform()
            if self._cancelled:
                return
            self.finished.emit(self.load_id, thumbs, waveform)
        except Exception as exc:
            if not self._cancelled:
                self.failed.emit(self.load_id, str(exc))

    def _extract_thumbnails(self) -> list[tuple[float, QPixmap]]:
        results: list[tuple[float, QPixmap]] = []
        temp_dir = Path(tempfile.mkdtemp(prefix="mc_thumbs_"))
        try:
            for index in range(self.thumb_count):
                if self._cancelled:
                    break
                t = 0.0 if self.thumb_count == 1 else (self.duration * index / (self.thumb_count - 1))
                out_path = temp_dir / f"thumb_{index:03d}.jpg"
                cmd = [
                    self.ffmpeg_path,
                    "-y",
                    "-ss",
                    f"{t:.6f}",
                    "-i",
                    self.video_path,
                    "-frames:v",
                    "1",
                    "-q:v",
                    "4",
                    "-vf",
                    "scale=160:-1",
                    str(out_path),
                ]
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    timeout=15,
                    env=build_external_tool_env(),
                    creationflags=windows_creation_flags(),
                )
                if proc.returncode != 0 or not out_path.exists():
                    continue
                image = QImage(str(out_path))
                if image.isNull():
                    continue
                results.append((t, QPixmap.fromImage(image)))
        finally:
            for file in temp_dir.glob("*"):
                try:
                    file.unlink()
                except OSError:
                    pass
            try:
                temp_dir.rmdir()
            except OSError:
                pass
        return results

    def _extract_waveform(self) -> list[float]:
        """Return normalized peak envelope samples (0..1)."""
        if self._cancelled:
            return []
        target_bins = 512
        cmd = [
            self.ffmpeg_path,
            "-i",
            self.video_path,
            "-vn",
            "-ac",
            "1",
            "-ar",
            "8000",
            "-f",
            "s16le",
            "-",
        ]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            timeout=60,
            env=build_external_tool_env(),
            creationflags=windows_creation_flags(),
        )
        if proc.returncode != 0 or not proc.stdout:
            return []

        audio = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32)
        if audio.size == 0:
            return []

        audio /= max(1.0, np.max(np.abs(audio)))
        bin_size = max(1, audio.size // target_bins)
        peaks = []
        for i in range(0, audio.size, bin_size):
            if self._cancelled:
                break
            chunk = audio[i : i + bin_size]
            if chunk.size == 0:
                continue
            peaks.append(float(np.max(np.abs(chunk))))
        if not peaks:
            return []
        peak_max = max(peaks) or 1.0
        return [min(1.0, p / peak_max) for p in peaks]


class TimelineMediaLoader:
    """Owns QThread/worker lifecycle for timeline filmstrip loads."""

    def __init__(self):
        self._thread: QThread | None = None
        self._worker: TimelineMediaWorker | None = None
        self._load_id = 0

    def stop(self, wait_ms: int = 3000):
        thread = self._thread
        worker = self._worker
        if worker is not None:
            worker.cancel()
        if thread is not None and thread.isRunning():
            thread.quit()
            if not thread.wait(wait_ms):
                thread.terminate()
                thread.wait(500)
        self._thread = None
        self._worker = None

    def start(
        self,
        video_path: str,
        duration: float,
        ffmpeg_path: str,
        on_finished,
        on_failed,
        thumb_count: int = 16,
    ) -> int:
        self.stop()
        self._load_id += 1
        load_id = self._load_id

        thread = QThread()
        worker = TimelineMediaWorker(load_id, video_path, duration, ffmpeg_path, thumb_count)
        worker.moveToThread(thread)

        def _on_done(received_id: int, thumbs: list, waveform: list):
            if received_id != self._load_id:
                return
            on_finished(thumbs, waveform)

        def _on_fail(received_id: int, message: str):
            if received_id != self._load_id:
                return
            on_failed(message)

        thread.started.connect(worker.run)
        worker.finished.connect(_on_done)
        worker.failed.connect(_on_fail)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)

        def _cleanup():
            self._thread = None
            self._worker = None
            thread.deleteLater()
            worker.deleteLater()

        thread.finished.connect(_cleanup)
        self._thread = thread
        self._worker = worker
        thread.start()
        return load_id
