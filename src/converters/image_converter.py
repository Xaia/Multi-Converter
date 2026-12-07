"""
Multi-Converter - Image Converter Module
"""
import os
import re
import time
import sys
import importlib
import shutil
import subprocess
import struct
import tempfile
import zlib
from pathlib import Path
from typing import Optional, Callable
from dataclasses import dataclass

try:
    import OpenImageIO as oiio
    OIIO_AVAILABLE = True
except ImportError:
    OIIO_AVAILABLE = False

try:
    import PyOpenColorIO as ocio
    OCIO_AVAILABLE = True
except ImportError:
    OCIO_AVAILABLE = False

import numpy as np

from ..core.logger import get_logger
from ..core.color_detection import ColorSpaceDetector
from ..core.ocio_defaults import get_bundled_ocio_config_path
from ..core.process_utils import build_external_tool_env, windows_creation_flags

logger = get_logger(__name__)


@dataclass
class ImageSettings:
    """Image conversion settings."""
    image_output_mode: str = "Image Files"
    format: str = "EXR"
    bit_depth: str = "16-bit Half Float"
    compression: str = "ZIP"
    input_colorspace: str = "Auto-detect"
    output_colorspace: str = "ACEScg"
    ocio_config: str = "Bundled (App Default)"
    mipmap: bool = False
    tile_size: str = "64x64"
    jpeg_quality: int = 95
    sequence_video_fps: str = "24"
    sequence_video_codec: str = "H.264 (libx264)"
    sequence_video_preset: str = "medium"
    sequence_video_crf: int = 18
    png_hdr_tagging: bool = False
    png_hdr_preset: str = "BT.2100 PQ (BT.2020 primaries, full range)"
    png_strip_conflicts: bool = True
    output_path: str = ""
    suffix: str = "_converted"


