"""
Helpers for launching external tools from both source and packaged builds.
"""
import os
import subprocess
import sys
from pathlib import Path


def build_external_tool_env(base_env: dict | None = None) -> dict:
    """
    Build an environment for external binaries (ffmpeg/ffprobe/etc.).

    In frozen builds (PyInstaller), PATH may contain the app's private runtime
    folders. Removing those entries avoids DLL resolution conflicts when
    launching third-party tools.
    """
    env = dict(base_env or os.environ)
    env.pop("PYTHONHOME", None)
    env.pop("PYTHONPATH", None)

    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass:
            try:
                meipass_path = Path(meipass).resolve()
            except Exception:
                meipass_path = None

            if meipass_path:
                cleaned_entries = []
                for entry in env.get("PATH", "").split(os.pathsep):
                    if not entry:
                        continue
                    try:
                        resolved = Path(entry).resolve()
                    except Exception:
                        cleaned_entries.append(entry)
                        continue

                    if resolved == meipass_path or meipass_path in resolved.parents:
                        continue
                    cleaned_entries.append(entry)

                env["PATH"] = os.pathsep.join(cleaned_entries)

    return env


def windows_creation_flags() -> int:
    """Return no-window creation flags on Windows, otherwise 0."""
    if os.name == "nt":
        return int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return 0

