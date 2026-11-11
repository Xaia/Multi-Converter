"""
Multi-Converter - Color space auto-detection
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    import OpenImageIO as oiio
    OIIO_AVAILABLE = True
except Exception:
    OIIO_AVAILABLE = False

try:
    from PIL import Image
    PIL_AVAILABLE = True
except Exception:
    PIL_AVAILABLE = False


DEFAULT_COLOR_DETECTION_SETTINGS = {
    "custom_suffix_map_8": "",
    "custom_suffix_map_16": "",
    "custom_suffix_map_32": "",
    "patterns": {
        "raw": "_raw",
        "lin_srgb": "_lin_srgb",
        "acescg": "_acescg",
        "srgb_texture": "_srgb_texture",
    },
    "custom_patterns": {
        "raw": [],
        "lin_srgb": [],
        "acescg": [],
        "srgb_texture": [],
    },
}


@dataclass
class DetectionResult:
    colorspace: str
    reason: str = ""


class ColorSpaceDetector:
    """Color space auto-detection for images and videos."""

    COLORSPACE_COLORS = {
        "ACEScg": "#4a9eff",
        "ACES2065-1": "#8b5cf6",
        "sRGB - Texture": "#f59e0b",
        "Linear Rec.709 (sRGB)": "#10b981",
        "sRGB - Display": "#ec4899",
        "Raw": "#9ca3af",
        "Unknown": "#6b7280",
    }

    COLOR_TEXTURE_KEYWORDS = {
        "albedo", "basecolor", "base_colour", "basecolor", "diffuse", "diff", "color",
        "colour", "col", "albd", "alb", "albedo_color", "base", "bc", "tex", "texture",
        "color_map", "colour_map", "basecolor_map", "base_colour_map", "emissive",
        "emission", "emit", "albedo_map"
    }

    DATA_TEXTURE_KEYWORDS = {
        "normal", "nrm", "nrml", "rough", "roughness", "rgh", "gloss", "glossiness",
        "metal", "metallic", "metalness", "spec", "specular", "ao", "ambientocclusion",
        "occlusion", "height", "disp", "displacement", "bump", "opacity", "alpha", "mask",
        "cavity", "curvature", "curv", "anisotropy", "aniso", "thickness", "transmission",
        "sss", "subsurface", "ior", "smoothness", "opacity_map", "height_map"
    }

    COLORSPACE_HINTS = {
        "acescg": "ACEScg",
        "acescg_linear": "ACEScg",
        "acescgtex": "ACEScg",
        "aces2065": "ACES2065-1",
        "aces2065-1": "ACES2065-1",
        "aces2065_1": "ACES2065-1",
        "aces2065_1_linear": "ACES2065-1",
        "srgbtexture": "sRGB - Texture",
        "srgb_tex": "sRGB - Texture",
        "srgbtex": "sRGB - Texture",
        "srgb": "sRGB - Texture",
        "lin_srgb": "Linear Rec.709 (sRGB)",
        "linear_srgb": "Linear Rec.709 (sRGB)",
        "linear": "Linear Rec.709 (sRGB)",
        "lin": "Linear Rec.709 (sRGB)",
        "rec709": "Linear Rec.709 (sRGB)",
        "bt709": "Linear Rec.709 (sRGB)",
        "raw": "Raw",
        "srgbtexture": "sRGB - Texture",
        "srgb_texture": "sRGB - Texture",
        "linsrgb": "Linear Rec.709 (sRGB)",
    }

    DISPLAY_HINTS = {
        "display", "view", "monitor", "screen", "srgbdisplay", "rec709display", "bt709display"
    }

    def parse_custom_suffix_map(self, value: str) -> Dict[str, str]:
        """Parse suffix map string (suffix=colorspace, suffix2=colorspace)."""
        mapping: Dict[str, str] = {}
        if not value:
            return mapping

        for part in value.split(","):
            part = part.strip()
            if not part:
                continue
            if "=" not in part:
                continue
            suffix, cs = part.split("=", 1)
            suffix = suffix.strip().lower()
            cs = cs.strip()
            if suffix:
                mapping[suffix] = cs
        return mapping

    def _normalize(self, text: str) -> str:
        return re.sub(r"[^a-z0-9]+", "", text.lower())

    def _tokenize(self, name: str) -> List[str]:
        return re.split(r"[^a-z0-9]+", name.lower())

    def _get_bit_depth(self, path: str) -> Optional[int]:
        """Try to detect bit depth for images."""
        if OIIO_AVAILABLE:
            try:
                inp = oiio.ImageInput.open(path)
                if inp:
                    spec = inp.spec()
                    inp.close()
                    basetype = spec.format.basetype
                    if basetype == oiio.UINT8:
                        return 8
                    if basetype == oiio.UINT16:
                        return 16
                    if basetype == oiio.HALF:
                        return 16
                    if basetype == oiio.FLOAT:
                        return 32
            except Exception:
                pass

        if PIL_AVAILABLE:
            try:
                with Image.open(path) as img:
                    if img.mode in ("I;16", "I;16B", "I;16L"):
                        return 16
                    if img.mode in ("F",):
                        return 32
                    if img.mode in ("RGB", "RGBA", "L", "P"):
                        return 8
            except Exception:
                pass

        return None

    def _match_custom_suffix(self, stem: str, mapping: Dict[str, str]) -> Optional[str]:
        if not mapping:
            return None
        stem_lower = stem.lower()
        for suffix, cs in mapping.items():
            if stem_lower.endswith(suffix):
                return cs
        return None

    def _detect_from_name(self, name: str) -> Optional[str]:
        normalized = self._normalize(name)

        # Strong hints
        for hint, cs in self.COLORSPACE_HINTS.items():
            if hint in normalized:
                # display override
                if any(d in normalized for d in self.DISPLAY_HINTS):
                    return "sRGB - Display"
                return cs

        # explicit display hints with rec709/srgb
        if "display" in normalized and ("srgb" in normalized or "rec709" in normalized or "bt709" in normalized):
            return "sRGB - Display"

        return None

    def _detect_texture_type(self, tokens: List[str]) -> Tuple[bool, bool]:
        token_set = {t for t in tokens if t}
        is_color = len(token_set & self.COLOR_TEXTURE_KEYWORDS) > 0
        is_data = len(token_set & self.DATA_TEXTURE_KEYWORDS) > 0
        return is_color, is_data

    def _custom_substrings(self, settings: dict) -> Dict[str, List[str]]:
        return settings.get("custom_patterns", {})

    def _pattern_suffixes(self, settings: dict) -> Dict[str, str]:
        return settings.get("patterns", {})

    def detect(self, path: str, settings: Optional[dict] = None, is_video: bool = False) -> DetectionResult:
        settings = settings or {}
        detection_settings = settings.get("color_detection", settings)

        custom_8 = self.parse_custom_suffix_map(detection_settings.get("custom_suffix_map_8", ""))
        custom_16 = self.parse_custom_suffix_map(detection_settings.get("custom_suffix_map_16", ""))
        custom_32 = self.parse_custom_suffix_map(detection_settings.get("custom_suffix_map_32", ""))
        patterns = self._pattern_suffixes(detection_settings)
        custom_patterns = self._custom_substrings(detection_settings)

        file_path = Path(path)
        stem = file_path.stem
        name = file_path.name

        if "acescg" in stem.lower():
            return DetectionResult("ACEScg", "acescg filename")

        # Custom suffix maps by depth (images only)
        bit_depth = None if is_video else self._get_bit_depth(path)
        if bit_depth == 8:
            cs = self._match_custom_suffix(stem, custom_8)
            if cs:
                return DetectionResult(cs, "custom suffix 8-bit")
        elif bit_depth == 16:
            cs = self._match_custom_suffix(stem, custom_16)
            if cs:
                return DetectionResult(cs, "custom suffix 16-bit")
        elif bit_depth == 32:
            cs = self._match_custom_suffix(stem, custom_32)
            if cs:
                return DetectionResult(cs, "custom suffix 32-bit")

        # Name-based detection
        from_name = self._detect_from_name(name)
        if from_name:
            return DetectionResult(from_name, "name hint")

        # User-defined substring patterns (acescg/raw/srgb_texture/lin_srgb)
        base_lower = stem.lower()
        acescg_list = [patterns.get("acescg", "_acescg")] + custom_patterns.get("acescg", [])
        raw_list = [patterns.get("raw", "_raw")] + custom_patterns.get("raw", [])
        srgb_tex_list = [patterns.get("srgb_texture", "_srgb_texture")] + custom_patterns.get("srgb_texture", [])
        lin_list = [patterns.get("lin_srgb", "_lin_srgb")] + custom_patterns.get("lin_srgb", [])

        if any(s.lower() in base_lower for s in acescg_list if s):
            return DetectionResult("ACEScg", "acescg substring")
        if any(s.lower() in base_lower for s in raw_list if s):
            return DetectionResult("Raw", "raw substring")
        if any(s.lower() in base_lower for s in srgb_tex_list if s):
            return DetectionResult("sRGB - Texture", "srgb texture substring")
        if any(s.lower() in base_lower for s in lin_list if s):
            return DetectionResult("Linear Rec.709 (sRGB)", "lin_srgb substring")

        tokens = self._tokenize(stem)
        is_color, is_data = self._detect_texture_type(tokens)

        if is_video:
            return DetectionResult("sRGB - Display", "default video")

        # Image-specific heuristics
        if is_color and not is_data:
            if bit_depth == 8:
                return DetectionResult("sRGB - Texture", "color texture 8-bit")
            if bit_depth in (16, 32):
                return DetectionResult("Linear Rec.709 (sRGB)", "color texture linear")

        if is_data and not is_color:
            return DetectionResult("Raw", "data texture")

        # RAW data regex from txconverter (expanded)
        raw_regex = (
            r"_depth|_disp|_displacement|_zdisp|_normal|_nrm|_norm|_n(?![a-z])|_mask"
            r"|_rough|_metal|_gloss|_spec|_ao|_cavity|_bump|_height|_opacity"
            r"|_roughness|_r(?![a-z])|_roughnes|_specularity|_specs|_metalness|_metalnes"
            r"|spcr|bmp|bump|hight|disp|rough|emm|emission|spec|norm|normal"
        )
        if re.search(raw_regex, base_lower):
            return DetectionResult("Raw", "raw data regex")

        # ACES suffix fallback
        if "acescg" in stem.lower():
            return DetectionResult("ACEScg", "acescg suffix")
        if "aces2065" in stem.lower() or "aces2065-1" in stem.lower():
            return DetectionResult("ACES2065-1", "aces2065 suffix")

        # Extension-based fallback
        ext = file_path.suffix.lower()
        if ext in (".jpg", ".jpeg", ".png", ".tif", ".tiff"):
            if bit_depth in (16, 32):
                return DetectionResult("Linear Rec.709 (sRGB)", "linear image")
            return DetectionResult("sRGB - Texture", "default texture")
        if ext == ".exr":
            return DetectionResult("Linear Rec.709 (sRGB)", "default exr")

        return DetectionResult("Unknown", "fallback")

    def get_colorspace_color(self, colorspace: str) -> str:
        return self.COLORSPACE_COLORS.get(colorspace, self.COLORSPACE_COLORS["Unknown"])
