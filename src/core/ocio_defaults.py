"""
Helpers for resolving bundled/default OCIO config paths.
"""
import sys
from pathlib import Path
from typing import Optional


BUNDLED_OCIO_RELATIVE = Path("assets") / "ocio" / "ACES-1.3" / "config.ocio"


def get_bundled_ocio_config_path() -> Optional[Path]:
    """
    Return bundled OCIO config path if present.

    Works in both source runs and PyInstaller builds.
    """
    search_roots = []

    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass:
            search_roots.append(Path(meipass))
        exe_parent = Path(sys.executable).resolve().parent
        search_roots.append(exe_parent)
        search_roots.append(exe_parent / "_internal")

    # Source tree root from src/core/...
    search_roots.append(Path(__file__).resolve().parents[2])

    seen = set()
    for root in search_roots:
        key = str(root)
        if key in seen:
            continue
        seen.add(key)
        candidate = root / BUNDLED_OCIO_RELATIVE
        if candidate.exists():
            return candidate

    return None

