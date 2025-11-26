# Plan: Multi-Converter Tool for Video & Images

A modern desktop app built with **Python** (using PyQt6 for GUI) that wraps **FFmpeg**, **OpenImageIO**, and **OpenColorIO** for professional-grade video and image conversion with color management, HDR support, and ACES workflows.

## Steps

1. **Set up Python project** with virtual environment, install dependencies (PyQt6, ffmpeg-python, opencolorio, pillow, numpy, pyperclip). Note: OpenImageIO Python bindings are available from system build.

2. **Implement video conversion module** using ffmpeg-python for encode/decode to/from MP4, WebM with codecs (H.264, H.265, VP9, AV1) and different quality options (CRF presets, bitrate control).

3. **Implement image conversion module** using PyOpenImageIO for EXR conversion to ACES, JPG/TIFF to ACES EXR, EXR mip mapping, and EXR (ACES and non-ACES) to display sRGB JPGs with color space handling.

4. **Add color management via PyOpenColorIO** for sRGB, Rec.709, Rec.2020, ACEScg conversions, LUT application, and gamma/transfer function handling (sRGB, Linear, PQ, HLG).

5. **Build the job queue system** in Python with threading/multiprocessing for batch processing with progress visualization, ETA, and concurrent worker management.

6. **Create HDR tagging & tone mapping UI** exposing HDR10 metadata (MaxCLL, MaxFALL), HDR↔SDR tone mapping, and Dolby Vision/HLG options.

## Additional Feature Ideas

| Category | Features |
|----------|----------|
| **Video** | Deinterlacing, stabilization, noise reduction, audio normalization (EBU R128), hardware acceleration (NVENC/AMF/QSV) |
| **Image** | RAW format support, JPEG XL/HEIC/AVIF, thumbnail preview, before/after color comparison |
| **Workflow** | Watch folders for automated processing, preset templates (YouTube/Vimeo/Instagram), proxy generation, timecode handling |
| **UI/UX** | Dark/light themes, keyboard shortcuts, conversion history (SQLite), real-time preview window |
| **Pro** | ACES config selector, 3D LUT preview, EDL/XML export, frame-accurate trimming |

## Further Considerations

1. **GUI framework?** PyQt6 (powerful, modern) / CustomTkinter (easy) / Tkinter (built-in) — recommend **PyQt6** for clean, minimalistic UI with excellent drag-and-drop support.

2. **OIIO/OCIO integration approach?** Direct Python bindings (PyOpenImageIO, PyOpenColorIO) — already available, no compilation needed.

3. **Packaging strategy?** PyInstaller for standalone executable / cx_Freeze / distribution via pip — recommend **PyInstaller** for cross-platform binaries.
