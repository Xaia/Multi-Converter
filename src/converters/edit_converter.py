"""
Edit tab conversions: cut source into shots, assemble clips in order.
"""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Callable, Optional

from .video_converter import VideoConverter


class EditConverter:
    """Cut and join operations built on VideoConverter / FFmpeg."""

    CODEC_MAP = {
        "libx264": "libx264",
        "libx265": "libx265",
        "H.264 (libx264)": "libx264",
        "H.265 (libx265)": "libx265",
    }

    def __init__(self, video_converter: VideoConverter):
        self._video = video_converter

    @property
    def ffmpeg_path(self) -> str:
        return self._video.ffmpeg_path

    def set_ffmpeg_path(self, path: str):
        self._video.ffmpeg_path = path
        self._video.ffprobe_path = (path or "ffmpeg").replace("ffmpeg", "ffprobe")

    def _resolve_codec(self, codec_label: str) -> str:
        return self.CODEC_MAP.get(codec_label, codec_label or "libx264")

    @staticmethod
    def _ensure_output_parent(output_path: str) -> str | None:
        """Create the output file's parent folder. Returns an error message on failure."""
        try:
            Path(output_path).resolve().parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return f"Could not create output folder: {exc}"
        return None

    def build_cut_command(
        self,
        input_path: str,
        output_path: str,
        start_time: float,
        duration: float,
        codec: str = "libx264",
        *,
        reencode: bool = True,
    ) -> list[str]:
        """FFmpeg command for one shot segment."""
        cmd = [self.ffmpeg_path, "-y"]
        if start_time > 0:
            cmd.extend(["-ss", f"{start_time:.6f}"])
        cmd.extend(["-i", input_path])
        if duration > 0:
            cmd.extend(["-t", f"{duration:.6f}"])
        if reencode:
            cmd.extend(["-c:v", self._resolve_codec(codec), "-preset", "medium", "-crf", "18"])
            cmd.extend(["-c:a", "aac", "-b:a", "192k"])
        else:
            cmd.extend(["-c", "copy"])
        cmd.append(output_path)
        return cmd

    def build_concat_command(
        self,
        clip_paths: list[str],
        output_path: str,
        codec: str = "libx264",
        fps: float | None = None,
        max_duration: float | None = None,
    ) -> tuple[list[str], Path]:
        """
        Build FFmpeg concat demuxer command.
        Returns (command, concat_list_path) — caller must delete list file after run.
        """
        list_file = Path(tempfile.gettempdir()) / f"mc_concat_{Path(output_path).stem}.txt"
        lines = []
        for clip in clip_paths:
            escaped = str(Path(clip).resolve()).replace("'", "'\\''")
            lines.append(f"file '{escaped}'")
        list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

        cmd = [
            self.ffmpeg_path,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_file),
            "-c:v",
            self._resolve_codec(codec),
            "-preset",
            "medium",
            "-crf",
            "18",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
        ]
        if fps and fps > 0:
            cmd.extend(["-r", str(fps)])
        if max_duration and max_duration > 0:
            cmd.extend(["-t", f"{max_duration:.6f}"])
        cmd.append(output_path)
        return cmd, list_file

    def convert(
        self,
        input_path: str,
        settings: dict,
        progress_callback: Optional[Callable[[float, str], None]] = None,
        cancel_callback: Optional[Callable[[], bool]] = None,
    ) -> dict:
        """Run one edit job (single shot cut or full assemble)."""
        action = settings.get("edit_action", "cut_shot")

        if action == "assemble":
            return self._assemble(input_path, settings, progress_callback, cancel_callback)
        return self._cut_shot(input_path, settings, progress_callback, cancel_callback)

    def _cut_shot(
        self,
        input_path: str,
        settings: dict,
        progress_callback: Optional[Callable[[float, str], None]],
        cancel_callback: Optional[Callable[[], bool]],
    ) -> dict:
        shot = settings.get("edit_shot") or {}
        start_time = float(shot.get("start_time", 0.0))
        end_time = float(shot.get("end_time", 0.0))
        duration = max(0.0, end_time - start_time)
        if duration <= 0:
            return {"success": False, "output_path": None, "error": "Shot duration is zero."}

        output_path = settings.get("edit_output_path")
        if not output_path:
            return {"success": False, "output_path": None, "error": "No output path for shot."}

        dir_error = self._ensure_output_parent(str(output_path))
        if dir_error:
            return {"success": False, "output_path": None, "error": dir_error}

        codec = settings.get("edit_codec", "libx264")
        reencode = bool(settings.get("edit_reencode", True))
        cmd = self.build_cut_command(
            input_path,
            str(output_path),
            start_time,
            duration,
            codec=codec,
            reencode=reencode,
        )
        name = shot.get("name", Path(output_path).stem)
        result = self._video._run_ffmpeg_command(
            cmd,
            duration,
            progress_callback=progress_callback,
            start_message=f"Cutting {name}…",
            cancel_callback=cancel_callback,
        )
        if result.get("success"):
            result["output_path"] = str(output_path)
        return result

    def _prepare_assemble_segments(
        self,
        clip_specs: list[dict],
        progress_callback: Optional[Callable[[float, str], None]] = None,
    ) -> tuple[list[str], list[str], str | None]:
        """
        Return (segment_paths, temp_files_to_delete, error).
        Trims clips when timeline duration is shorter than source.
        """
        segment_paths: list[str] = []
        temp_files: list[str] = []
        temp_dir = Path(tempfile.gettempdir()) / "mc_assemble_trim"
        temp_dir.mkdir(parents=True, exist_ok=True)

        for index, spec in enumerate(clip_specs):
            path = spec.get("path", "")
            if not path or not Path(path).exists():
                return [], temp_files, f"Missing clip: {Path(path).name if path else 'unknown'}"

            use_duration = float(spec.get("duration", 0) or 0)
            source_duration = float(spec.get("source_duration", 0) or 0)
            if source_duration <= 0:
                info = self._video.get_media_info(path)
                try:
                    source_duration = float(info.get("format", {}).get("duration", 0) or 0)
                except (TypeError, ValueError):
                    source_duration = 0.0
            if use_duration <= 0:
                use_duration = source_duration
            if use_duration <= 0:
                use_duration = 5.0

            needs_trim = use_duration > 0 and (
                source_duration <= 0 or use_duration < source_duration - 0.02
            )
            if needs_trim:
                if progress_callback:
                    progress_callback(0, f"Trimming {Path(path).name}…")
                temp_out = temp_dir / f"seg_{index:03d}_{Path(path).stem}.mp4"
                cmd = self.build_cut_command(
                    path,
                    str(temp_out),
                    0.0,
                    use_duration,
                    reencode=True,
                )
                trim_result = self._video._run_ffmpeg_command(
                    cmd,
                    use_duration,
                    start_message=f"Trimming {Path(path).name}",
                )
                if not trim_result.get("success"):
                    return [], temp_files, trim_result.get("error", "Trim failed")
                segment_paths.append(str(temp_out))
                temp_files.append(str(temp_out))
            else:
                segment_paths.append(path)

        return segment_paths, temp_files, None

    def _assemble(
        self,
        input_path: str,
        settings: dict,
        progress_callback: Optional[Callable[[float, str], None]],
        cancel_callback: Optional[Callable[[], bool]],
    ) -> dict:
        clip_specs = settings.get("assemble_clip_specs") or []
        if not clip_specs:
            clips = settings.get("assemble_clips") or []
            clip_specs = [{"path": p, "duration": 0.0} for p in clips]
        if not clip_specs:
            clip_specs = [{"path": input_path, "duration": 0.0}]

        output_path = settings.get("assemble_output_path")
        if not output_path:
            return {"success": False, "output_path": None, "error": "No assemble output path."}

        dir_error = self._ensure_output_parent(str(output_path))
        if dir_error:
            return {"success": False, "output_path": None, "error": dir_error}

        segment_paths, temp_files, trim_error = self._prepare_assemble_segments(
            clip_specs,
            progress_callback=progress_callback,
        )
        if trim_error:
            return {"success": False, "output_path": None, "error": trim_error}

        total_duration = sum(
            max(0.01, float(s.get("duration", 0) or 5.0)) for s in clip_specs
        )
        sequence_out = settings.get("assemble_sequence_out")
        try:
            out_cap = float(sequence_out) if sequence_out is not None else 0.0
        except (TypeError, ValueError):
            out_cap = 0.0
        if out_cap > 0:
            total_duration = min(total_duration, out_cap)
        if total_duration <= 0:
            total_duration = 60.0

        fps = settings.get("assemble_fps")
        try:
            fps_val = float(fps) if fps is not None else None
        except (TypeError, ValueError):
            fps_val = None

        codec = settings.get("edit_codec", "libx264")
        cmd, list_file = self.build_concat_command(
            segment_paths,
            str(output_path),
            codec=codec,
            fps=fps_val,
            max_duration=total_duration if out_cap > 0 else None,
        )
        try:
            result = self._video._run_ffmpeg_command(
                cmd,
                total_duration,
                progress_callback=progress_callback,
                start_message="Assembling sequence…",
                cancel_callback=cancel_callback,
            )
        finally:
            try:
                list_file.unlink(missing_ok=True)
            except Exception:
                pass
            for temp in temp_files:
                try:
                    Path(temp).unlink(missing_ok=True)
                except Exception:
                    pass

        if result.get("success"):
            result["output_path"] = str(output_path)
        return result
