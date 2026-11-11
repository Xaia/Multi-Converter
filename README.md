# Multi-Converter

A modern desktop conversion tool for **video, image sequences, and still images** built with **Python + PyQt6**.

Multi-Converter is designed for workflows that go beyond simple format conversion. It combines a clean desktop UI with practical production features like **video ↔ image sequence conversion**, **OCIO-aware image transforms**, **EXR/JPG/PNG/TIFF support**, **batch queueing**, **per-file colorspace overrides**, and **artist-friendly presets**.

---

## Overview

Multi-Converter helps you convert:

- **Video files** into other video formats
- **Video files** into **image sequences**
- **Image files** into other image formats
- **Image sequences** into **MP4 video**

It is especially useful for workflows involving:

- content creation
- review exports
- look development
- comp / lighting / post workflows
- EXR and ACES-based pipelines
- quick batch conversion tasks

---

## Features

### Video conversion
- Convert between common video containers:
  - MP4
  - MOV
  - MKV
  - AVI
  - WebM
- Choose video and audio codecs
- CRF, bitrate, and two-pass style quality controls
- Resolution presets:
  - Original
  - 4K
  - 1440p
  - 1080p
  - 720p
  - 480p
  - Custom
- Frame rate conversion
- Hardware acceleration options:
  - NVIDIA NVENC
  - AMD AMF
  - Intel QSV
  - VAAPI
- Audio options:
  - bitrate
  - sample rate
  - channel layout
  - loudness normalization
- Metadata preserve/strip policy
- Output collision handling:
  - increment filename
  - overwrite
  - skip existing

### Video to image sequence
- Convert video into:
  - JPEG sequence
  - PNG sequence
  - EXR sequence
- Full clip or time-range extraction
- Start / end frame controls
- Custom suffix support
- Default EXR output colorspace support
- Built-in quick presets:
  - `MOV -> EXR (ACEScg)`
  - `MP4 -> EXR (ACEScg)`

### Image conversion
- Import defaults: EXR stills select JPEG with the ACES SDR display view;
  ordinary stills select PNG, with data maps kept raw. Video clips select the
  Video tab and numbered sequences select MP4. Adding more files of the same
  kind preserves your chosen settings, and the Edit tab stays selected.
- Convert between:
  - EXR
  - JPEG
  - PNG
  - TIFF
- Bit depth handling by format
- EXR compression support:
  - ZIP
  - PIZ
  - DWAA
  - DWAB
  - None
- EXR tile size options
- Optional mipmap generation
- JPEG quality control
- PNG HDR tagging support (`cICP`)
- Strip conflicting PNG metadata chunks when needed

### Image sequence to video
- Convert image sequences into MP4
- SDR sRGB and Rec.709 exports use 16-bit RGB intermediate frames, explicit
  BT.709 RGB-to-YCbCr conversion, limited video range, and matching color tags.
  Other display encodings require a separate HDR/wide-gamut video workflow.
- Sequence grouping support
- Optional auto-expansion when selecting one frame from a numbered sequence
- Gap handling policies:
  - Continue
  - Hold Last
  - Fail
- Configurable FPS, codec, preset, and CRF

### Color management
- Input colorspace auto-detection
- `acescg` in a filename takes precedence over metadata during auto-detection;
  manual input selection and per-file overrides remain authoritative.
- Manual input colorspace override
- Per-file colorspace overrides
- Output colorspace selection
- OCIO config support
- ACES-oriented workflows
- EXR metadata colorspace tagging where applicable

### Workflow and UI
- Dark themed PyQt6 interface
- Drag-and-drop file input
- Folder import support
- Batch queue with concurrent job processing
- Job retry / cancel / history actions
- Output folder browsing
- Progress tracking with ETA
- Exportable reports (JSON / CSV)
- Built-in presets plus user-saved presets
- Settings dialog with live tool availability checks

### Tooling and diagnostics
- FFmpeg path management
- Optional FFmpeg + FFprobe download flow
- OpenImageIO path configuration
- OCIO path/config setup
- Diagnostics panel
- Rotating application logs
- Update-feed support

---

## Supported file types

### Video input
- `.mp4`
- `.mov`
- `.avi`
- `.mkv`
- `.webm`

### Image input
- `.exr`
- `.jpg`
- `.jpeg`
- `.png`
- `.tiff`
- `.tif`

---

## Tech stack

- **Python**
- **PyQt6**
- **FFmpeg**
- **OpenImageIO**
- **OpenColorIO**
- **NumPy**
- **Pillow**

---

## Requirements

Install Python dependencies from `requirements.txt`:

```bash
pip install -r requirements.txt
```

Current dependencies:

- `PyQt6>=6.5.0`
- `ffmpeg-python>=0.2.0`
- `pillow>=10.0.0`
- `numpy>=1.24.0`
- `pyperclip>=1.8.0`
- `OpenImageIO>=2.5.11.0`
- `opencolorio>=2.3.0`

### External tools
For full functionality, you may also need:

- **FFmpeg / FFprobe**
- **OpenImageIO**
- **OpenColorIO config**

The app includes settings for configuring these paths and checking whether they are available.

---

## Installation

### 1. Clone the repository
```bash
git clone https://github.com/Xaia/Multi-Converter.git
cd Multi-Converter
```

