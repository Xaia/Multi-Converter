<div align="center">

<img src="assets/icons/icon.svg" alt="Multi-Converter" width="96" height="96" />

# Multi-Converter

**Fast native video, image sequence, EXR/ACES & quick-edit desktop tool**  
Built with **Rust**, **egui / wgpu**, native **OpenEXR 3.3**, native **OpenColorIO 2.5**, and **FFmpeg**.

[![Latest Release](https://img.shields.io/badge/release-v0.4.0-4f7bb7)](https://github.com/Xaia/Multi-Converter/releases/latest)
[![Website](https://img.shields.io/badge/website-multiconverter.xaia.ovh-10b981)](https://multiconverter.xaia.ovh/)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux-383c47)](https://github.com/Xaia/Multi-Converter/releases/latest)
[![License](https://img.shields.io/badge/license-MIT-64748b)](LICENSE)

[**Download v0.4.0**](https://github.com/Xaia/Multi-Converter/releases/latest) · [**Website**](https://multiconverter.xaia.ovh/) · [**Legacy Python Branch**](https://github.com/Xaia/Multi-Converter/tree/python-legacy)

</div>

---

## Screenshots

### Video Tab — Conversion, Clip Range & Preview
![Multi-Converter Video Tab](assets/screenshots/video-tab.jpg)

### Image Tab — EXR, ACES/OCIO & Sequence → MP4
![Multi-Converter Image Tab](assets/screenshots/image-tab.jpg)

### Quick Edit Tab — Fast Cut, Trim, Audio Sync & Assemble
![Multi-Converter Quick Edit Tab](assets/screenshots/quick-edit-tab.jpg)

---

## What It Does

Multi-Converter replaces bloated multi-tool pipelines with one fast, artist-friendly app:

| Workflow | Description |
|---|---|
| **Video ↔ Video** | Convert between `MP4`, `MOV`, `MKV`, `AVI`, and `WebM` with CRF, Bitrate, or Two-Pass encoding, HW acceleration (`NVENC`, `AMF`, `QSV`, `VAAPI`), scaling, FPS conversion, and audio controls. |
| **Video → Image Sequence** | Extract frames directly to **EXR** (native **DWAA** default + DWAB/ZIP/PIZ/RLE/None with OCIO), `PNG`, or `JPEG` with interactive filmstrip/waveform clip trimming. |
| **Image ↔ Image** | Convert `EXR`, `JPEG`, `PNG`, and `TIFF` with native OpenColorIO 2.5 transforms, strict `displayWindow` normalization, tiled EXR mipmaps, and PNG HDR `cICP` tagging. |
| **Image Sequence → MP4** | Zero-temp-file parallel `rayon` pipeline streaming `rgb48le` directly into FFmpeg with explicit BT.709 limited-range color tags and sequence gap handling. |
| **Quick Edit** | Lightweight single-track clip editor with real-time audio-synced playback (`cpal` + `ringbuf`), OCIO 3D LUT viewport previews, filmstrip/waveform strip, Auto-Split Shots, and single-pass joined or per-shot export. |

---

## Key Features

### Color Management & OpenEXR
- **Native OpenEXR 3.3.2 & OpenColorIO 2.5.1** linked via a thin C++ `cxx` bridge — no external Python or OIIO install required.
- **DWAA compression by default** for EXR exports across all tabs (selectable: `DWAA`, `DWAB`, `ZIP`, `PIZ`, `RLE`, `None`) with adjustable DWA level.
- **No stretched EXR edges** — `displayWindow` normalization crops overscan and zero-fills cropped `dataWindow` bounds on every read.
- **Native tiled mipmap generation** (`MIPMAP_LEVELS`) for EXR outputs.
- **Built-in ACES 2.0 CG & Studio configs** (OpenColorIO 2.5 `v4.0.0`) alongside bundled **ACES 1.3** and custom `.ocio` configs, with explicit **Display View Transform** selection (SDR 100 nits, HDR 500–4000 nits, Un-tone-mapped) and GPU 3D LUT / HDR f32 viewport previews.
- **Smart auto-detection** — `acescg` filename precedence, chromaticities matching, data-map raw preservation, Shift/Ctrl multi-select, and per-file `Custom…` colorspace overrides.
- **EXR Header Inspector** — right-click any `.exr` in the file list to inspect `displayWindow`, `dataWindow`, compression, bit depth, channels, and chromaticities.
- **PNG HDR `cICP` tagging** — pure-Rust chunk injection for `BT.2100 PQ` and `BT.2100 HLG` with conflicting metadata removal.

### Quick Edit (Simple & Fast)
Designed for **quick, dirty edits** — not a bloated NLE:
- Real-time **audio + video synced playback** (`cpal` + `ringbuf` master clock + `wgpu` GPU viewport).
- Single-track timeline with **filmstrip thumbnails**, **audio waveforms**, left/right trim grips, drag-to-reorder, and a pink **Sequence OUT** marker.
- Fast keyboard shortcuts:

| Shortcut | Action |
|---|---|
| `Space` | Play / Pause |
| `←` / `→` (or `,` / `.`) | Step -1 / +1 frame |
| `I` / `O` | Trim active clip In / Out to playhead |
| `S` (or `Ctrl+K`) | Split clip at playhead |
| `Shift+O` | Set Sequence OUT marker to playhead |
| `Ctrl+Z` / `Ctrl+Shift+Z` (or `Ctrl+Y`) | Undo / Redo |
| `Delete` / `Backspace` | Remove selected clip |

- **Auto-Split Shots** modal (`sh0010`, `sh0020`, …) with inline **Shot List** for fast renaming and jumping.
- **Single-pass FFmpeg `filter_complex` export** for joined MP4s (no temp intermediate encodes) and per-clip shot export (`MP4`, `EXR DWAA ACEScg`, `PNG`, `JPEG`).

### Batch Queue, Presets & Settings
- Concurrent job queue with configurable parallel workers, **Preflight checks**, **Retry Job / Retry Failed**, **Cancel**, **Open Output Folder**, and **Copy Error**.
- Live `P / R / C / F / S / X` job summary counters, blue→green gradient progress bar, completion banner, and automatic **Conversion Errors** summary modal.
- Exportable **JSON** and **CSV** conversion reports.
- Built-in & user-saved presets stored in `~/.config/multi-converter/presets/`.
- Editable **Colorspace Auto-Detection Rules** (8/16/32-bit suffix maps, patterns, custom tokens) in **Settings**.
- Rotating log file at `~/.config/multi-converter/logs/app.log`.

---

## Downloads

Grab the latest portable build from [**GitHub Releases**](https://github.com/Xaia/Multi-Converter/releases/latest):

| Platform | Package | How to Install / Run |
|---|---|---|
| **Windows (x64)** | `Multi-Converter-Windows-x64.zip` | Extract and run `Multi-Converter.exe` |
| **Linux (Universal)** | `Multi-Converter-0.4.0-x86_64.AppImage` | `chmod +x Multi-Converter-*.AppImage && ./Multi-Converter-*.AppImage` |
| **Debian / Ubuntu / Mint** | `multi-converter_0.4.0_amd64.deb` | `sudo apt install ./multi-converter_0.4.0_amd64.deb` |
| **Fedora / RHEL / openSUSE** | `multi-converter-0.4.0-1.x86_64.rpm` | `sudo dnf install ./multi-converter-0.4.0-1.x86_64.rpm` |
| **Arch / Manjaro / CachyOS** | `multi-converter-0.4.0-1-x86_64.pkg.tar.zst` | `sudo pacman -U ./multi-converter-0.4.0-1-x86_64.pkg.tar.zst` |
| **Linux (Portable)** | `Multi-Converter-Linux-x64.tar.gz` | Extract and run `./run-multi-converter.sh` |

> **Requirement:** **FFmpeg** and **FFprobe** must be on your `PATH`, or configured under **Edit → Settings**.

---

## Build from Source

### Prerequisites
- **Rust toolchain** (`rustup` / `cargo`, edition 2021)
- **CMake + C++17 compiler** (Visual Studio Build Tools on Windows; `g++`, `ninja`, ALSA/X11/Wayland/Vulkan dev headers on Linux)
- **FFmpeg & FFprobe**

### 1. Clone the repository
```bash
git clone https://github.com/Xaia/Multi-Converter.git
cd Multi-Converter
```

### 2. Build native OpenEXR + OpenColorIO SDKs (once)
**Windows (PowerShell):**
```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_native_deps.ps1
```

**Linux:**
```bash
bash scripts/build_native_deps.sh
```

### 3. Test & Run
```bash
cargo test --workspace
cargo run --release -p mc-app
```

### 4. Package a Portable Build
**Windows (PowerShell):**
```powershell
powershell -ExecutionPolicy Bypass -File scripts\package_windows.ps1 -CreateZip
```

**Linux:**
```bash
bash scripts/package_linux.sh
```

---

## Project Structure

```text
Multi-Converter/
├── Cargo.toml
├── crates/
│   ├── mc-native/        # cxx C++ bridge to OpenEXR 3.3 & OpenColorIO 2.5
│   ├── mc-core/          # Conversion pipelines, sequence grouping, preflight, job queue
│   ├── mc-edit/          # Quick-edit timeline, synced audio/video playback, FFmpeg export
│   └── mc-app/           # egui + wgpu desktop UI & GPU viewport shader
├── assets/
│   ├── icons/            # New MC monogram SVG icons
│   ├── ocio/ACES-1.3/    # Bundled ACES 1.3 OCIO config & LUTs
│   └── screenshots/      # App screenshots
├── scripts/              # Native SDK build & Windows/Linux packaging scripts
├── icon.png
└── CHANGELOG.md
```

---

## Tech Stack

- **Rust** (`egui` / `wgpu` via `eframe`, `rayon`, `fast_image_resize`, `cpal`, `ringbuf`)
- **OpenEXR 3.3.2** & **OpenColorIO 2.5.1** (native C++ FFI via `cxx`)
- **FFmpeg / FFprobe**

## Previous Python Version

The original Python/PyQt6 implementation is preserved on the [`python-legacy`](https://github.com/Xaia/Multi-Converter/tree/python-legacy) branch.
