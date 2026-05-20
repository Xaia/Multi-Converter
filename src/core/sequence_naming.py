"""
Helpers for image-sequence output naming (FFmpeg frame patterns).
"""
from __future__ import annotations

import re
from pathlib import Path


def clamp_padding(value: int) -> int:
    try:
        padding = int(value)
    except (TypeError, ValueError):
        padding = 4
    return max(1, min(8, padding))


def frame_format_token(padding: int) -> str:
    """Return FFmpeg frame token, e.g. %04d."""
    return f"%0{clamp_padding(padding)}d"


def default_filename_template() -> str:
    return "{prefix}.{frame}"


def build_sequence_stem(settings: dict, input_stem: str, resolved_prefix: str | None = None) -> str:
    """Build the filename stem used before the frame number."""
    suffix = settings.get("suffix", "") or ""
    if resolved_prefix:
        return resolved_prefix
    return f"{input_stem}{suffix}"


def render_filename_template(
    template: str,
    *,
    basename: str,
    suffix: str,
    prefix: str,
    frame_token: str,
    ext: str,
) -> str:
    """Expand UI template tokens into a single filename pattern (no directory)."""
    text = (template or default_filename_template()).strip()
    text = text.replace("{basename}", basename)
    text = text.replace("{suffix}", suffix)
    text = text.replace("{prefix}", prefix)
    text = text.replace("{frame}", frame_token)
    text = text.replace("{ext}", ext)

    if frame_token not in text:
        if text.endswith("."):
            text = f"{text}{frame_token}"
        elif "." in text:
            base, _maybe_ext = text.rsplit(".", 1)
            if _maybe_ext.lower() == ext.lower():
                text = f"{base}.{frame_token}.{ext}"
            else:
                text = f"{text}.{frame_token}"
        else:
            text = f"{text}.{frame_token}"

    if not text.lower().endswith(f".{ext.lower()}"):
        if frame_token in text and not text.endswith(f".{ext}"):
            text = f"{text}.{ext}"
    return text


def build_sequence_output_pattern(
    output_dir: Path,
    input_stem: str,
    ext: str,
    settings: dict,
    resolved_prefix: str | None = None,
) -> str:
    """Build full FFmpeg output pattern path for a numbered image sequence."""
    padding = clamp_padding(settings.get("sequence_frame_padding", 4))
    frame_token = frame_format_token(padding)
    suffix = settings.get("suffix", "") or ""
    prefix = build_sequence_stem(settings, input_stem, resolved_prefix)

    template = settings.get("sequence_filename_template", "") or default_filename_template()
    filename = render_filename_template(
        template,
        basename=input_stem,
        suffix=suffix,
        prefix=prefix,
        frame_token=frame_token,
        ext=ext,
    )

    if "/" in filename or "\\" in filename:
        raise ValueError("Sequence filename template cannot contain path separators")

    return str(output_dir / filename)


def preview_sequence_filename(
    input_stem: str,
    ext: str,
    settings: dict,
    example_frame: int | None = None,
) -> str:
    """Human-readable example filename for UI preview."""
    padding = clamp_padding(settings.get("sequence_frame_padding", 4))
    frame_token = frame_format_token(padding)
    suffix = settings.get("suffix", "") or ""
    prefix = f"{input_stem}{suffix}"
    template = settings.get("sequence_filename_template", "") or default_filename_template()

    filename = render_filename_template(
        template,
        basename=input_stem,
        suffix=suffix,
        prefix=prefix,
        frame_token=frame_token,
        ext=ext,
    )

    if example_frame is None:
        example_frame = int(settings.get("sequence_start_frame", 1001))

    frame_str = str(example_frame).zfill(padding)
    return re.sub(r"%0\d+d", frame_str, filename)


def sequence_glob_name(pattern_path: str) -> str:
    """Convert FFmpeg output pattern filename to a glob expression."""
    name = Path(pattern_path).name
    return re.sub(r"%0\d*d", "*", name)


def sequence_exists(output_dir: Path, pattern_path: str) -> bool:
    """Return True if any files matching the sequence pattern already exist."""
    return any(output_dir.glob(sequence_glob_name(pattern_path)))