### 2. Create and activate a virtual environment
#### Windows
```bash
python -m venv .venv
.venv\Scripts\activate
```

#### macOS / Linux
```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install dependencies
```bash
pip install -r requirements.txt
```

### 4. Run the app
```bash
python main.py
```

### Build a standalone app (Windows / Linux)

With your virtual environment activated, run from the repository:

```bash
python build.py
```

The script installs the app dependencies and PyInstaller, bundles the OCIO config
and icon, and creates a folder containing the executable and its dependencies:

- Windows: `dist/windows/Multi-Converter/Multi-Converter.exe`
- Linux: `dist/linux/Multi-Converter/Multi-Converter`

Build on each target OS: run on Windows for the Windows app, and on Linux for the
Linux app. On Linux, build on the oldest distribution you intend to support.
Share the entire `Multi-Converter` output folder, including `_internal`.
The target computer needs FFmpeg and FFprobe on PATH or configured in app Settings;
Linux also needs the system libraries required by Qt (such as X11/XCB or Wayland).

For later builds, skip dependency installation with `python build.py --skip-install`.
Use `python build.py --dist path/to/output` to choose a different output directory.

---

## Usage

### Basic workflow
1. Launch the app
2. Drag files or folders into the input panel
3. Choose either the **Video** or **Image** tab
4. Select conversion settings
5. Choose an output folder
6. Click **Convert**
7. Monitor progress in the jobs panel

### Typical use cases

#### Convert video to another video format
- Add one or more video files
- Select **Video File**
- Choose container, codec, resolution, and quality settings
- Start conversion

#### Convert video to EXR sequence
- Add a video file
- Switch to **Image Sequence**
- Choose **EXR**
- Set frame range or full clip
- Use `MOV -> EXR (ACEScg)` or `MP4 -> EXR (ACEScg)` for fast setup

#### Convert EXR to JPG
- Add EXR images
- Open the **Image** tab
- Select JPG output
- Optionally use the built-in preset:
  - `EXR (ACEScg) -> JPG`

#### Convert image sequence to MP4
- Add one or more numbered frames
- Use **Video (Sequence -> MP4)** in the Image tab
- Choose FPS, codec, preset, and CRF
- Export to MP4

---

## Presets

### Built-in video presets
- YouTube 1080p
- YouTube 4K
- Web VP9
- High Quality Archive
- MOV -> EXR (ACEScg)
- MP4 -> EXR (ACEScg)

### Built-in image presets
- EXR (ACEScg) -> JPG

### User presets
You can save your own presets and reload them later.

Preset storage location:
- `~/.config/multi-converter/presets`

---

## Settings and configuration

The settings dialog allows you to configure:

- FFmpeg executable path
- OCIO config path
- OpenImageIO Python module path
- output collision policy
- sequence gap handling policy
- metadata policy
- strict preflight behavior
- diagnostics visibility
- update-check preferences

### Stored configuration
Settings are stored in:

- `~/.config/multi-converter/settings.json`

Other app data locations:
- presets: `~/.config/multi-converter/presets`
- logs: `~/.config/multi-converter/logs/app.log`
- downloaded tools: `~/.config/multi-converter/tools/ffmpeg-auto`

---

## Project structure

```text
Multi-Converter/
├── main.py
├── requirements.txt
├── CHANGELOG.md
├── features.md
├── build_features.md
├── future_features.md
├── icon.png
├── assets/
├── scripts/
├── src/
└── tmp/
```

---

## Highlights for production-style workflows

This project already includes a strong foundation for artist and pipeline-oriented work:

- ACES / OCIO-aware image handling
- EXR conversion options
- per-file colorspace overrides
- queue-based processing
- conversion reports
- diagnostics and logging
- timeline-based clip range selection
- sequence naming with frame numbering
- tool validation inside the app

That makes it useful not only as a general converter, but also as a base for more advanced studio-friendly tooling.

---

## Roadmap ideas

Potential future improvements include:

- flexible sequence naming templates
- OCIO-correct preview transforms
- timeline filmstrip and waveform
- pre-flight summary before conversion
- bundled FFmpeg in packaged builds
- ProRes / DNx presets
- folder-tree batch conversion
- watch folder workflows
- LUT / CDL support
- HDR metadata for video exports
- ACES 2.x config options

See:
- `features.md`
- `build_features.md`
- `future_features.md`

for more notes and planning details.

---

## Development

If you want to work on the app locally:

```bash
python main.py
```

The app entry point is:

- `main.py`

Main implementation code lives under:

- `src/`

---

## Changelog

Project changes are tracked in:

- `CHANGELOG.md`

---

## Contributing

Contributions, bug reports, and feature suggestions are welcome.

Suggested contribution flow:

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Test locally
5. Open a pull request

If you are planning a larger feature, opening an issue first is a good idea.

---

## License

Add your preferred license here.

If you have not chosen one yet, consider:
- MIT
- Apache-2.0
- GPL-3.0

---

## Acknowledgements

This project is powered by excellent open-source tools including:

- FFmpeg
- OpenImageIO
- OpenColorIO
- PyQt6

---

## Status

Current app version in `main.py`:
- `0.1.0`

This project is already feature-rich and has a solid base for continued expansion into a more advanced media and pipeline conversion tool.
