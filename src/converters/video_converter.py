"""
Multi-Converter - Video Converter Module
"""
import subprocess
import os
import json
import time
from pathlib import Path
from typing import Optional, Callable
from dataclasses import dataclass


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
            result = subprocess.run(cmd, capture_output=True, text=True, check=True)
            return json.loads(result.stdout)
        except (subprocess.CalledProcessError, json.JSONDecodeError) as e:
            return {"error": str(e)}
    
    def build_ffmpeg_command(self, input_path: str, output_path: str, settings: dict) -> list:
        """Build FFmpeg command from settings."""
        cmd = [self.ffmpeg_path, "-y", "-i", input_path]
        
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
        resolution = settings.get("resolution", "Original")
        if resolution != "Original" and resolution in self.RESOLUTIONS:
            width, height = self.RESOLUTIONS[resolution]
            # For VAAPI, need to use scale_vaapi filter
            if is_vaapi:
                cmd.extend(["-vf", f"scale_vaapi={width}:{height}"])
            else:
                cmd.extend(["-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2"])
        
        # Frame rate
        fps = settings.get("fps", "Original")
        if fps != "Original":
            cmd.extend(["-r", fps])
        
        # Audio codec
        audio_codec_name = settings.get("audio_codec", "AAC")
        audio_codec = self.AUDIO_CODECS.get(audio_codec_name)
        
        if audio_codec is None:
            cmd.extend(["-an"])  # No audio
        else:
            cmd.extend(["-c:a", audio_codec])
            if audio_codec == "aac":
                cmd.extend(["-b:a", "192k"])
            elif audio_codec == "libopus":
                cmd.extend(["-b:a", "128k"])
        
        # Container-specific options
        container = settings.get("container", "MP4").lower()
        if container == "mp4":
            cmd.extend(["-movflags", "+faststart"])
        
        # Output
        cmd.append(output_path)
        
        return cmd
    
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
    
    def convert(self, input_path: str, settings: dict, 
                progress_callback: Optional[Callable[[float, str], None]] = None) -> dict:
        """
        Convert a video file.
        
        Args:
            input_path: Path to input video
            settings: Conversion settings dict
            progress_callback: Callback(progress: 0-100, status: str)
        
        Returns:
            dict with 'success', 'output_path', 'error' keys
        """
        # Build output path
        input_file = Path(input_path)
        output_dir = settings.get("output_path") or str(input_file.parent)
        suffix = settings.get("suffix", "_converted")
        container = self.CONTAINERS.get(settings.get("container", "MP4"), "mp4")
        
        output_name = f"{input_file.stem}{suffix}.{container}"
        output_path = os.path.join(output_dir, output_name)
        
        # Get duration for progress
        media_info = self.get_media_info(input_path)
        duration = 0
        try:
            duration = float(media_info.get("format", {}).get("duration", 0))
        except (ValueError, TypeError):
            duration = 0
        
        # Build command
        cmd = self.build_ffmpeg_command(input_path, output_path, settings)
        
        # Add progress stats flag for better parsing
        cmd.insert(1, "-stats")
        
        if progress_callback:
            progress_callback(0, f"Starting conversion: {input_file.name}")
        
        # Track timing
        start_time = time.time()
        last_progress_time = start_time
        last_video_time = 0.0
        
        try:
            # Run with progress parsing - use PIPE for stderr only
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                universal_newlines=True,
                bufsize=1  # Line buffered
            )
            
            stderr_output = []
            for line in process.stderr:
                stderr_output.append(line)
                
                # Parse progress from FFmpeg output
                if "time=" in line and duration > 0:
                    try:
                        time_str = line.split("time=")[1].split()[0]
                        parts = time_str.split(":")
                        if len(parts) == 3:
                            current_video_time = float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2])
                            progress = min(99.9, (current_video_time / duration) * 100)
                            
                            # Calculate time remaining
                            current_real_time = time.time()
                            elapsed = current_real_time - start_time
                            
                            # Calculate encoding speed and ETA
                            if current_video_time > 0 and elapsed > 0.5:
                                # Encoding speed (how much video time per real second)
                                speed = current_video_time / elapsed
                                remaining_video = duration - current_video_time
                                
                                if speed > 0:
                                    eta_seconds = remaining_video / speed
                                    eta_str = self._format_time(eta_seconds)
                                    elapsed_str = self._format_time(elapsed)
                                    status = f"Converting: {progress:.1f}% | ETA: {eta_str} | Elapsed: {elapsed_str}"
                                else:
                                    status = f"Converting: {progress:.1f}%"
                            else:
                                status = f"Converting: {progress:.1f}%"
                            
                            if progress_callback:
                                progress_callback(progress, status)
                            
                            last_video_time = current_video_time
                            last_progress_time = current_real_time
                    except (IndexError, ValueError):
                        pass
            
            process.wait()
            
            # Calculate total elapsed time
            total_elapsed = time.time() - start_time
            elapsed_str = self._format_time(total_elapsed)
            
            if process.returncode == 0:
                if progress_callback:
                    progress_callback(100, f"✓ Complete! Time: {elapsed_str}")
                return {
                    "success": True, 
                    "output_path": output_path, 
                    "error": None,
                    "elapsed_time": total_elapsed,
                    "elapsed_str": elapsed_str
                }
            else:
                error_msg = "".join(stderr_output[-10:])  # Last 10 lines
                return {"success": False, "output_path": None, "error": error_msg}
                
        except Exception as e:
            return {"success": False, "output_path": None, "error": str(e)}
    
    def get_available_hw_encoders(self) -> list:
        """Check which hardware encoders are available and working."""
        available = ["None (CPU)"]
        
        try:
            result = subprocess.run(
                [self.ffmpeg_path, "-encoders"],
                capture_output=True, text=True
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
                capture_output=True, text=True, timeout=15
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
                capture_output=True, text=True
            )
            if result.returncode == 0:
                lines = result.stdout.strip().split('\n')
                # Skip header line
                info["hwaccel_methods"] = [l.strip() for l in lines[1:] if l.strip()]
            
            # Check encoders
            result = subprocess.run(
                [self.ffmpeg_path, "-encoders"],
                capture_output=True, text=True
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
                capture_output=True, text=True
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
