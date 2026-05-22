"""
Multi-Converter - Video Converter Module
"""
import subprocess
import os
import json
import time
import tempfile
from pathlib import Path
from typing import Optional, Callable
from dataclasses import dataclass

from ..core.process_utils import build_external_tool_env, windows_creation_flags
from ..core.sequence_naming import (
    build_sequence_output_pattern,
    build_sequence_stem,
    sequence_exists,
)

@dataclass
class VideoSettings:
    """Video conversion settings."""
    container: str = "mp4"
    codec: str = "libx264"
    audio_codec: str = "aac"
    quality_mode: str = "crf"
    crf: int = 23
    bitrate: int = 5000
    preset: str = "medium"
    resolution: Optional[str] = None
    fps: Optional[str] = None
    hw_accel: str = "none"
    output_path: str = ""
    suffix: str = "_converted"


class VideoConverter:
    """Video conversion using FFmpeg."""
    
    # Codec mappings
    CODECS = {
        "H.264 (libx264)": "libx264",
        "H.265 (libx265)": "libx265",
        "VP9": "libvpx-vp9",
        "AV1 (libaom)": "libaom-av1",
        "AV1 (SVT-AV1)": "libsvtav1",
    }
    
    AUDIO_CODECS = {
        "AAC": "aac",
        "Opus": "libopus",
        "MP3": "libmp3lame",
        "Copy": "copy",
        "No Audio": None,
    }
    
    CONTAINERS = {
        "MP4": "mp4",
        "WebM": "webm",
        "MKV": "mkv",
        "MOV": "mov",
        "AVI": "avi",
    }

    SEQUENCE_FORMATS = {
        "JPEG": {"ext": "jpg", "codec": "mjpeg"},
        "PNG": {"ext": "png", "codec": "png"},
        "EXR": {"ext": "exr", "codec": "exr"},
    }
    
    RESOLUTIONS = {
        "4K (3840x2160)": (3840, 2160),
        "1440p (2560x1440)": (2560, 1440),
        "1080p (1920x1080)": (1920, 1080),
        "720p (1280x720)": (1280, 720),
        "480p (854x480)": (854, 480),
    }
    
    HW_ENCODERS = {
        "None (CPU)": None,
        "NVIDIA NVENC": {
            "H.264 (libx264)": "h264_nvenc",
            "H.265 (libx265)": "hevc_nvenc",
        },
        "AMD AMF": {
            "H.264 (libx264)": "h264_amf",
            "H.265 (libx265)": "hevc_amf",
        },
        "Intel QSV": {
            "H.264 (libx264)": "h264_qsv",
            "H.265 (libx265)": "hevc_qsv",
        },
        "VAAPI": {
            "H.264 (libx264)": "h264_vaapi",
            "H.265 (libx265)": "hevc_vaapi",
        },
    }
    
    def __init__(self):
        self.ffmpeg_path = "ffmpeg"
        self.ffprobe_path = "ffprobe"

    def _get_target_resolution(self, settings: dict) -> Optional[tuple[int, int]]:
        """Resolve named or custom output resolution settings."""
        resolution = str(settings.get("resolution", "Original") or "Original").strip()
        if resolution == "Original":
            return None
        if resolution == "Custom":
            try:
                width = int(settings.get("custom_width", 0) or 0)
                height = int(settings.get("custom_height", 0) or 0)
            except Exception:
                return None
            if width > 0 and height > 0:
                return width, height
            return None
        return self.RESOLUTIONS.get(resolution)

    @staticmethod
    def _normalize_pad_color(color_value: str | None) -> str:
        """Normalize padding color into an FFmpeg-friendly hex literal."""
        text = (color_value or "").strip()
        if text.startswith("#"):
            text = text[1:]
        if len(text) == 6 and all(ch in "0123456789abcdefABCDEF" for ch in text):
            return f"0x{text.lower()}"
        return "0x000000"

    def _build_scale_filter(self, width: int, height: int, mode: str, pad_color: str = "0x000000") -> str:
        """Build the FFmpeg scale/pad/crop filter chain for video outputs."""
        scaling_mode = (mode or "Fit").strip()
        if scaling_mode == "Stretch":
            return f"scale={width}:{height}"
        if scaling_mode == "Fill/Crop":
            return (
                f"scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height}"
            )
        if scaling_mode == "No Upscale":
            return (
                f"scale=w='min({width}\\,iw)':h='min({height}\\,ih)':force_original_aspect_ratio=decrease,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={pad_color}"
            )
        return (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={pad_color}"
        )
    
    def get_media_info(self, input_path: str) -> dict:
        """Get media information using ffprobe."""
        cmd = [
            self.ffprobe_path,
            "-v", "quiet",
            "-print_format", "json",
            "-show_format",
            "-show_streams",
            input_path
        ]
        
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=True,
                env=build_external_tool_env(),
                creationflags=windows_creation_flags(),
            )
            return json.loads(result.stdout)
        except (subprocess.CalledProcessError, json.JSONDecodeError) as e:
            return {"error": str(e)}
    
    @staticmethod
    def _resolve_file_collision(output_path: Path, policy: str) -> tuple[Path | None, bool]:
        """Resolve output-file collisions based on user policy."""
        if not output_path.exists():
            return output_path, False

        if policy == "Overwrite":
            return output_path, False
        if policy == "Skip Existing":
            return None, True

        # Increment Filename
        counter = 1
        while True:
            candidate = output_path.with_name(f"{output_path.stem}_{counter:03d}{output_path.suffix}")
            if not candidate.exists():
                return candidate, False
            counter += 1

    @staticmethod
    def _resolve_sequence_prefix_collision(
        output_dir: Path,
        input_stem: str,
        ext: str,
        settings: dict,
        policy: str,
    ) -> tuple[str | None, bool, str | None]:
        """
        Resolve image-sequence collisions based on user policy.

        Returns (resolved_prefix, skip_existing, output_pattern).
        """
        prefix = build_sequence_stem(settings, input_stem)
        pattern = build_sequence_output_pattern(output_dir, input_stem, ext, settings, prefix)

        if not sequence_exists(output_dir, pattern):
            return prefix, False, pattern

        if policy == "Overwrite":
            return prefix, False, pattern
        if policy == "Skip Existing":
            return None, True, pattern

        counter = 1
        while True:
            candidate = f"{prefix}_{counter:03d}"
            candidate_pattern = build_sequence_output_pattern(
                output_dir, input_stem, ext, settings, candidate
            )
            if not sequence_exists(output_dir, candidate_pattern):
                return candidate, False, candidate_pattern
            counter += 1

    def _build_ffmpeg_input_section(
        self,
        input_path: str,
        settings: dict,
        media_info: dict | None = None,
    ) -> tuple[list[str], dict, str | None]:
        """Build ``-ss``, ``-i``, ``-t`` for optional clip trimming. Returns (args, clip, error)."""
        if media_info is None:
            media_info = self.get_media_info(input_path)

        clip = settings.get("_sequence_clip")
        if clip is None:
            clip = self.resolve_sequence_clip(settings, media_info)

        range_mode = settings.get("sequence_range_mode", "Full Clip")
        if range_mode != "Full Clip" and not clip.get("valid"):
            if range_mode == "Frame Range":
                return [], clip, "Clip frame range is invalid (End Frame must be >= Start Frame)."
            return [], clip, "Clip time range is invalid (End Time must be greater than Start Time)."

        segment: list[str] = []
        start_time = float(clip.get("start_time", 0.0))
        duration = float(clip.get("duration", 0.0))
        if start_time > 0:
            segment.extend(["-ss", f"{start_time:.6f}"])
        segment.extend(["-i", input_path])
        if range_mode != "Full Clip" and duration > 0:
            segment.extend(["-t", f"{duration:.6f}"])
        return segment, clip, None

    def build_ffmpeg_command(
        self,
        input_path: str,
        output_path: str,
        settings: dict,
        media_info: dict | None = None,
    ) -> list:
        """Build FFmpeg command from settings."""
        input_args, _clip, clip_error = self._build_ffmpeg_input_section(input_path, settings, media_info)
        if clip_error:
            raise ValueError(clip_error)

        cmd = [self.ffmpeg_path, "-y", *input_args]

        if settings.get("output_mode") == "Audio Only (MP3)":
            cmd.extend(["-vn", "-c:a", self.AUDIO_CODECS["MP3"]])

            try:
                bitrate_kbps = int(settings.get("audio_bitrate_kbps", 192))
            except Exception:
                bitrate_kbps = 192
            bitrate_kbps = max(32, min(1024, bitrate_kbps))
            cmd.extend(["-b:a", f"{bitrate_kbps}k"])

            sample_rate = settings.get("audio_sample_rate", "Original")
            if sample_rate and sample_rate != "Original":
                cmd.extend(["-ar", str(sample_rate)])

            channels = settings.get("audio_channels", "Original")
            if channels and channels != "Original":
                channel_count = "".join(ch for ch in str(channels).split()[0] if ch.isdigit())
                if channel_count:
                    cmd.extend(["-ac", channel_count])

            if settings.get("audio_loudnorm"):
                cmd.extend(["-af", "loudnorm=I=-16:TP=-1.5:LRA=11"])

            metadata_policy = settings.get("metadata_policy", "Preserve")
            if metadata_policy == "Strip":
                cmd.extend(["-map_metadata", "-1", "-map_chapters", "-1"])
            else:
                cmd.extend(["-map_metadata", "0"])

            cmd.append(output_path)
            return cmd
        
        # Get codec
        codec_name = settings.get("codec", "H.264 (libx264)")
        codec = self.CODECS.get(codec_name, "libx264")
        
        # Check for hardware encoder
        hw_accel = settings.get("hw_accel", "None (CPU)")
        if hw_accel != "None (CPU)" and hw_accel in self.HW_ENCODERS:
            hw_encoders = self.HW_ENCODERS[hw_accel]
            if hw_encoders and codec_name in hw_encoders:
                codec = hw_encoders[codec_name]
                # Note: We don't use -hwaccel cuda for decoding because it can cause
                # green/corrupt frames when pixel formats don't match. CPU decode + GPU encode
                # is still very fast and much more reliable.
                if "vaapi" in codec:
                    cmd.insert(1, "-hwaccel")
                    cmd.insert(2, "vaapi")
                    cmd.insert(3, "-hwaccel_device")
                    cmd.insert(4, "/dev/dri/renderD128")
                    cmd.insert(5, "-hwaccel_output_format")
                    cmd.insert(6, "vaapi")
        
        # Video codec
        cmd.extend(["-c:v", codec])
        
        # Detect if using hardware encoder
        is_nvenc = "nvenc" in codec
        is_amf = "amf" in codec
        is_qsv = "qsv" in codec
        is_vaapi = "vaapi" in codec
        is_hw_encoder = is_nvenc or is_amf or is_qsv or is_vaapi
        
        # Quality settings
        quality_mode = settings.get("quality_mode", "CRF (Constant Quality)")
        crf = settings.get("crf", 23)
        bitrate = settings.get("bitrate", 5000)
        preset = settings.get("preset", "medium")
        pass_number = int(settings.get("_two_pass_number", 0) or 0)
        passlogfile = settings.get("_two_pass_logfile", "")
        
        if is_nvenc:
            # NVENC specific settings
            # Use CQ mode (constant quality) - similar to CRF
            if "CRF" in quality_mode:
                cmd.extend(["-rc", "vbr", "-cq", str(crf)])
            else:
                cmd.extend(["-rc", "cbr", "-b:v", f"{bitrate}k"])
            
            # NVENC presets: p1 (fastest) to p7 (slowest/best quality)
            nvenc_preset_map = {
                "ultrafast": "p1", "superfast": "p2", "veryfast": "p3",
                "faster": "p4", "fast": "p5", "medium": "p5",
                "slow": "p6", "slower": "p7", "veryslow": "p7"
            }
            cmd.extend(["-preset", nvenc_preset_map.get(preset, "p5")])
            # Tune for high quality
            cmd.extend(["-tune", "hq"])
            cmd.extend(["-rc-lookahead", "32"])
            
        elif is_amf:
            # AMD AMF settings
            if "CRF" in quality_mode:
                cmd.extend(["-rc", "vbr_latency", "-qp_i", str(crf), "-qp_p", str(crf)])
            else:
                cmd.extend(["-rc", "cbr", "-b:v", f"{bitrate}k"])
            cmd.extend(["-quality", "quality"])
            
        elif is_qsv:
            # Intel QSV settings
            if "CRF" in quality_mode:
                cmd.extend(["-global_quality", str(crf)])
            else:
                cmd.extend(["-b:v", f"{bitrate}k"])
            qsv_preset_map = {
                "ultrafast": "veryfast", "superfast": "veryfast", "veryfast": "veryfast",
                "faster": "faster", "fast": "fast", "medium": "medium",
                "slow": "slow", "slower": "slower", "veryslow": "veryslow"
            }
            cmd.extend(["-preset", qsv_preset_map.get(preset, "medium")])
            
        elif is_vaapi:
            # VAAPI settings (quality through bitrate mainly)
            if "CRF" in quality_mode:
                # VAAPI uses qp for quality
                cmd.extend(["-qp", str(crf)])
            else:
                cmd.extend(["-b:v", f"{bitrate}k"])
            
        elif "CRF" in quality_mode:
            # Software encoders
            if codec in ["libx264", "libx265"]:
                cmd.extend(["-crf", str(crf)])
            elif codec == "libvpx-vp9":
                cmd.extend(["-crf", str(crf), "-b:v", "0"])
            elif codec in ["libaom-av1", "libsvtav1"]:
                cmd.extend(["-crf", str(crf)])
        else:
            cmd.extend(["-b:v", f"{bitrate}k"])

        if "Two-Pass" in quality_mode:
            if is_hw_encoder:
                raise ValueError("Two-Pass encoding is not supported with hardware encoders.")
            if pass_number not in {1, 2}:
                raise ValueError("Two-Pass encoding requires an explicit pass number.")
            cmd.extend(["-pass", str(pass_number)])
            if passlogfile:
                cmd.extend(["-passlogfile", passlogfile])
        
        # Software encoder presets
        if not is_hw_encoder:
            if codec in ["libx264", "libx265"]:
                cmd.extend(["-preset", preset])
                cmd.extend(["-threads", "0"])  # Auto-detect threads
            elif codec == "libsvtav1":
                # SVT-AV1 uses different preset numbering
                svt_preset_map = {"ultrafast": "12", "veryfast": "10", "fast": "8", "medium": "6", "slow": "4", "veryslow": "2"}
                cmd.extend(["-preset", svt_preset_map.get(preset, "6")])
            elif codec == "libvpx-vp9":
                # VP9: Enable row-based multithreading for speed
                cmd.extend(["-row-mt", "1", "-threads", "0"])
        
        # Resolution
        target_resolution = self._get_target_resolution(settings)
        if target_resolution:
            width, height = target_resolution
            scaling_mode = settings.get("scaling_mode", "Fit")
            if is_vaapi:
                cmd.extend(["-vf", f"scale_vaapi={width}:{height}"])
            else:
                pad_color = self._normalize_pad_color(settings.get("pad_color"))
                cmd.extend(["-vf", self._build_scale_filter(width, height, scaling_mode, pad_color)])
        
        # Frame rate
        fps = settings.get("fps", "Original")
        if fps != "Original":
            cmd.extend(["-r", fps])
        
        # Audio codec
        audio_codec_name = settings.get("audio_codec", "AAC")
        audio_codec = self.AUDIO_CODECS.get(audio_codec_name)
        
        if pass_number == 1 and "Two-Pass" in quality_mode:
            cmd.extend(["-an"])
        elif audio_codec is None:
            cmd.extend(["-an"])  # No audio
        else:
            cmd.extend(["-c:a", audio_codec])
            if audio_codec != "copy":
                try:
                    bitrate_kbps = int(settings.get("audio_bitrate_kbps", 192))
                except Exception:
                    bitrate_kbps = 192
                bitrate_kbps = max(32, min(1024, bitrate_kbps))
                cmd.extend(["-b:a", f"{bitrate_kbps}k"])

                sample_rate = settings.get("audio_sample_rate", "Original")
                if sample_rate and sample_rate != "Original":
                    cmd.extend(["-ar", str(sample_rate)])

                channels = settings.get("audio_channels", "Original")
                if channels and channels != "Original":
                    channel_count = "".join(ch for ch in str(channels).split()[0] if ch.isdigit())
                    if channel_count:
                        cmd.extend(["-ac", channel_count])

                if settings.get("audio_loudnorm"):
                    cmd.extend(["-af", "loudnorm=I=-16:TP=-1.5:LRA=11"])

        metadata_policy = settings.get("metadata_policy", "Preserve")
        if metadata_policy == "Strip":
            cmd.extend(["-map_metadata", "-1", "-map_chapters", "-1"])
        else:
            cmd.extend(["-map_metadata", "0"])
        
        # Container-specific options
        container = settings.get("container", "MP4").lower()
        if pass_number != 1 and container == "mp4":
            cmd.extend(["-movflags", "+faststart"])
        
        # Output
        if pass_number == 1 and "Two-Pass" in quality_mode:
            cmd.extend(["-f", "null", os.devnull])
        else:
            cmd.append(output_path)
        
        return cmd

    def build_sequence_command(
        self,
        input_path: str,
        output_pattern: str,
        settings: dict,
        clip: Optional[dict] = None,
    ) -> list:
        """Build FFmpeg command for video-to-image-sequence extraction."""
        cmd = [self.ffmpeg_path, "-y"]

        if clip is None:
            clip = settings.get("_sequence_clip") or {
                "start_time": 0.0,
                "duration": 0.0,
                "frame_count": int(settings.get("_sequence_frame_limit", 0) or 0),
                "start_number": int(
                    settings.get(
                        "sequence_start_frame",
                        settings.get("sequence_start_number", 1001),
                    )
                ),
                "output_fps": self._resolve_output_fps(settings, {}),
                "valid": True,
            }

        start_time = float(clip.get("start_time", 0.0))
        duration = float(clip.get("duration", 0.0))
        frame_count = int(clip.get("frame_count", 0) or 0)
        start_number = int(clip.get("start_number", 1001))

        if start_time > 0:
            cmd.extend(["-ss", f"{start_time:.6f}"])
        cmd.extend(["-i", input_path])
        if duration > 0:
            cmd.extend(["-t", f"{duration:.6f}"])

        filters = []

        target_resolution = self._get_target_resolution(settings)
        if target_resolution:
            width, height = target_resolution
            pad_color = self._normalize_pad_color(settings.get("pad_color"))
            filters.append(self._build_scale_filter(width, height, settings.get("scaling_mode", "Fit"), pad_color))

        output_fps = float(clip.get("output_fps", 0.0) or 0.0)
        selected_fps = settings.get("fps", "Original")
        fps_filter_value = None
        if selected_fps != "Original":
            fps_filter_value = selected_fps
        elif output_fps > 0:
            fps_filter_value = f"{output_fps:g}"

        # Use fps filter for CFR output — avoids FFmpeg error when -r is combined with -vsync 0.
        use_native_frame_timing = selected_fps == "Original"
        if fps_filter_value and not use_native_frame_timing:
            filters.append(f"fps={fps_filter_value}")

        if filters:
            cmd.extend(["-vf", ",".join(filters)])

        sequence_format = settings.get("sequence_format", "PNG")
        format_info = self.SEQUENCE_FORMATS.get(sequence_format, self.SEQUENCE_FORMATS["PNG"])

        cmd.extend(["-start_number", str(start_number), "-an", "-c:v", format_info["codec"]])
        if use_native_frame_timing:
            cmd.extend(["-fps_mode", "passthrough"])
        if frame_count > 0:
            cmd.extend(["-frames:v", str(frame_count)])

        if sequence_format == "JPEG":
            # FFmpeg JPEG quality scale: lower is better.
            cmd.extend(["-q:v", "2"])
        elif sequence_format == "EXR":
            cmd.extend(["-pix_fmt", "gbrpf32le"])
            colorspace = settings.get("sequence_colorspace", "ACEScg").replace(" (No Conversion)", "")
            if colorspace and not colorspace.startswith("Raw"):
                cmd.extend(["-metadata", f"oiio:ColorSpace={colorspace}"])

        cmd.append(output_pattern)
        return cmd

    @staticmethod
    def _parse_rate(value: str) -> float:
        """Parse a float or rational fps value from ffprobe."""
        if not value:
            return 0.0
        try:
            if "/" in value:
                num, den = value.split("/", 1)
                den_v = float(den)
                if den_v == 0:
                    return 0.0
                return float(num) / den_v
            return float(value)
        except Exception:
            return 0.0

    def _resolve_output_fps(self, settings: dict, media_info: dict) -> float:
        """Resolve sequence output fps from settings/source metadata."""
        selected_fps = settings.get("fps", "Original")
        if selected_fps != "Original":
            try:
                fps_value = float(selected_fps)
                if fps_value > 0:
                    return fps_value
            except Exception:
                pass

        for stream in media_info.get("streams", []):
            if stream.get("codec_type") != "video":
                continue
            fps_value = self._parse_rate(stream.get("avg_frame_rate", ""))
            if fps_value <= 0:
                fps_value = self._parse_rate(stream.get("r_frame_rate", ""))
            if fps_value > 0:
                return fps_value
        return 24.0

    @staticmethod
    def _get_media_duration(media_info: dict) -> float:
        """Read clip duration in seconds from ffprobe output."""
        try:
            duration = float(media_info.get("format", {}).get("duration", 0) or 0)
            if duration > 0:
                return duration
        except (ValueError, TypeError):
            pass

        for stream in media_info.get("streams", []):
            if stream.get("codec_type") != "video":
                continue
            try:
                duration = float(stream.get("duration", 0) or 0)
                if duration > 0:
                    return duration
            except (ValueError, TypeError):
                continue
        return 0.0

    def resolve_sequence_clip(self, settings: dict, media_info: dict) -> dict:
        """
        Resolve clip timing and output numbering for video-to-sequence export.

        Returns keys: start_time, duration, frame_count, start_number, output_fps.
        """
        range_mode = settings.get("sequence_range_mode", "Full Clip")
        output_fps = self._resolve_output_fps(settings, media_info)
        source_duration = self._get_media_duration(media_info)

        start_number = int(
            settings.get(
                "sequence_start_frame",
                settings.get("sequence_start_number", 1001),
            )
        )
        end_number = int(settings.get("sequence_end_frame", start_number))

        start_time = 0.0
        duration = source_duration
        frame_count = 0

        if range_mode == "Time Range (seconds)":
            start_time = max(0.0, float(settings.get("sequence_start_time", 0.0)))
            end_time = float(settings.get("sequence_end_time", 0.0))
            if end_time <= start_time:
                return {
                    "start_time": start_time,
                    "duration": 0.0,
                    "frame_count": 0,
                    "start_number": start_number,
                    "output_fps": output_fps,
                    "valid": False,
                }
            if source_duration > 0:
                end_time = min(end_time, source_duration)
            duration = max(0.0, end_time - start_time)
            frame_count = max(1, int(round(duration * output_fps))) if duration > 0 else 0
        elif range_mode == "Frame Range":
            if end_number < start_number:
                return {
                    "start_time": 0.0,
                    "duration": 0.0,
                    "frame_count": 0,
                    "start_number": start_number,
                    "output_fps": output_fps,
                    "valid": False,
                }
            frame_count = end_number - start_number + 1
            start_time = max(0.0, (start_number - 1) / output_fps)
            duration = frame_count / output_fps
            if source_duration > 0:
                duration = min(duration, max(0.0, source_duration - start_time))
                frame_count = max(1, int(round(duration * output_fps)))
        else:
            if source_duration > 0:
                frame_count = max(1, int(round(source_duration * output_fps)))
                duration = source_duration
            elif end_number >= start_number:
                frame_count = end_number - start_number + 1
                duration = frame_count / output_fps if output_fps > 0 else 0.0
            else:
                frame_count = 1
                duration = 1.0 / output_fps if output_fps > 0 else 0.0

        if frame_count <= 0 or duration <= 0:
            return {
                "start_time": start_time,
                "duration": 0.0,
                "frame_count": 0,
                "start_number": start_number,
                "output_fps": output_fps,
                "valid": False,
            }

        return {
            "start_time": start_time,
            "duration": duration,
            "frame_count": frame_count,
            "start_number": start_number,
            "output_fps": output_fps,
            "valid": True,
        }

    def _run_ffmpeg_command(
        self,
        cmd: list,
        duration: float,
        progress_callback: Optional[Callable[[float, str], None]] = None,
        start_message: str = "Starting conversion...",
        cancel_callback: Optional[Callable[[], bool]] = None,
    ) -> dict:
        """Run FFmpeg and parse stderr progress output."""
        ffmpeg_cmd = cmd.copy()
        ffmpeg_cmd.insert(1, "-stats")

        if cancel_callback and cancel_callback():
            return {
                "success": False,
                "cancelled": True,
                "error": "Cancelled by user",
                "elapsed_time": 0.0,
                "elapsed_str": "0s",
            }

        if progress_callback:
            progress_callback(0, start_message)

        start_time = time.time()
        stderr_output = []

        try:
            process = subprocess.Popen(
                ffmpeg_cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                universal_newlines=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=build_external_tool_env(),
                creationflags=windows_creation_flags(),
            )

            for line in process.stderr:
                if cancel_callback and cancel_callback():
                    process.terminate()
                    try:
                        process.wait(timeout=2)
                    except Exception:
                        process.kill()
                    total_elapsed = time.time() - start_time
                    return {
                        "success": False,
                        "cancelled": True,
                        "error": "Cancelled by user",
                        "elapsed_time": total_elapsed,
                        "elapsed_str": self._format_time(total_elapsed),
                    }

                stderr_output.append(line)
                if "time=" not in line or duration <= 0:
                    continue

                try:
                    time_str = line.split("time=")[1].split()[0]
                    parts = time_str.split(":")
                    if len(parts) != 3:
                        continue
                    current_video_time = (
                        float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2])
                    )
                    progress = min(99.9, (current_video_time / duration) * 100)
                    elapsed = max(0.001, time.time() - start_time)
                    speed = current_video_time / elapsed
                    if speed > 0 and current_video_time > 0:
                        eta_seconds = (duration - current_video_time) / speed
                        status = (
                            f"Converting: {progress:.1f}% | ETA: {self._format_time(eta_seconds)} | "
                            f"Elapsed: {self._format_time(elapsed)}"
                        )
                    else:
                        status = f"Converting: {progress:.1f}%"
                    if progress_callback:
                        progress_callback(progress, status)
                except (IndexError, ValueError):
                    continue

            process.wait()
            total_elapsed = time.time() - start_time
            elapsed_str = self._format_time(total_elapsed)

            if process.returncode == 0:
                if progress_callback:
                    progress_callback(100, f"✓ Complete! Time: {elapsed_str}")
                return {
                    "success": True,
                    "error": None,
                    "elapsed_time": total_elapsed,
                    "elapsed_str": elapsed_str,
                }

            error_msg = "".join(stderr_output[-10:]) or "FFmpeg failed"
            return {"success": False, "error": error_msg, "elapsed_time": total_elapsed, "elapsed_str": elapsed_str}
        except Exception as e:
            return {"success": False, "error": str(e), "elapsed_time": 0.0, "elapsed_str": "0s"}
    
    def _format_time(self, seconds: float) -> str:
        """Format seconds into human-readable time string."""
        if seconds < 0:
            return "--:--"
        
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)
        
        if hours > 0:
            return f"{hours}h {minutes}m {secs}s"
        elif minutes > 0:
            return f"{minutes}m {secs}s"
        else:
            return f"{secs}s"
    
    def convert_to_video_file(
        self, input_path: str, settings: dict,
        progress_callback: Optional[Callable[[float, str], None]] = None,
        cancel_callback: Optional[Callable[[], bool]] = None,
    ) -> dict:
        """Convert a video file to another video container/codec."""
        input_file = Path(input_path)
        output_dir = settings.get("output_path") or str(input_file.parent)
        Path(output_dir).mkdir(parents=True, exist_ok=True)

        is_audio_only = settings.get("output_mode") == "Audio Only (MP3)"
        suffix = settings.get("suffix", "_audio" if is_audio_only else "_converted")
        container = "mp3" if is_audio_only else self.CONTAINERS.get(settings.get("container", "MP4"), "mp4")
        output_name = f"{input_file.stem}{suffix}.{container}"
        output_path = Path(output_dir) / output_name

        collision_policy = settings.get("collision_policy", "Increment Filename")
        resolved_path, skip_existing = self._resolve_file_collision(output_path, collision_policy)
        if skip_existing:
            return {
                "success": True,
                "skipped": True,
                "output_path": str(output_path),
                "message": "Skipped existing output",
                "error": None,
            }
        if resolved_path is None:
            return {
                "success": False,
                "output_path": None,
                "error": "Failed to resolve output collision",
            }
        output_path = resolved_path

        media_info = self.get_media_info(input_path)
        clip = self.resolve_sequence_clip(settings, media_info)
        range_mode = settings.get("sequence_range_mode", "Full Clip")
        if range_mode != "Full Clip" and not clip.get("valid"):
            if range_mode == "Frame Range":
                message = "Clip frame range is invalid (End Frame must be >= Start Frame)."
            else:
                message = "Clip time range is invalid (End Time must be greater than Start Time)."
            return {"success": False, "output_path": None, "error": message}

        cmd_settings = settings.copy()
        cmd_settings["_sequence_clip"] = clip
        duration = float(clip.get("duration", 0.0))
        if duration <= 0:
            try:
                duration = float(media_info.get("format", {}).get("duration", 0))
            except (ValueError, TypeError):
                duration = 0

        try:
            cmd = self.build_ffmpeg_command(input_path, str(output_path), cmd_settings, media_info)
        except ValueError as exc:
            return {"success": False, "output_path": None, "error": str(exc)}

        if "Two-Pass" in settings.get("quality_mode", "") and not is_audio_only:
            with tempfile.TemporaryDirectory(prefix="mc_twopass_") as tmpdir:
                passlogfile = str(Path(tmpdir) / "ffmpeg2pass")

                pass1_settings = cmd_settings.copy()
                pass1_settings["_two_pass_number"] = 1
                pass1_settings["_two_pass_logfile"] = passlogfile
                try:
                    pass1_cmd = self.build_ffmpeg_command(input_path, str(output_path), pass1_settings, media_info)
                except ValueError as exc:
                    return {"success": False, "output_path": None, "error": str(exc)}

                def pass1_progress(progress: float, message: str):
                    if progress_callback:
                        progress_callback(progress * 0.48, message.replace("Converting", "Pass 1/2"))

                pass1_result = self._run_ffmpeg_command(
                    pass1_cmd,
                    duration,
                    progress_callback=pass1_progress if progress_callback else None,
                    start_message=f"Analyzing video (Pass 1/2): {input_file.name}",
                    cancel_callback=cancel_callback,
                )
                if not pass1_result.get("success"):
                    pass1_result["output_path"] = None
                    return pass1_result

                pass2_settings = cmd_settings.copy()
                pass2_settings["_two_pass_number"] = 2
                pass2_settings["_two_pass_logfile"] = passlogfile
                try:
                    pass2_cmd = self.build_ffmpeg_command(input_path, str(output_path), pass2_settings, media_info)
                except ValueError as exc:
                    return {"success": False, "output_path": None, "error": str(exc)}

                def pass2_progress(progress: float, message: str):
                    if progress_callback:
                        progress_callback(48.0 + progress * 0.52, message.replace("Converting", "Pass 2/2"))

                result = self._run_ffmpeg_command(
                    pass2_cmd,
                    duration,
                    progress_callback=pass2_progress if progress_callback else None,
                    start_message=f"Encoding video (Pass 2/2): {input_file.name}",
                    cancel_callback=cancel_callback,
                )

                if result.get("success"):
                    result["output_path"] = str(output_path)
                else:
                    result["output_path"] = None
                return result

        result = self._run_ffmpeg_command(
            cmd,
            duration,
            progress_callback=progress_callback,
            start_message=(f"Extracting MP3: {input_file.name}" if is_audio_only else f"Starting conversion: {input_file.name}"),
            cancel_callback=cancel_callback,
        )

        if result.get("success"):
            result["output_path"] = str(output_path)
        else:
            result["output_path"] = None
        return result

    def convert_to_image_sequence(
        self, input_path: str, settings: dict,
        progress_callback: Optional[Callable[[float, str], None]] = None,
        cancel_callback: Optional[Callable[[], bool]] = None,
    ) -> dict:
        """Convert a video file to an image sequence."""
        input_file = Path(input_path)
        output_dir = Path(settings.get("output_path") or str(input_file.parent))
        output_dir.mkdir(parents=True, exist_ok=True)

        sequence_format = settings.get("sequence_format", "PNG")
        format_info = self.SEQUENCE_FORMATS.get(sequence_format, self.SEQUENCE_FORMATS["PNG"])

        collision_policy = settings.get("collision_policy", "Increment Filename")
        resolved_prefix, skip_existing, output_pattern = self._resolve_sequence_prefix_collision(
            output_dir,
            input_file.stem,
            format_info["ext"],
            settings,
            collision_policy,
        )
        if skip_existing and output_pattern:
            return {
                "success": True,
                "skipped": True,
                "output_path": output_pattern,
                "output_dir": str(output_dir),
                "message": "Skipped existing sequence",
                "error": None,
            }
        if not resolved_prefix or not output_pattern:
            return {"success": False, "output_path": None, "error": "Failed to resolve sequence collision"}

        media_info = self.get_media_info(input_path)
        clip = self.resolve_sequence_clip(settings, media_info)
        if not clip.get("valid"):
            range_mode = settings.get("sequence_range_mode", "Full Clip")
            if range_mode == "Frame Range":
                message = "Sequence frame range is invalid (End Frame must be >= Start Frame)."
            else:
                message = "Sequence time range is invalid (End Time must be greater than Start Time)."
            return {"success": False, "output_path": None, "error": message}

        duration = float(clip.get("duration", 0.0))
        output_fps = float(clip.get("output_fps", 24.0) or 24.0)
        if output_fps > 0 and duration > 0:
            duration = int(clip.get("frame_count", 0) or 0) / output_fps

        cmd_settings = settings.copy()
        cmd_settings["_sequence_clip"] = clip

        cmd = self.build_sequence_command(input_path, output_pattern, cmd_settings, clip=clip)
        result = self._run_ffmpeg_command(
            cmd,
            duration,
            progress_callback=progress_callback,
            start_message=f"Extracting sequence: {input_file.name}",
            cancel_callback=cancel_callback,
        )

        if result.get("success"):
            result["output_path"] = output_pattern
            result["output_dir"] = str(output_dir)
        else:
            result["output_path"] = None
        return result

    def convert(self, input_path: str, settings: dict,
                progress_callback: Optional[Callable[[float, str], None]] = None,
                cancel_callback: Optional[Callable[[], bool]] = None) -> dict:
        """
        Convert a video file.

        Supports both regular video output and image-sequence output.
        """
        if settings.get("output_mode") == "Image Sequence":
            return self.convert_to_image_sequence(input_path, settings, progress_callback, cancel_callback)
        return self.convert_to_video_file(input_path, settings, progress_callback, cancel_callback)
    
    def get_available_hw_encoders(self) -> list:
        """Check which hardware encoders are available and working."""
        available = ["None (CPU)"]
        
        try:
            result = subprocess.run(
                [self.ffmpeg_path, "-encoders"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=build_external_tool_env(),
                creationflags=windows_creation_flags(),
            )
            output = result.stdout
            
            # Check for various hardware encoders
            hw_checks = [
                ("h264_nvenc", "NVIDIA NVENC"),
                ("h264_amf", "AMD AMF"),
                ("h264_qsv", "Intel QSV"),
                ("h264_vaapi", "VAAPI"),
            ]
            
            for encoder, name in hw_checks:
                if encoder in output:
                    # Verify encoder actually works with a quick test
                    if self._test_hw_encoder(encoder):
                        available.append(name)
                        print(f"[GPU] {name} ({encoder}) is available and working")
                    else:
                        print(f"[GPU] {name} ({encoder}) listed but not functional")
                
        except Exception as e:
            print(f"[GPU] Error checking encoders: {e}")
        
        return available
    
    def _test_hw_encoder(self, encoder: str) -> bool:
        """Test if a hardware encoder actually works."""
        try:
            # Quick test with null output - use larger size for HW encoders
            result = subprocess.run(
                [
                    self.ffmpeg_path, "-y",
                    "-f", "lavfi", "-i", "testsrc=duration=0.1:size=256x256:rate=30",
                    "-c:v", encoder,
                    "-f", "null", "-"
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
                env=build_external_tool_env(),
                creationflags=windows_creation_flags(),
            )
            return result.returncode == 0
        except Exception:
            return False
    
    def get_hw_encoder_info(self) -> dict:
        """Get detailed information about available hardware acceleration."""
        info = {
            "available_encoders": [],
            "available_decoders": [],
            "hwaccel_methods": []
        }
        
        try:
            # Check hardware acceleration methods
            result = subprocess.run(
                [self.ffmpeg_path, "-hwaccels"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=build_external_tool_env(),
                creationflags=windows_creation_flags(),
            )
            if result.returncode == 0:
                lines = result.stdout.strip().split('\n')
                # Skip header line
                info["hwaccel_methods"] = [l.strip() for l in lines[1:] if l.strip()]
            
            # Check encoders
            result = subprocess.run(
                [self.ffmpeg_path, "-encoders"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=build_external_tool_env(),
                creationflags=windows_creation_flags(),
            )
            if result.returncode == 0:
                output = result.stdout
                hw_encoders = ["nvenc", "vaapi", "qsv", "amf", "videotoolbox"]
                for line in output.split('\n'):
                    for hw in hw_encoders:
                        if hw in line.lower() and line.strip().startswith('V'):
                            # Extract encoder name
                            parts = line.split()
                            if len(parts) >= 2:
                                info["available_encoders"].append(parts[1])
            
            # Check decoders
            result = subprocess.run(
                [self.ffmpeg_path, "-decoders"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=build_external_tool_env(),
                creationflags=windows_creation_flags(),
            )
            if result.returncode == 0:
                output = result.stdout
                hw_decoders = ["cuvid", "vaapi", "qsv"]
                for line in output.split('\n'):
                    for hw in hw_decoders:
                        if hw in line.lower() and line.strip().startswith('V'):
                            parts = line.split()
                            if len(parts) >= 2:
                                info["available_decoders"].append(parts[1])
                                
        except Exception as e:
            print(f"[GPU] Error getting HW info: {e}")
        
        return info
