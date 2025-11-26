"""
Multi-Converter - Color Manager Module
"""
from typing import List, Optional, Tuple
from dataclasses import dataclass

try:
    import PyOpenColorIO as ocio
    OCIO_AVAILABLE = True
except ImportError:
    OCIO_AVAILABLE = False


@dataclass
class ColorSpaceInfo:
    """Information about a color space."""
    name: str
    family: str
    description: str
    encoding: str
    is_scene_referred: bool


class ColorManager:
    """Color management using OpenColorIO."""
    
    def __init__(self, config_path: Optional[str] = None):
        self.config = None
        self.config_path = config_path
        self._init_config()
    
    def _init_config(self):
        """Initialize OCIO configuration."""
        if not OCIO_AVAILABLE:
            return
        
        try:
            if self.config_path:
                self.config = ocio.Config.CreateFromFile(self.config_path)
            else:
                # Try environment variable first
                self.config = ocio.GetCurrentConfig()
        except Exception as e:
            print(f"Failed to load OCIO config: {e}")
            self.config = None
    
    def is_available(self) -> bool:
        """Check if OCIO is available and configured."""
        return OCIO_AVAILABLE and self.config is not None
    
    def get_config_description(self) -> str:
        """Get description of current OCIO config."""
        if not self.is_available():
            return "OCIO not available"
        
        try:
            return self.config.getDescription() or "No description"
        except Exception:
            return "Unknown config"
    
    def get_colorspaces(self) -> List[str]:
        """Get list of all color space names."""
        if not self.is_available():
            return []
        
        try:
            return [
                self.config.getColorSpaceNameByIndex(i)
                for i in range(self.config.getNumColorSpaces())
            ]
        except Exception:
            return []
    
    def get_colorspace_info(self, name: str) -> Optional[ColorSpaceInfo]:
        """Get detailed info about a color space."""
        if not self.is_available():
            return None
        
        try:
            cs = self.config.getColorSpace(name)
            if cs is None:
                return None
            
            return ColorSpaceInfo(
                name=cs.getName(),
                family=cs.getFamily() or "",
                description=cs.getDescription() or "",
                encoding=cs.getEncoding() or "",
                is_scene_referred=cs.isData() == False
            )
        except Exception:
            return None
    
    def get_display_views(self) -> List[Tuple[str, str]]:
        """Get list of (display, view) pairs."""
        if not self.is_available():
            return []
        
        try:
            pairs = []
            for i in range(self.config.getNumDisplays()):
                display = self.config.getDisplay(i)
                for j in range(self.config.getNumViews(display)):
                    view = self.config.getView(display, j)
                    pairs.append((display, view))
            return pairs
        except Exception:
            return []
    
    def get_roles(self) -> dict:
        """Get OCIO roles and their assigned color spaces."""
        if not self.is_available():
            return {}
        
        try:
            roles = {}
            for i in range(self.config.getNumRoles()):
                role = self.config.getRoleName(i)
                cs = self.config.getColorSpaceFromRole(role)
                if cs:
                    roles[role] = cs.getName()
            return roles
        except Exception:
            return {}
    
    def get_scene_colorspaces(self) -> List[str]:
        """Get color spaces suitable for scene-referred data (rendering)."""
        if not self.is_available():
            return ["ACEScg", "Linear Rec.709 (sRGB)", "ACES2065-1"]
        
        try:
            scene_cs = []
            for i in range(self.config.getNumColorSpaces()):
                cs_name = self.config.getColorSpaceNameByIndex(i)
                cs = self.config.getColorSpace(cs_name)
                if cs and not cs.isData():
                    # Check if it's scene-referred (linear-ish)
                    encoding = cs.getEncoding()
                    if encoding in ["scene-linear", "linear", ""]:
                        family = cs.getFamily()
                        if "ACES" in cs_name or "Linear" in cs_name or family == "ACES":
                            scene_cs.append(cs_name)
            return scene_cs if scene_cs else ["ACEScg", "Linear Rec.709 (sRGB)"]
        except Exception:
            return ["ACEScg", "Linear Rec.709 (sRGB)"]
    
    def get_texture_colorspaces(self) -> List[str]:
        """Get color spaces suitable for texture input (sRGB, etc.)."""
        if not self.is_available():
            return ["sRGB - Texture", "sRGB Encoded AP1 - Texture"]
        
        try:
            texture_cs = []
            for i in range(self.config.getNumColorSpaces()):
                cs_name = self.config.getColorSpaceNameByIndex(i)
                if "Texture" in cs_name or "sRGB" in cs_name:
                    texture_cs.append(cs_name)
            return texture_cs if texture_cs else ["sRGB - Texture"]
        except Exception:
            return ["sRGB - Texture"]
    
    def get_display_colorspaces(self) -> List[str]:
        """Get color spaces suitable for display output."""
        if not self.is_available():
            return ["sRGB - Display", "Rec.1886 Rec.709 - Display"]
        
        try:
            display_cs = []
            for i in range(self.config.getNumColorSpaces()):
                cs_name = self.config.getColorSpaceNameByIndex(i)
                if "Display" in cs_name:
                    display_cs.append(cs_name)
            return display_cs if display_cs else ["sRGB - Display"]
        except Exception:
            return ["sRGB - Display"]
    
    def create_processor(self, src_colorspace: str, dst_colorspace: str):
        """Create OCIO processor for color space conversion."""
        if not self.is_available():
            return None
        
        try:
            processor = self.config.getProcessor(src_colorspace, dst_colorspace)
            return processor.getDefaultCPUProcessor()
        except Exception as e:
            print(f"Failed to create processor: {e}")
            return None
    
    def create_display_processor(self, src_colorspace: str, 
                                  display: str, view: str):
        """Create OCIO processor for display transform."""
        if not self.is_available():
            return None
        
        try:
            processor = self.config.getProcessor(
                src_colorspace,
                display,
                view,
                ocio.TRANSFORM_DIR_FORWARD
            )
            return processor.getDefaultCPUProcessor()
        except Exception as e:
            print(f"Failed to create display processor: {e}")
            return None


# Singleton instance
_color_manager = None


def get_color_manager() -> ColorManager:
    """Get the global color manager instance."""
    global _color_manager
    if _color_manager is None:
        _color_manager = ColorManager()
    return _color_manager