class ImageConverter:
    """Image conversion using OpenImageIO and OpenColorIO."""

    RESOLUTIONS = {
        "4K (3840x2160)": (3840, 2160),
        "1440p (2560x1440)": (2560, 1440),
        "1080p (1920x1080)": (1920, 1080),
        "720p (1280x720)": (1280, 720),
        "480p (854x480)": (854, 480),
    }

    OIIO_RESAMPLE_FILTERS = {
        "Lanczos": "lanczos3",
        "Bicubic": "catmull-rom",
        "Mitchell": "mitchell",
        "Nearest": "box",
    }

    FFMPEG_SCALE_FLAGS = {
        "Lanczos": "lanczos",
        "Bicubic": "bicubic",
        "Mitchell": "spline",
        "Nearest": "neighbor",
    }
    
    # Format mappings
    FORMATS = {
        "EXR": "exr",
        "JPEG": "jpg",
        "PNG": "png",
        "TIFF": "tif",
    }
    
    # Bit depth mappings for OIIO
    BIT_DEPTHS = {
        "8-bit": oiio.UINT8 if OIIO_AVAILABLE else None,
        "16-bit Integer": oiio.UINT16 if OIIO_AVAILABLE else None,
        "16-bit Half Float": oiio.HALF if OIIO_AVAILABLE else None,
        "32-bit Float": oiio.FLOAT if OIIO_AVAILABLE else None,
    }
    
    # EXR compression mappings
    EXR_COMPRESSION = {
        "None": "none",
        "ZIP": "zip",
        "PIZ": "piz",
        "DWAA": "dwaa",
        "DWAB": "dwab",
    }

    PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
    PNG_HDR_PRESETS = {
        "BT.2100 PQ (BT.2020 primaries, full range)": {"cp": 9, "tc": 16, "mc": 0, "full": True},
        "BT.2100 HLG (BT.2020 primaries, full range)": {"cp": 9, "tc": 18, "mc": 0, "full": True},
        "sRGB (BT.709 primaries, full range)": {"cp": 1, "tc": 13, "mc": 0, "full": True},
    }
    PNG_CONFLICTING_CHUNKS = {b"sRGB", b"gAMA", b"cHRM", b"iCCP"}
    
    # Common color spaces
    COLORSPACES = [
        "sRGB - Texture",
        "Linear Rec.709 (sRGB)",
        "sRGB - Display",
        "Rec.1886 Rec.709 - Display",
        "Rec.1886 Rec.2020 - Display",
        "Rec.2100-HLG - Display",
        "Rec.2100-PQ - Display",
        "ST2084-P3-D65 - Display",
        "P3-D60 - Display",
        "P3-D65 - Display",
        "P3-DCI - Display",
        "ACEScg",
        "ACES2065-1",
        "Raw",
    ]

    # Map UI names to common OCIO config names (ACES 1.3)
    OCIO_NAME_MAP = {
        "sRGB - Texture": ["Utility - sRGB - Texture", "srgb_texture"],
        "Linear Rec.709 (sRGB)": ["Utility - Linear - sRGB", "Utility - Linear - Rec.709", "lin_srgb"],
        "sRGB - Display": ["sRGB - Display", "Output - sRGB", "Output - Rec.709"],
        "Rec.1886 Rec.709 - Display": ["Rec.1886 Rec.709 - Display", "Output - Rec.709"],
        "Rec.1886 Rec.2020 - Display": ["Rec.1886 Rec.2020 - Display", "Output - Rec.2020"],
        "Rec.2100-HLG - Display": ["Rec.2100-HLG - Display", "Output - Rec.2100 HLG", "Output - Rec.2100-HLG"],
        "Rec.2100-PQ - Display": ["Rec.2100-PQ - Display", "Output - Rec.2100 PQ", "Output - Rec.2100-PQ"],
        "ST2084-P3-D65 - Display": ["ST2084-P3-D65 - Display", "Output - ST2084-P3-D65", "Output - P3-D65 ST2084"],
        "P3-D60 - Display": ["P3-D60 - Display", "Output - P3-D60"],
        "P3-D65 - Display": ["P3-D65 - Display", "Output - P3-D65"],
        "P3-DCI - Display": ["P3-DCI - Display", "Output - P3-DCI", "Output - DCI-P3"],
        "ACEScg": ["ACEScg", "ACES - ACEScg", "lin_ap1_scene"],
        "ACES2065-1": ["ACES2065-1", "ACES - ACES2065-1"],
        "Raw": ["Raw", "Utility - Raw"],
    }

    # Alias -> UI colorspace mapping
    OCIO_ALIAS_MAP = {
        "lin_ap1_scene": "ACEScg",
        "lin_ap1": "ACEScg",
        "acescg": "ACEScg",
        "aces2065_1": "ACES2065-1",
        "srgb_texture": "sRGB - Texture",
        "srgb_tex": "sRGB - Texture",
        "lin_srgb": "Linear Rec.709 (sRGB)",
        "srgb_display": "sRGB - Display",
        "srgb-display": "sRGB - Display",
        "srgb_rec709_scene": "sRGB - Display",
        "rec1886_rec709_display": "Rec.1886 Rec.709 - Display",
        "rec1886_rec2020_display": "Rec.1886 Rec.2020 - Display",
        "rec2100_hlg_display": "Rec.2100-HLG - Display",
        "rec2100_pq_display": "Rec.2100-PQ - Display",
        "st2084_p3_d65_display": "ST2084-P3-D65 - Display",
        "p3_d60_display": "P3-D60 - Display",
        "p3_d65_display": "P3-D65 - Display",
        "p3_dci_display": "P3-DCI - Display",
        "raw": "Raw",
    }
    
    def __init__(self):
        self.ocio_config = None
        self._detector = ColorSpaceDetector()
        self.ffmpeg_path = "ffmpeg"
        self._init_ocio()

    def _ensure_oiio(self, settings: Optional[dict] = None) -> bool:
        """Ensure OpenImageIO is available, optionally using a custom module path."""
        global OIIO_AVAILABLE, oiio

        if OIIO_AVAILABLE:
            return True

        custom_path = (settings or {}).get("oiio_python_path")
        if custom_path:
            try:
                custom_path = str(Path(custom_path))
                if custom_path not in sys.path:
                    sys.path.insert(0, custom_path)
            except Exception as e:
                logger.exception("Invalid OpenImageIO path: %s", e)

        try:
            oiio = importlib.import_module("OpenImageIO")
            OIIO_AVAILABLE = True
            self.BIT_DEPTHS = {
                "8-bit": oiio.UINT8,
                "16-bit Integer": oiio.UINT16,
                "16-bit Half Float": oiio.HALF,
                "32-bit Float": oiio.FLOAT,
            }
            return True
        except Exception as e:
            logger.exception("Failed to import OpenImageIO: %s", e)
            return False

    def _ensure_ocio_config(self, settings: Optional[dict] = None) -> Optional[str]:
        """Ensure OCIO config is loaded. Returns error string if any."""
        if not OCIO_AVAILABLE:
            return None

        settings = settings or {}
        if settings.get("ocio_config") != "Custom...":
            self._init_ocio()
            return None

        config_path = settings.get("ocio_config_path")
        if not config_path:
            return "Custom OCIO config path is empty"

        try:
            config_path = str(Path(config_path))
            if not Path(config_path).exists():
                return f"OCIO config not found: {config_path}"
            os.environ["OCIO"] = config_path
            self.ocio_config = ocio.Config.CreateFromFile(config_path)
            return None
        except Exception as e:
            logger.exception("Failed to load OCIO config from %s", config_path)
            return f"Failed to load OCIO config: {e}"
    
    def _init_ocio(self):
        """Initialize OCIO configuration."""
        if not OCIO_AVAILABLE:
            return
        
        bundled_config = get_bundled_ocio_config_path()
        if bundled_config is not None:
            try:
                os.environ["OCIO"] = str(bundled_config)
                self.ocio_config = ocio.Config.CreateFromFile(str(bundled_config))
                return
            except Exception:
                logger.exception("Failed to load bundled OCIO config from %s", bundled_config)

        try:
            # Try to get config from environment
            self.ocio_config = ocio.GetCurrentConfig()
        except Exception:
            # Fall back to default
            try:
                self.ocio_config = ocio.Config.CreateFromEnv()
            except Exception:
                self.ocio_config = None
    
    def get_image_info(self, input_path: str) -> dict:
        """Get image information using OIIO."""
        if not OIIO_AVAILABLE:
            return {"error": "OpenImageIO not available"}
        
        try:
            inp = oiio.ImageInput.open(input_path)
            if inp is None:
                return {"error": oiio.geterror()}
            
            spec = inp.spec()
            info = {
                "width": spec.width,
                "height": spec.height,
                "x": spec.x,
                "y": spec.y,
                "full_width": spec.full_width,
                "full_height": spec.full_height,
                "full_x": spec.full_x,
                "full_y": spec.full_y,
                "channels": spec.nchannels,
                "format": spec.format.basetype,
                "format_name": str(spec.format),
                "channel_names": list(spec.channelnames),
                "extra_attribs": {}
            }
            
            # Get extra attributes (like color space)
            for i in range(len(spec.extra_attribs)):
                attr = spec.extra_attribs[i]
                info["extra_attribs"][attr.name] = str(attr.value)
            
            inp.close()
            return info
            
        except Exception as e:
            return {"error": str(e)}
    
    def detect_colorspace(self, input_path: str, settings: Optional[dict] = None) -> str:
        """Detect color space from image metadata and filename heuristics."""
        settings = settings or {}
        overrides = settings.get("colorspace_overrides", {})
        if input_path in overrides:
            return overrides[input_path]

        # Explicit filename conventions take precedence over EXR header hints.
        if "acescg" in Path(input_path).stem.lower():
            return "ACEScg"

        info = self.get_image_info(input_path)
        extra = info.get("extra_attribs", {})

        # Check for OCIO color space attribute
        if "oiio:ColorSpace" in extra:
            return extra["oiio:ColorSpace"]

        # Chromaticities describe primaries, not an automatic AP0 assignment.
        if "chromaticities" in extra:
            values = [float(v) for v in re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", extra["chromaticities"])]
            known_primaries = {
                "ACEScg": (0.713, 0.293, 0.165, 0.830, 0.128, 0.044, 0.32168, 0.33767),
                "ACES2065-1": (0.7347, 0.2653, 0.0, 1.0, 0.0001, -0.077, 0.32168, 0.33767),
                "Linear Rec.709 (sRGB)": (0.64, 0.33, 0.30, 0.60, 0.15, 0.06, 0.3127, 0.3290),
            }
            if len(values) == 8:
                for colorspace, primaries in known_primaries.items():
                    if np.allclose(values, primaries, atol=1e-4, rtol=0):
                        return colorspace

        detected = self._detector.detect(input_path, settings=settings, is_video=False)
        return detected.colorspace
    
    def apply_colorspace_transform(self, pixels: np.ndarray, 
                                    input_cs: str, output_cs: str) -> np.ndarray:
        """Apply OCIO color space transform."""
        if input_cs == output_cs or input_cs == "Raw" or output_cs.startswith("Raw"):
            return pixels

        if not OCIO_AVAILABLE or self.ocio_config is None:
            raise RuntimeError("OpenColorIO and a valid config are required for color conversion")
        
        # Clean up color space names
        output_cs = output_cs.replace(" (No Conversion)", "")
        
        try:
            # Resolve colorspace names
            resolved_input = self._resolve_ocio_colorspace(input_cs)
            resolved_output = self._resolve_ocio_colorspace(output_cs)

            if not resolved_input or not resolved_output:
                raise ValueError(
                    f"OCIO colorspace not found (input='{input_cs}', output='{output_cs}')"
                )

            # Create processor
            src_space = self.ocio_config.getColorSpace(resolved_input)
            dst_space = self.ocio_config.getColorSpace(resolved_output)
            display = dst_space.getName()
            if (
                src_space.getReferenceSpaceType() == ocio.REFERENCE_SPACE_SCENE
                and dst_space.getReferenceSpaceType() == ocio.REFERENCE_SPACE_DISPLAY
                and display in self.ocio_config.getDisplays()
            ):
                # A config's colorspace-only default may be un-tone-mapped.
                # Bake its display view, as an OCIO viewer does.
                processor = self.ocio_config.getProcessor(
                    resolved_input, display, self.ocio_config.getDefaultView(display),
                    ocio.TRANSFORM_DIR_FORWARD,
                )
            else:
                processor = self.ocio_config.getProcessor(resolved_input, resolved_output)
            cpu_processor = processor.getDefaultCPUProcessor()
            
            # Ensure float32 for OCIO processing
            was_half = pixels.dtype == np.float16
            if was_half:
                pixels = pixels.astype(np.float32)

            # OCIO Python bindings require row-major contiguous memory.
            if not pixels.flags.c_contiguous:
                pixels = np.ascontiguousarray(pixels)

            # Apply transform
            if pixels.ndim == 3:
                # RGB or RGBA image
                height, width, channels = pixels.shape

                # OCIO expects RGB(A), handle accordingly
                if channels >= 3:
                    img_flat = np.ascontiguousarray(pixels.reshape(-1, channels))
                    if channels == 3:
                        cpu_processor.applyRGB(img_flat)
                    elif channels == 4:
                        cpu_processor.applyRGBA(img_flat)
                    else:
                        # Process first RGB triplet and keep extra channels unchanged.
                        rgb = np.ascontiguousarray(img_flat[:, :3])
                        cpu_processor.applyRGB(rgb)
                        img_flat[:, :3] = rgb
                    pixels = img_flat.reshape(height, width, channels)
            
            if was_half:
                pixels = pixels.astype(np.float16)
            
            return pixels
            
        except Exception as e:
            logger.exception("OCIO transform error: %s", e)
            raise

    def _resolve_ocio_colorspace(self, name: str) -> Optional[str]:
        """Resolve UI colorspace name to OCIO config colorspace name."""
        if self.ocio_config is None:
            return name

        alias_key = name.strip().lower()
        alias_norm = "".join(ch if ch.isalnum() else "_" for ch in alias_key).strip("_")
        if alias_key in self.OCIO_ALIAS_MAP:
            name = self.OCIO_ALIAS_MAP[alias_key]
        elif alias_norm in self.OCIO_ALIAS_MAP:
            name = self.OCIO_ALIAS_MAP[alias_norm]

        if self.ocio_config.getColorSpace(name) is not None:
            return name

        candidates = self.OCIO_NAME_MAP.get(name, [])
        for candidate in candidates:
            if self.ocio_config.getColorSpace(candidate) is not None:
                return candidate

        # Try to match against config aliases
        for cs_name in self._get_colorspace_names():
            cs = self.ocio_config.getColorSpace(cs_name)
            if not cs:
                continue
            if hasattr(cs, "getAliases"):
                try:
                    aliases = list(cs.getAliases())
                except Exception:
                    aliases = []
                for alias in aliases:
                    if alias.strip().lower() == alias_key:
                        return cs_name

        # Fuzzy fallback by normalized name
        def norm(text: str) -> str:
            return "".join(ch for ch in text.lower() if ch.isalnum())

        target = norm(name)
        for cs_name in self._get_colorspace_names():
            if norm(cs_name) == target:
                return cs_name

        return None

    def _get_colorspace_names(self) -> list:
        """Return list of colorspace names from OCIO config (v1/v2 compatible)."""
        if self.ocio_config is None:
            return []

        if hasattr(self.ocio_config, "getColorSpaceNames"):
            try:
                return list(self.ocio_config.getColorSpaceNames())
            except Exception:
                pass

        if hasattr(self.ocio_config, "getNumColorSpaces") and hasattr(self.ocio_config, "getColorSpaceNameByIndex"):
            try:
                return [
                    self.ocio_config.getColorSpaceNameByIndex(i)
                    for i in range(self.ocio_config.getNumColorSpaces())
                ]
            except Exception:
                pass

        return []
    
    def _format_time(self, seconds: float) -> str:
        """Format seconds into human-readable time string."""
        if seconds < 0:
            return "--:--"
        
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)
        millis = int((seconds % 1) * 1000)
        
        if hours > 0:
            return f"{hours}h {minutes}m {secs}s"
        elif minutes > 0:
            return f"{minutes}m {secs}s"
        elif secs > 0:
            return f"{secs}.{millis:03d}s"
        else:
            return f"{millis}ms"

    def _colorspace_to_suffix(self, colorspace: str) -> str:
        """Convert colorspace name to a filename-friendly suffix."""
        if not colorspace:
            return "converted"
        text = colorspace.replace("(No Conversion)", "")
        text = text.replace(" ", "-").replace(".", "")
        text = text.replace("--", "-").replace("/", "-")
        return text.strip("-").lower()

    @staticmethod
    def _resolve_file_collision(output_path: Path, policy: str) -> tuple[Path | None, bool]:
        """Resolve output collisions for single-file outputs."""
        if not output_path.exists():
            return output_path, False
        if policy == "Overwrite":
            return output_path, False
        if policy == "Skip Existing":
            return None, True

        counter = 1
        while True:
            candidate = output_path.with_name(f"{output_path.stem}_{counter:03d}{output_path.suffix}")
            if not candidate.exists():
                return candidate, False
            counter += 1

    @staticmethod
    def _expand_sequence_for_gaps(sequence_files: list[str], gap_policy: str) -> tuple[list[str] | None, list[int]]:
        """Return sequence with gap handling applied and missing frame list."""
        frame_map = {}
        for frame_path in sequence_files:
            match = re.search(r"(\d+)$", Path(frame_path).stem)
            if not match:
                return sequence_files, []
            frame_map[int(match.group(1))] = frame_path

        if len(frame_map) < 2:
            return sequence_files, []

        frame_numbers = sorted(frame_map.keys())
        start_num = frame_numbers[0]
        end_num = frame_numbers[-1]
        missing = [n for n in range(start_num, end_num + 1) if n not in frame_map]
        if not missing:
            return [frame_map[n] for n in frame_numbers], []

        if gap_policy == "Fail":
            return None, missing
        if gap_policy == "Continue":
            return [frame_map[n] for n in frame_numbers], missing

        # Hold Last
        expanded = []
        last_path = None
        for frame_num in range(start_num, end_num + 1):
            if frame_num in frame_map:
                last_path = frame_map[frame_num]
                expanded.append(last_path)
            elif last_path:
                expanded.append(last_path)
        return expanded, missing

    def _strip_colorspace_suffix(self, stem: str, settings: dict) -> str:
        """Remove trailing colorspace suffixes from a filename stem."""
        detection_settings = settings.get("color_detection", settings)
        patterns = detection_settings.get("patterns", {})
        custom_patterns = detection_settings.get("custom_patterns", {})

        tokens = {
            "raw", "srgb", "srgb-texture", "srgb_texture", "srgb-display", "srgb_display",
            "lin", "linear", "lin-srgb", "lin_srgb", "rec709", "bt709",
            "acescg", "aces2065-1", "aces2065_1", "aces2065", "aces",
            "display", "rec1886", "rec1886-rec709", "rec1886_rec709",
        }

        for key in ["raw", "lin_srgb", "acescg", "srgb_texture"]:
            value = patterns.get(key)
            if value:
                tokens.add(value.lstrip("_").replace(" ", "-").lower())
        for key, values in custom_patterns.items():
            for value in values or []:
                tokens.add(value.replace(" ", "-").lower())

        def normalize(text: str) -> str:
            return text.replace(" ", "-").replace(".", "").lower()

        cleaned = stem
        while True:
            match = False
            for token in sorted(tokens, key=len, reverse=True):
                if not token:
                    continue
                pattern = f"_{token}".lower()
                if normalize(cleaned).endswith(pattern):
                    cleaned = cleaned[:-(len(pattern))]
                    match = True
                    break
                pattern = f"-{token}".lower()
                if normalize(cleaned).endswith(pattern):
                    cleaned = cleaned[:-(len(pattern))]
                    match = True
                    break
            if not match:
                break

        return cleaned.rstrip("_- ")

    def _read_png_chunks(self, data: bytes) -> list:
        """Read PNG chunks as a list of [type, data]."""
        if not data.startswith(self.PNG_SIGNATURE):
            raise ValueError("Not a PNG file")

        chunks = []
        pos = len(self.PNG_SIGNATURE)
        data_len = len(data)
        while pos + 8 <= data_len:
            length = struct.unpack(">I", data[pos:pos + 4])[0]
            pos += 4
            chunk_type = data[pos:pos + 4]
            pos += 4

            if pos + length + 4 > data_len:
                raise ValueError("Truncated PNG or invalid chunk length")

            chunk_data = data[pos:pos + length]
            pos += length
            pos += 4  # CRC

            chunks.append([chunk_type, chunk_data])
            if chunk_type == b"IEND":
                break
        return chunks

    def _write_png_chunks(self, chunks: list) -> bytes:
        """Write PNG chunk list back to a PNG byte stream."""
        out = bytearray(self.PNG_SIGNATURE)
        for chunk_type, chunk_data in chunks:
            out.extend(struct.pack(">I", len(chunk_data)))
            out.extend(chunk_type)
            out.extend(chunk_data)
            out.extend(struct.pack(">I", zlib.crc32(chunk_type + chunk_data) & 0xFFFFFFFF))
        return bytes(out)

    def _add_cicp_chunk(
        self,
        chunks: list,
        cp: int,
        tc: int,
        mc: int,
        full_range: bool,
        strip_conflicts: bool = True,
    ) -> list:
        """Insert or replace PNG cICP chunk."""
        output_chunks = [chunk for chunk in chunks if chunk[0] != b"cICP"]
        if strip_conflicts:
            output_chunks = [chunk for chunk in output_chunks if chunk[0] not in self.PNG_CONFLICTING_CHUNKS]

        frf = 1 if full_range else 0
        cicp_data = bytes([cp, tc, mc, frf])

        result = []
        inserted = False
        for chunk_type, chunk_data in output_chunks:
            result.append([chunk_type, chunk_data])
            if not inserted and chunk_type == b"IHDR":
                result.append([b"cICP", cicp_data])
                inserted = True

        if not inserted:
            for idx in range(len(result) - 1, -1, -1):
                if result[idx][0] == b"IEND":
                    result.insert(idx, [b"cICP", cicp_data])
                    inserted = True
                    break
        if not inserted:
            result.append([b"cICP", cicp_data])

        return result

    def _tag_png_hdr(self, path: str, settings: dict) -> Optional[str]:
        """Apply PNG HDR cICP tagging to an output PNG file."""
        if not settings.get("png_hdr_tagging"):
            return None

        preset_name = settings.get("png_hdr_preset") or "BT.2100 PQ (BT.2020 primaries, full range)"
        preset = self.PNG_HDR_PRESETS.get(preset_name)
        if preset is None:
            return f"Unknown PNG HDR preset: {preset_name}"

        try:
            png_bytes = Path(path).read_bytes()
            chunks = self._read_png_chunks(png_bytes)
            tagged_chunks = self._add_cicp_chunk(
                chunks,
                cp=int(preset["cp"]),
                tc=int(preset["tc"]),
                mc=int(preset["mc"]),
                full_range=bool(preset["full"]),
                strip_conflicts=bool(settings.get("png_strip_conflicts", True)),
            )
            Path(path).write_bytes(self._write_png_chunks(tagged_chunks))
            return None
        except Exception as e:
            logger.exception("Failed to tag PNG HDR metadata for %s", path)
            return str(e)

    def _parse_ffmpeg_time(self, line: str) -> Optional[float]:
        """Parse FFmpeg stderr line time=HH:MM:SS.xx into seconds."""
        if "time=" not in line:
            return None
        try:
            value = line.split("time=")[1].split()[0]
            hh, mm, ss = value.split(":")
            return float(hh) * 3600 + float(mm) * 60 + float(ss)
        except Exception:
            return None

    def _should_process_sequence_with_oiio(self, sequence_files: list, settings: dict) -> bool:
        """Return True when sequence frames should be color-processed with OIIO before encoding."""
        if not sequence_files:
            return False

        first_ext = Path(sequence_files[0]).suffix.lower()
        if first_ext == ".exr":
            return True

        input_cs = settings.get("input_colorspace", "Auto-detect")
        output_cs = settings.get("output_colorspace", "sRGB - Display")
        if input_cs not in {"Auto-detect", "sRGB - Display", "sRGB - Texture"}:
            return True
        if output_cs not in {"sRGB - Display", "Raw", "Raw (No Conversion)"}:
            return True
        return False

    def _get_target_resolution(self, settings: dict) -> Optional[tuple[int, int]]:
        """Resolve requested image-tab output resolution."""
        resolution = str(settings.get("image_resolution", "Original") or "Original").strip()
        if resolution == "Original":
            return None
        if resolution == "Custom":
            try:
                width = int(settings.get("image_custom_width", 0) or 0)
                height = int(settings.get("image_custom_height", 0) or 0)
            except Exception:
                return None
            if width > 0 and height > 0:
                return width, height
            return None
        return self.RESOLUTIONS.get(resolution)

    def _get_sequence_video_target_resolution(self, settings: dict) -> Optional[tuple[int, int]]:
        """Resolve sequence-to-video canvas resolution settings."""
        resolution = str(settings.get("sequence_video_resolution", "Original") or "Original").strip()
        if resolution == "Original":
            return None
        if resolution == "Custom":
            try:
                width = int(settings.get("sequence_video_custom_width", 0) or 0)
                height = int(settings.get("sequence_video_custom_height", 0) or 0)
            except Exception:
                return None
            if width > 0 and height > 0:
                return width, height
            return None
        return self.RESOLUTIONS.get(resolution)

    @staticmethod
    def _normalize_pad_color(color_value: str | None) -> str:
        """Normalize padding color to an FFmpeg-friendly hex literal."""
        text = (color_value or "").strip()
        if text.startswith("#"):
            text = text[1:]
        if len(text) == 6 and all(ch in "0123456789abcdefABCDEF" for ch in text):
            return f"0x{text.lower()}"
        return "0x000000"

    def _get_image_resample_filter(self, settings: dict) -> str:
        """Resolve UI filter selection to an OIIO resize filter name."""
        ui_name = str(settings.get("image_resample_filter", "Lanczos") or "Lanczos")
        return self.OIIO_RESAMPLE_FILTERS.get(ui_name, "lanczos3")

    def _get_ffmpeg_scale_flag(self, settings: dict) -> str:
        """Resolve UI filter selection to an FFmpeg scale flag."""
        ui_name = str(settings.get("image_resample_filter", "Lanczos") or "Lanczos")
        return self.FFMPEG_SCALE_FLAGS.get(ui_name, "lanczos")

    def _build_sequence_video_scale_filter(self, width: int, height: int, settings: dict) -> str:
        """Build the scale/crop/pad filter chain for sequence-to-video output."""
        mode = str(settings.get("sequence_video_scaling_mode", "Fit") or "Fit").strip()
        flags = self._get_ffmpeg_scale_flag(settings)
        if mode == "Stretch":
            return f"scale={width}:{height}:flags={flags}"
        if mode == "Fill/Crop":
            return (
                f"scale={width}:{height}:flags={flags}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height}"
            )
        if mode == "No Upscale":
            pad_color = self._normalize_pad_color(settings.get("sequence_video_pad_color"))
            return (
                f"scale=w='min({width}\\,iw)':h='min({height}\\,ih)':flags={flags}:force_original_aspect_ratio=decrease,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={pad_color}"
            )
        pad_color = self._normalize_pad_color(settings.get("sequence_video_pad_color"))
        return (
            f"scale={width}:{height}:flags={flags}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={pad_color}"
        )

    @staticmethod
    def _get_scale_percent(settings: dict) -> int:
        """Resolve user-requested proportional image scaling percent."""
        try:
            value = int(settings.get("image_scale_percent", 100) or 100)
        except Exception:
            value = 100
        return max(1, min(800, value))

    @staticmethod
    def _fit_within_bounds(source_width: int, source_height: int, target_width: int, target_height: int) -> tuple[int, int]:
        """Scale proportionally to fit inside requested bounds."""
        if source_width <= 0 or source_height <= 0 or target_width <= 0 or target_height <= 0:
            return source_width, source_height
        scale = min(target_width / source_width, target_height / source_height)
        fitted_width = max(1, int(round(source_width * scale)))
        fitted_height = max(1, int(round(source_height * scale)))
        return fitted_width, fitted_height

    def _resize_image_buf(self, buf, settings: dict) -> tuple[object, Optional[str]]:
        """Resize an OIIO ImageBuf for image-tab output resolution settings."""
        spec = buf.spec()
        scale_percent = self._get_scale_percent(settings)
        if scale_percent != 100:
            fitted_width = max(1, int(round(spec.width * (scale_percent / 100.0))))
            fitted_height = max(1, int(round(spec.height * (scale_percent / 100.0))))
        else:
            target = self._get_target_resolution(settings)
            if not target:
                return buf, None
            fitted_width, fitted_height = self._fit_within_bounds(spec.width, spec.height, target[0], target[1])

        if fitted_width == spec.width and fitted_height == spec.height:
            return buf, None

        resized_spec = oiio.ImageSpec(fitted_width, fitted_height, spec.nchannels, oiio.FLOAT)
        resized_buf = oiio.ImageBuf(resized_spec)
        ok = oiio.ImageBufAlgo.resize(resized_buf, buf, filtername=self._get_image_resample_filter(settings))
        if not ok or resized_buf.has_error:
            return buf, resized_buf.geterror() or "Failed to resize image"
        return resized_buf, None

    @staticmethod
    def _sequence_video_colorspace(settings: dict) -> str:
        """Resolve the display encoding baked into sequence frames."""
        output_cs = settings.get("output_colorspace", "sRGB - Display")
        if output_cs in {"ACEScg", "ACES2065-1", "Linear Rec.709 (sRGB)", "Raw", "Raw (No Conversion)"}:
            return "sRGB - Display"
        return output_cs

    @staticmethod
    def _sequence_video_transfer(output_cs: str) -> str:
        """Return playback metadata for the supported SDR RGB encodings."""
        if output_cs in {"sRGB - Display", "sRGB - Texture"}:
            return "iec61966-2-1"
        if output_cs == "Rec.1886 Rec.709 - Display":
            # Conventional Rec.709 video signalling for a BT.1886 display.
            return "bt709"
        raise ValueError("MP4 output supports sRGB or Rec.1886 Rec.709; select one of those output spaces")

    @staticmethod
    def _normalize_to_display_window(buf) -> tuple[object, Optional[str]]:
        """Normalize an OIIO ImageBuf to its display window (full ROI).

        EXR files often carry a dataWindow that differs from displayWindow
        (for example, overscan with edge-repeated/stretched pixels at top and
        bottom, or a cropped bounding box). Cutting to ``roi_full`` crops
        overscan, zero-fills uncovered display-window pixels, and resets the
        origin to (0, 0).
        """
        spec = buf.spec()
        if spec.full_width <= 0 or spec.full_height <= 0:
            return buf, None

        if (
            spec.x == 0
            and spec.y == 0
            and spec.full_x == 0
            and spec.full_y == 0
            and spec.width == spec.full_width
            and spec.height == spec.full_height
        ):
            return buf, None

        roi_full = buf.roi_full
        if not roi_full.defined:
            return buf, None

        normalized = oiio.ImageBufAlgo.cut(buf, roi_full)
        if normalized.has_error:
            return buf, normalized.geterror() or "Failed to normalize image display window"
        return normalized, None

    def _prepare_frame_for_video(self, frame_path: str, output_png: str, settings: dict) -> Optional[str]:
        """Read one frame with OIIO/OCIO and write 16-bit RGB for video encoding."""
        buf = oiio.ImageBuf(frame_path)
        if buf.has_error:
            return buf.geterror() or f"Failed to read frame: {frame_path}"

        buf, norm_error = self._normalize_to_display_window(buf)
        if norm_error:
            return norm_error

        try:
            spec = buf.spec()
            pixels = buf.get_pixels(oiio.FLOAT)
        except Exception as e:
            return f"Failed reading pixels: {e}"

        input_cs = settings.get("input_colorspace", "Auto-detect")
        if input_cs == "Auto-detect":
            input_cs = self.detect_colorspace(frame_path, settings=settings)

        output_cs = self._sequence_video_colorspace(settings)

        try:
            pixels = self.apply_colorspace_transform(pixels, input_cs, output_cs)
        except Exception as e:
            return f"Color conversion failed: {e}"

        if pixels.ndim == 2:
            pixels = np.stack([pixels, pixels, pixels], axis=-1)
        if pixels.ndim != 3:
            return "Unsupported frame dimensions"

        channels = pixels.shape[2]
        if channels == 1:
            pixels = np.repeat(pixels, 3, axis=2)
        elif channels >= 3:
            pixels = pixels[:, :, :3]
        else:
            return "Unsupported channel count"

        pixels = np.nan_to_num(pixels, nan=0.0, posinf=1.0, neginf=0.0)
        pixels = np.clip(pixels, 0.0, 1.0)
        pixels_u16 = (pixels * 65535.0 + 0.5).astype(np.uint16)

        out_spec = oiio.ImageSpec(spec.width, spec.height, 3, oiio.UINT16)
        # The frame is already display encoded. Never carry EXR color hints
        # or PNG's default linear gamma into the RGB -> YCbCr conversion.
        out_spec.attribute("oiio:ColorSpace", "sRGB" if output_cs.startswith("sRGB") else "Rec709")
        out_buf = oiio.ImageBuf(out_spec)
        out_buf.set_pixels(oiio.ROI.All, pixels_u16)
        write_ok = out_buf.write(output_png)
        if not write_ok or out_buf.has_error:
            return out_buf.geterror() or f"Failed to write prepared frame: {output_png}"
        return None

    def convert_sequence_to_video(
        self,
        input_path: str,
        settings: dict,
        progress_callback: Optional[Callable[[float, str], None]] = None,
        cancel_callback: Optional[Callable[[], bool]] = None,
    ) -> dict:
        """Convert an image sequence (EXR/JPG/PNG) to MP4 video."""
        sequence_files = [str(Path(p)) for p in settings.get("sequence_files", []) if Path(p).exists()]
        if not sequence_files and Path(input_path).exists():
            sequence_files = [str(Path(input_path))]
        sequence_files = sorted(set(sequence_files))
        if not sequence_files:
            return {"success": False, "output_path": None, "error": "No valid sequence files found"}

        if cancel_callback and cancel_callback():
            return {"success": False, "output_path": None, "cancelled": True, "error": "Cancelled by user"}

        try:
            output_cs = self._sequence_video_colorspace(settings)
            transfer = self._sequence_video_transfer(output_cs)
        except ValueError as e:
            return {"success": False, "output_path": None, "error": str(e)}

        gap_policy = settings.get("sequence_gap_policy", "Continue")
        sequence_files, missing_frames = self._expand_sequence_for_gaps(sequence_files, gap_policy)
        if sequence_files is None:
            return {
                "success": False,
                "output_path": None,
                "error": f"Sequence has missing frames and gap policy is Fail ({len(missing_frames)} missing).",
            }
        if cancel_callback and cancel_callback():
            return {"success": False, "output_path": None, "cancelled": True, "error": "Cancelled by user"}

        output_dir = settings.get("output_path") or str(Path(sequence_files[0]).parent)
        try:
            Path(output_dir).mkdir(parents=True, exist_ok=True)
        except Exception as e:
            return {"success": False, "output_path": None, "error": f"Invalid output path: {e}"}

        sequence_name = settings.get("sequence_name") or Path(sequence_files[0]).stem
        suffix_text = settings.get("suffix", "").strip() or "_video"
        suffix = suffix_text if suffix_text.startswith("_") else f"_{suffix_text}"
        output_candidate = Path(output_dir) / f"{sequence_name}{suffix}.mp4"
        collision_policy = settings.get("collision_policy", "Increment Filename")
        resolved_output, skip_existing = self._resolve_file_collision(output_candidate, collision_policy)
        if skip_existing:
            return {
                "success": True,
                "skipped": True,
                "output_path": str(output_candidate),
                "error": None,
                "message": "Skipped existing output",
            }
        if resolved_output is None:
            return {"success": False, "output_path": None, "error": "Failed to resolve output collision"}
        output_path = str(resolved_output)

        ffmpeg_bin = settings.get("ffmpeg_path") or self.ffmpeg_path or "ffmpeg"
        fps = float(settings.get("sequence_video_fps", 24) or 24)
        if fps <= 0:
            fps = 24.0

        codec_name = settings.get("sequence_video_codec", "H.264 (libx264)")
        codec = "libx265" if "265" in codec_name else "libx264"
        preset = settings.get("sequence_video_preset", "medium")
        crf = int(settings.get("sequence_video_crf", 18))

        process_with_oiio = self._should_process_sequence_with_oiio(sequence_files, settings)
        if process_with_oiio:
            if not self._ensure_oiio(settings):
                return {
                    "success": False,
                    "output_path": None,
                    "error": "OpenImageIO not available for sequence color conversion",
                }
            ocio_error = self._ensure_ocio_config(settings)
            if ocio_error:
                return {"success": False, "output_path": None, "error": ocio_error}

        temp_dir = Path(tempfile.mkdtemp(prefix="mc_seq_"))
        start_time = time.time()
        try:
            source_ext = Path(sequence_files[0]).suffix.lower()
            prepared_ext = ".png" if process_with_oiio else source_ext
            prep_span = 60.0 if process_with_oiio else 20.0

            for index, frame_path in enumerate(sequence_files, start=1):
                if cancel_callback and cancel_callback():
                    return {"success": False, "output_path": None, "cancelled": True, "error": "Cancelled by user"}
                prepared_path = temp_dir / f"frame_{index:06d}{prepared_ext}"
                if process_with_oiio:
                    prep_error = self._prepare_frame_for_video(frame_path, str(prepared_path), settings)
                    if prep_error:
                        return {"success": False, "output_path": None, "error": prep_error}
                else:
                    try:
                        os.symlink(Path(frame_path).resolve(), prepared_path)
                    except Exception:
                        try:
                            shutil.copy2(frame_path, prepared_path)
                        except Exception as e:
                            return {"success": False, "output_path": None, "error": f"Failed to prepare frame: {e}"}

                if progress_callback:
                    progress = min(prep_span, (index / len(sequence_files)) * prep_span)
                    progress_callback(progress, f"Preparing frames: {index}/{len(sequence_files)}")

            input_pattern = str(temp_dir / f"frame_%06d{prepared_ext}")
            cmd = [
                ffmpeg_bin,
                "-y",
                "-framerate",
                f"{fps:g}",
                "-start_number",
                "1",
                "-i",
                input_pattern,
                "-an",
                "-c:v",
                codec,
                "-preset",
                preset,
                "-crf",
                str(crf),
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
            ]
            if codec == "libx265":
                cmd.extend(["-tag:v", "hvc1"])

            scale_percent = self._get_scale_percent(settings)
            target_resolution = self._get_sequence_video_target_resolution(settings)
            # Keep resize/pad operations in RGB. Otherwise FFmpeg may insert
            # an implicit BT.601 RGB -> YCbCr conversion before this chain.
            filters = ["format=gbrp16le"]
            if scale_percent != 100:
                factor = scale_percent / 100.0
                filters.append(
                    f"scale=trunc(iw*{factor:.4f}/2)*2:trunc(ih*{factor:.4f}/2)*2:flags={self._get_ffmpeg_scale_flag(settings)}"
                )
            elif target_resolution:
                width, height = target_resolution
                filters.append(self._build_sequence_video_scale_filter(width, height, settings))
            else:
                # yuv420p requires even dimensions, including at Original size.
                # Pad odd edges so source pixels keep their original size.
                filters.append("pad=ceil(iw/2)*2:ceil(ih/2)*2")

            # ASWF encoding guidance: OCIO works in RGB, followed by an
            # explicit full-range RGB -> limited-range BT.709 YCbCr step.
            filters.extend([
                "format=gbrp16le",
                "scale=in_range=full:out_range=tv:in_color_matrix=bt709:out_color_matrix=bt709",
                "format=yuv420p",
                f"setparams=range=limited:color_primaries=bt709:color_trc={transfer}:colorspace=bt709",
            ])
            cmd.extend([
                "-vf", ",".join(filters),
                "-color_range", "tv", "-colorspace", "bt709",
                "-color_primaries", "bt709", "-color_trc", transfer,
            ])

            metadata_policy = settings.get("metadata_policy", "Preserve")
            if metadata_policy == "Strip":
                cmd.extend(["-map_metadata", "-1", "-map_chapters", "-1"])
            else:
                cmd.extend(["-map_metadata", "0"])

            cmd.append(output_path)

            duration = max(0.001, len(sequence_files) / fps)
            encode_base = 70.0 if process_with_oiio else 25.0
            encode_span = 29.0 if process_with_oiio else 74.0

            if progress_callback:
                progress_callback(encode_base, "Encoding video...")

            process = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                universal_newlines=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=build_external_tool_env(),
                creationflags=windows_creation_flags(),
            )

            stderr_output = []
            for line in process.stderr:
                if cancel_callback and cancel_callback():
                    process.terminate()
                    try:
                        process.wait(timeout=2)
                    except Exception:
                        process.kill()
                    process.stderr.close()
                    elapsed = time.time() - start_time
                    return {
                        "success": False,
                        "cancelled": True,
                        "output_path": None,
                        "error": "Cancelled by user",
                        "elapsed_time": elapsed,
                        "elapsed_str": self._format_time(elapsed),
                    }
                stderr_output.append(line)
                t = self._parse_ffmpeg_time(line)
                if t is None:
                    continue
                encode_progress = min(99.5, (t / duration) * 100.0)
                mapped = min(99.5, encode_base + (encode_progress / 100.0) * encode_span)
                if progress_callback:
                    progress_callback(mapped, f"Encoding video: {encode_progress:.1f}%")

            process.stderr.close()
            process.wait()
            if process.returncode != 0:
                return {
                    "success": False,
                    "output_path": None,
                    "error": "".join(stderr_output[-12:]) or "FFmpeg failed to encode video",
                }

            elapsed = time.time() - start_time
            elapsed_str = self._format_time(elapsed)
            if progress_callback:
                progress_callback(100, f"✓ Complete! Time: {elapsed_str}")
            return {
                "success": True,
                "output_path": output_path,
                "error": None,
                "elapsed_time": elapsed,
                "elapsed_str": elapsed_str,
                "gap_warnings": missing_frames,
            }
        except Exception as e:
            logger.exception("Sequence-to-video conversion failed")
            return {"success": False, "output_path": None, "error": str(e)}
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
    
    def convert(
        self,
        input_path: str,
        settings: dict,
        progress_callback: Optional[Callable[[float, str], None]] = None,
        cancel_callback: Optional[Callable[[], bool]] = None,
    ) -> dict:
        """
        Convert an image file.
        
        Args:
            input_path: Path to input image
            settings: Conversion settings dict
            progress_callback: Callback(progress: 0-100, status: str)
        
        Returns:
            dict with 'success', 'output_path', 'error' keys
        """
        if settings.get("image_output_mode") == "Video (Sequence -> MP4)":
            return self.convert_sequence_to_video(input_path, settings, progress_callback, cancel_callback)

        if cancel_callback and cancel_callback():
            return {"success": False, "output_path": None, "cancelled": True, "error": "Cancelled by user"}

        if not self._ensure_oiio(settings):
            return {
                "success": False,
                "output_path": None,
                "error": "OpenImageIO not available. Set a custom OpenImageIO path in Image settings.",
            }
        
        start_time = time.time()
        
        # Build output path
        input_file = Path(input_path)
        output_dir = settings.get("output_path") or str(input_file.parent)
        out_format = self.FORMATS.get(settings.get("format", "EXR"), "exr")
        
        if progress_callback:
            progress_callback(0, f"Reading: {input_file.name}")
        
        try:
            # Ensure output directory exists
            try:
                Path(output_dir).mkdir(parents=True, exist_ok=True)
            except Exception as e:
                logger.exception("Failed to create output directory: %s", output_dir)
                return {"success": False, "output_path": None, "error": f"Invalid output path: {e}"}

            # Ensure OCIO config if needed
            ocio_error = self._ensure_ocio_config(settings)
            if ocio_error:
                return {"success": False, "output_path": None, "error": ocio_error}

            # Read input image
            buf = oiio.ImageBuf(input_path)
            if buf.has_error:
                err = buf.geterror()
                logger.error("OIIO read error for %s: %s", input_path, err)
                return {"success": False, "output_path": None, "error": err}

            buf, norm_error = self._normalize_to_display_window(buf)
            if norm_error:
                logger.error("OIIO display window error for %s: %s", input_path, norm_error)
                return {"success": False, "output_path": None, "error": norm_error}
            
            if progress_callback:
                progress_callback(20, "Processing color space...")
            
            # Get pixels for color transform
            spec = buf.spec()
            try:
                pixels = buf.get_pixels(oiio.FLOAT)
            except Exception as e:
                logger.exception("Failed to read pixels for %s", input_path)
                return {"success": False, "output_path": None, "error": f"Failed to read pixels: {e}"}
            
            # Detect input color space
            input_cs = settings.get("input_colorspace", "Auto-detect")
            if input_cs == "Auto-detect":
                input_cs = self.detect_colorspace(input_path, settings=settings)
            
            output_cs = settings.get("output_colorspace", "ACEScg")
            if out_format in ["jpg", "jpeg"] and output_cs in ["ACEScg", "ACES2065-1"]:
                output_cs = "sRGB - Display"

            # Determine output suffix
            user_suffix = settings.get("suffix", "").strip()
            if user_suffix:
                suffix = user_suffix if user_suffix.startswith("_") else f"_{user_suffix}"
            else:
                suffix = f"_{self._colorspace_to_suffix(output_cs)}"

            base_stem = self._strip_colorspace_suffix(input_file.stem, settings)
            output_name = f"{base_stem}{suffix}.{out_format}"
            output_path = Path(output_dir) / output_name
            collision_policy = settings.get("collision_policy", "Increment Filename")
            resolved_path, skip_existing = self._resolve_file_collision(output_path, collision_policy)
            if skip_existing:
                return {
                    "success": True,
                    "skipped": True,
                    "output_path": str(output_path),
                    "error": None,
                    "message": "Skipped existing output",
                }
            if resolved_path is None:
                return {"success": False, "output_path": None, "error": "Failed to resolve output collision"}
            output_path = resolved_path
            
            if progress_callback:
                progress_callback(40, f"Converting: {input_cs} → {output_cs}")
            
            # Apply color transform
            pixels = self.apply_colorspace_transform(pixels, input_cs, output_cs)

            working_spec = oiio.ImageSpec(spec.width, spec.height, spec.nchannels, oiio.FLOAT)
            working_buf = oiio.ImageBuf(working_spec)
            working_buf.set_pixels(oiio.ROI.All, pixels)

            resized_buf, resize_error = self._resize_image_buf(working_buf, settings)
            if resize_error:
                return {"success": False, "output_path": None, "error": resize_error}

            resized_spec = resized_buf.spec()
            pixels = resized_buf.get_pixels(oiio.FLOAT)
            
            if progress_callback:
                progress_callback(60, "Preparing output...")
            
            # Create output spec
            bit_depth = settings.get("bit_depth", "16-bit Half Float")
            out_type = self.BIT_DEPTHS.get(bit_depth, oiio.HALF)
            
            out_spec = oiio.ImageSpec(resized_spec.width, resized_spec.height, resized_spec.nchannels, out_type)

            if settings.get("metadata_policy", "Preserve") == "Preserve":
                for attr in list(getattr(spec, "extra_attribs", [])):
                    try:
                        name = attr.name
                        if name in {"oiio:ColorSpace", "compression"}:
                            continue
                        out_spec.attribute(name, attr.value)
                    except Exception:
                        continue
            
            # Set output format options
            if out_format == "exr":
                compression = settings.get("compression", "ZIP")
                out_spec.attribute("compression", self.EXR_COMPRESSION.get(compression, "zip"))
                
                # Tile size
                tile_size = settings.get("tile_size", "64x64")
                if tile_size != "Scanline":
                    size = int(tile_size.split("x")[0])
                    out_spec.tile_width = size
                    out_spec.tile_height = size
                
                # Set color space attribute
                if not output_cs.startswith("Raw"):
                    out_spec.attribute("oiio:ColorSpace", output_cs.replace(" (No Conversion)", ""))
                
            elif out_format == "jpg":
                quality = settings.get("jpeg_quality", 95)
                out_spec.attribute("CompressionQuality", quality)
            
            if progress_callback:
                progress_callback(80, "Writing output...")
            
            # Create output buffer and write
            out_buf = oiio.ImageBuf(out_spec)
            out_buf.set_pixels(oiio.ROI.All, pixels)
            
            # Handle mipmaps for EXR
            write_ok = True
            if out_format == "exr" and settings.get("mipmap", False):
                # Write with mipmaps
                write_ok = out_buf.write(str(output_path), oiio.FLOAT, "openexr")
                # Note: Full mipmap generation would require oiio.ImageBufAlgo.make_texture
            else:
                write_ok = out_buf.write(str(output_path))
            
            if not write_ok or out_buf.has_error:
                err = out_buf.geterror() or "Failed to write output"
                logger.error("OIIO write error for %s: %s", output_path, err)
                return {"success": False, "output_path": None, "error": err}

            if out_format == "png" and settings.get("png_hdr_tagging"):
                if progress_callback:
                    progress_callback(90, "Applying PNG HDR tags...")
                tag_error = self._tag_png_hdr(str(output_path), settings)
                if tag_error:
                    return {
                        "success": False,
                        "output_path": None,
                        "error": f"PNG HDR tagging failed: {tag_error}",
                    }
            
            # Calculate elapsed time
            total_elapsed = time.time() - start_time
            elapsed_str = self._format_time(total_elapsed)
            
            if progress_callback:
                progress_callback(100, f"✓ Complete! Time: {elapsed_str}")
            
            return {
                "success": True, 
                "output_path": str(output_path), 
                "error": None,
                "elapsed_time": total_elapsed,
                "elapsed_str": elapsed_str
            }
            
        except Exception as e:
            logger.exception("Image conversion failed for %s", input_path)
            return {"success": False, "output_path": None, "error": str(e)}
    
    def get_available_colorspaces(self) -> list:
        """Get available color spaces from OCIO config."""
        if not OCIO_AVAILABLE or self.ocio_config is None:
            return self.COLORSPACES
        
        try:
            colorspaces = []
            for i in range(self.ocio_config.getNumColorSpaces()):
                cs = self.ocio_config.getColorSpaceNameByIndex(i)
                colorspaces.append(cs)
            return colorspaces
        except Exception:
            return self.COLORSPACES
    
    def create_mipmap_exr(self, input_path: str, output_path: str, 
                          settings: dict = None) -> dict:
        """Create a mipmapped EXR file."""
        if not OIIO_AVAILABLE:
            return {"success": False, "error": "OpenImageIO not available"}
        
        try:
            # Use OIIO's make_texture for proper mipmap generation
            config = oiio.ImageSpec()
            config.attribute("maketx:filtername", "lanczos3")
            config.attribute("maketx:oiio_options", 1)
            
            ok = oiio.ImageBufAlgo.make_texture(
                oiio.MakeTxTexture,
                input_path,
                output_path,
                config
            )
            
            if ok:
                return {"success": True, "output_path": output_path, "error": None}
            else:
                return {"success": False, "output_path": None, "error": oiio.geterror()}
                
        except Exception as e:
            return {"success": False, "output_path": None, "error": str(e)}
