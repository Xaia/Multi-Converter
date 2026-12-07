"""
OCIO display transform for timeline preview frames.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

import numpy as np

from .logger import get_logger
from .ocio_defaults import get_bundled_ocio_config_path

logger = get_logger(__name__)

try:
    import PyOpenColorIO as ocio
    OCIO_AVAILABLE = True
except ImportError:
    OCIO_AVAILABLE = False

try:
    import OpenImageIO as oiio
    OIIO_AVAILABLE = True
except ImportError:
    OIIO_AVAILABLE = False

# Reuse name resolution from image converter
from ..converters.image_converter import ImageConverter


class PreviewColorProcessor:
    """Apply OCIO display viewing transform to extracted preview frames."""

    DEFAULT_INPUT = "sRGB - Display"

    def __init__(self):
        self._converter = ImageConverter()

    def configure(self, settings: Optional[dict] = None) -> Optional[str]:
        """Load OCIO config from settings. Returns error string if any."""
        settings = settings or {}
        if not OCIO_AVAILABLE:
            return None
        return self._converter._ensure_ocio_config(settings)

    def apply_display_transform(
        self,
        input_path: str,
        output_path: str,
        *,
        input_colorspace: str = DEFAULT_INPUT,
        display_colorspace: str = "sRGB - Display",
        settings: Optional[dict] = None,
    ) -> bool:
        """
        Read an image, apply OCIO input->display transform, write 8-bit output.

        Returns True on success.
        """
        settings = settings or {}
        if not OIIO_AVAILABLE or not OCIO_AVAILABLE:
            return False

        err = self.configure(settings)
        if err:
            logger.warning("Preview OCIO config error: %s", err)
            return False

        if display_colorspace in {"Raw", "Raw (No Conversion)", "Off", ""}:
            return False

        try:
            buf = oiio.ImageBuf(input_path)
            if buf.has_error:
                return False
            buf, norm_error = self._converter._normalize_to_display_window(buf)
            if norm_error:
                return False
            spec = buf.spec()
            pixels = buf.get_pixels(oiio.FLOAT)
            pixels = self._converter.apply_colorspace_transform(
                pixels,
                input_colorspace,
                display_colorspace,
            )

            if pixels.ndim == 2:
                pixels = np.stack([pixels, pixels, pixels], axis=-1)
            if pixels.shape[2] > 3:
                pixels = pixels[:, :, :3]

            pixels = np.nan_to_num(pixels, nan=0.0, posinf=1.0, neginf=0.0)
            pixels = np.clip(pixels, 0.0, 1.0)
            pixels_u8 = (pixels * 255.0 + 0.5).astype(np.uint8)

            out_spec = oiio.ImageSpec(spec.width, spec.height, 3, oiio.UINT8)
            out = oiio.ImageBuf(out_spec)
            out.set_pixels(oiio.ROI.All, pixels_u8)
            return bool(out.write(output_path))
        except Exception:
            logger.exception("Failed OCIO preview transform for %s", input_path)
            return False
