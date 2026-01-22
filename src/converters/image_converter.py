"""
Multi-Converter - Image Converter Module
"""
import os
import time
import sys
import importlib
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

logger = get_logger(__name__)


@dataclass
class ImageSettings:
    """Image conversion settings."""
    format: str = "EXR"
    bit_depth: str = "16-bit Half Float"
    compression: str = "ZIP"
    input_colorspace: str = "Auto-detect"
    output_colorspace: str = "ACEScg"
    ocio_config: str = "ACES 1.3 (System Default)"
    mipmap: bool = False
    tile_size: str = "64x64"
    jpeg_quality: int = 95
    output_path: str = ""
    suffix: str = "_converted"


class ImageConverter:
    """Image conversion using OpenImageIO and OpenColorIO."""
    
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
    
    # Common color spaces
    COLORSPACES = [
        "sRGB - Texture",
        "Linear Rec.709 (sRGB)",
        "ACEScg",
        "ACES2065-1",
        "Raw",
    ]
    
    def __init__(self):
        self.ocio_config = None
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
            if self.ocio_config is None:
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
    
    def detect_colorspace(self, input_path: str) -> str:
        """Detect color space from image metadata."""
        info = self.get_image_info(input_path)
        extra = info.get("extra_attribs", {})
        
        # Check for OCIO color space attribute
        if "oiio:ColorSpace" in extra:
            return extra["oiio:ColorSpace"]
        
        # Check for common EXR attributes
        if "chromaticities" in extra:
            return "ACES2065-1"  # Likely ACES if chromaticities present
        
        # Infer from file extension
        ext = Path(input_path).suffix.lower()
        if ext in [".jpg", ".jpeg", ".png"]:
            return "sRGB - Texture"
        elif ext == ".exr":
            return "Linear Rec.709 (sRGB)"  # Common default
        elif ext in [".tif", ".tiff"]:
            return "sRGB - Texture"
        
        return "Raw"
    
    def apply_colorspace_transform(self, pixels: np.ndarray, 
                                    input_cs: str, output_cs: str) -> np.ndarray:
        """Apply OCIO color space transform."""
        if not OCIO_AVAILABLE or self.ocio_config is None:
            return pixels
        
        if input_cs == output_cs or input_cs == "Raw" or output_cs == "Raw (No Conversion)":
            return pixels
        
        # Clean up color space names
        output_cs = output_cs.replace(" (No Conversion)", "")
        
        try:
            # Create processor
            processor = self.ocio_config.getProcessor(input_cs, output_cs)
            cpu_processor = processor.getDefaultCPUProcessor()
            
            # Ensure float32 for OCIO processing
            was_half = pixels.dtype == np.float16
            if was_half:
                pixels = pixels.astype(np.float32)
            
            # Apply transform
            if pixels.ndim == 3:
                # RGB or RGBA image
                height, width, channels = pixels.shape
                
                # OCIO expects RGB(A), handle accordingly
                if channels >= 3:
                    # Process RGB channels
                    img_flat = pixels.reshape(-1, channels)
                    cpu_processor.applyRGBA(img_flat) if channels == 4 else cpu_processor.applyRGB(img_flat[:, :3])
                    if channels == 3:
                        pixels = img_flat.reshape(height, width, channels)
                    else:
                        img_flat[:, :3] = img_flat[:, :3]
                        pixels = img_flat.reshape(height, width, channels)
            
            if was_half:
                pixels = pixels.astype(np.float16)
            
            return pixels
            
        except Exception as e:
            logger.exception("OCIO transform error: %s", e)
            return pixels
    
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
    
    def convert(self, input_path: str, settings: dict,
                progress_callback: Optional[Callable[[float, str], None]] = None) -> dict:
        """
        Convert an image file.
        
        Args:
            input_path: Path to input image
            settings: Conversion settings dict
            progress_callback: Callback(progress: 0-100, status: str)
        
        Returns:
            dict with 'success', 'output_path', 'error' keys
        """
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
        suffix = settings.get("suffix", "_converted")
        out_format = self.FORMATS.get(settings.get("format", "EXR"), "exr")
        
        output_name = f"{input_file.stem}{suffix}.{out_format}"
        output_path = os.path.join(output_dir, output_name)
        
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
                input_cs = self.detect_colorspace(input_path)
            
            output_cs = settings.get("output_colorspace", "ACEScg")
            
            if progress_callback:
                progress_callback(40, f"Converting: {input_cs} → {output_cs}")
            
            # Apply color transform
            pixels = self.apply_colorspace_transform(pixels, input_cs, output_cs)
            
            if progress_callback:
                progress_callback(60, "Preparing output...")
            
            # Create output spec
            bit_depth = settings.get("bit_depth", "16-bit Half Float")
            out_type = self.BIT_DEPTHS.get(bit_depth, oiio.HALF)
            
            out_spec = oiio.ImageSpec(spec.width, spec.height, spec.nchannels, out_type)
            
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
                write_ok = out_buf.write(output_path, oiio.FLOAT, "openexr")
                # Note: Full mipmap generation would require oiio.ImageBufAlgo.make_texture
            else:
                write_ok = out_buf.write(output_path)
            
            if not write_ok or out_buf.has_error:
                err = out_buf.geterror() or "Failed to write output"
                logger.error("OIIO write error for %s: %s", output_path, err)
                return {"success": False, "output_path": None, "error": err}
            
            # Calculate elapsed time
            total_elapsed = time.time() - start_time
            elapsed_str = self._format_time(total_elapsed)
            
            if progress_callback:
                progress_callback(100, f"✓ Complete! Time: {elapsed_str}")
            
            return {
                "success": True, 
                "output_path": output_path, 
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
