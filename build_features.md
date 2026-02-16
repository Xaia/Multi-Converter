# Multi-Converter: Complete Feature Inventory

This document lists the currently implemented features in the app (UI, conversion engines, settings, and runtime behavior), based on the codebase.

## 1. Application Shell and Window
- Frameless main window with a custom draggable title bar.
- Custom window controls: minimize, maximize/restore, close.
- Startup window size is `1300x1190` with minimum size `1100x750`.
- Dark themed UI with custom styling for tabs, menus, lists, progress bars, and controls.
- Main content split into two resizable panes (left input pane, right settings pane).

## 2. Top Menu and Shortcuts
- File menu:
- `Open Files...` (`Ctrl+O`).
- `Open Folder...` (`Ctrl+Shift+O`).
- `Exit` (`Ctrl+Q`).
- Edit menu:
- `Clear All`.
- `Settings...`.
- Presets menu:
- Built-in video presets.
- Built-in image presets.
- User-saved presets (`My Presets`).
- Help menu:
- `About` dialog.

## 3. Input Management (Left Panel)
- Drag-and-drop file input area.
- Folder drop support (imports supported media files from dropped directories).
- Manual add files button.
- Clear all button.
- Removable file list with per-item metadata display:
- filename
- extension
- file size (human readable)
- Per-item colorspace indicator dot + label.
- File count display.
- Multi-select remove operation.

## 4. Supported Input File Types
- Video input:
- `.mp4`, `.mov`, `.avi`, `.mkv`, `.webm`
- Image input:
- `.exr`, `.jpg`, `.jpeg`, `.png`, `.tiff`, `.tif`

## 5. Per-File Colorspace Override Workflow
- Right-click context menu on each file list item.
- Options:
- `Auto-detect`
- Fixed common colorspaces: `ACEScg`, `ACES2065-1`, `sRGB - Texture`, `Linear Rec.709 (sRGB)`, `sRGB - Display`, `Raw`
- `Custom...` arbitrary colorspace name
- Overrides are stored by file path and injected into image conversion settings.

## 6. Video Tab Features

### 6.1 Output Modes
- `Video File`
- `Image Sequence`

### 6.2 Video File Mode Controls
- Output container: `MP4`, `WebM`, `MKV`, `MOV`, `AVI`.
- Video codec options (container-aware compatibility filtering).
- Audio codec options (container-aware compatibility filtering).
- Advanced audio controls (for re-encode modes):
- Audio bitrate (kbps)
- Audio sample rate (`Original`, `48000`, `44100`, `96000`)
- Audio channel layout (`Original`, stereo, mono, 5.1)
- Loudness normalization toggle (EBU R128 `loudnorm`)
- Quality mode selector:
- `CRF (Constant Quality)`
- `Bitrate`
- `Two-Pass` (UI option; currently follows non-CRF bitrate path)
- CRF slider.
- Bitrate spinbox (kbps).
- Encoder preset selector.
- Resolution selector:
- `Original`, `4K`, `1440p`, `1080p`, `720p`, `480p`, `Custom`.
- Frame-rate selector:
- `Original`, `60`, `30`, `24`, `25`, `29.97`, `23.976`.
- Hardware acceleration selector:
- `None (CPU)`, `NVIDIA NVENC`, `AMD AMF`, `Intel QSV`, `VAAPI`.

### 6.3 Image Sequence Mode Controls
- Focused mode UI hides unrelated video-file cards.
- Sequence output format:
- `JPEG`, `PNG`, `EXR`
- Output colorspace row shown for EXR sequence output.
- EXR defaults to `ACEScg` colorspace.
- Clip range mode:
- `Full Clip`
- `Time Range (seconds)`
- Start/End frame controls always enabled for sequence naming convention.
- Start frame default is `1001`.
- End frame auto-updates from source clip duration + effective FPS.
- Start/End time controls enabled when time-range mode is selected.
- Sequence output filename pattern uses 4-digit frame numbering:
- `name.suffix.%04d.ext`.

### 6.4 Sequence Naming/Suffix Behavior
- Video-file default suffix: `_converted`.
- Sequence default suffix:
- EXR: `_acescg`
- Non-EXR sequence: `_frames`

### 6.5 Video Quick Presets
- In-tab quick actions:
- `MOV -> EXR (ACEScg)`
- `MP4 -> EXR (ACEScg)`
- Presets set sequence mode, EXR format, ACEScg output CS, full clip range, and `_acescg` suffix.

### 6.6 Video Output Destination
- Output folder selector.
- Default output folder fallback: source file folder.

## 7. Image Tab Features

### 7.1 Output Modes
- `Image Files`
- `Video (Sequence -> MP4)`

### 7.2 Image Files Mode Controls
- Output formats: `EXR`, `JPEG`, `PNG`, `TIFF`.
- Bit depth options (format-aware):
- EXR: half/float
- JPEG: 8-bit
- PNG/TIFF: 8-bit/16-bit integer
- Compression options for EXR:
- `ZIP`, `PIZ`, `DWAA`, `DWAB`, `None`
- Color management:
- Input colorspace (`Auto-detect` + manual options)
- Output colorspace options
- OCIO config selector:
- `ACES 1.3 (System Default)`
- `Custom...` with browsable `.ocio` path
- Advanced path for OpenImageIO Python module directory.
- EXR options:
- Generate mipmaps toggle
- Tile size: `Scanline`, `32x32`, `64x64`, `128x128`, `256x256`
- JPEG options:
- Quality slider (1-100)
- PNG options:
- HDR tagging (`cICP`) toggle
- HDR preset selector:
- `BT.2100 PQ (BT.2020 primaries, full range)`
- `BT.2100 HLG (BT.2020 primaries, full range)`
- `sRGB (BT.709 primaries, full range)`
- Strip conflicting PNG chunks toggle (`sRGB/gAMA/cHRM/iCCP`)
- Image quick preset:
- `EXR(ACEScg) -> JPG`

### 7.3 Sequence -> Video Mode Controls
- Mode intended for image-sequence-to-MP4 conversion.
- Dedicated controls:
- FPS: `24`, `25`, `30`, `60`
- Codec: `H.264 (libx264)`, `H.265 (libx265)`
- Preset list from ultrafast to veryslow
- CRF slider
- In this mode, `Format`, `Bit Depth`, and `Compression` rows are hidden.
- Output suffix placeholder defaults to `_video`.

### 7.4 Image Output Destination
- Output folder selector.
- Default output folder fallback: source file folder.

## 8. Built-in Presets Menu

### 8.1 Built-in Video Presets
- YouTube 1080p
- YouTube 4K
- Web VP9
- High Quality Archive
- MOV -> EXR (ACEScg)
- MP4 -> EXR (ACEScg)

### 8.2 Built-in Image Presets
- EXR (ACEScg) -> JPG

### 8.3 User Presets
- Save current tab settings as named preset.
- Presets are stored in:
- `~/.config/multi-converter/presets`
- Output path is intentionally excluded from saved presets.
- Presets are loadable from the menu.

## 9. Settings Dialog Features

### 9.1 Tool Path Configuration
- FFmpeg executable path.
- OCIO config path.
- OpenImageIO Python module folder path.

### 9.2 Tool Availability Checks
- Live status indicators and status text for:
- FFmpeg executable validation (`-version` probe)
- OCIO availability/config validation
- OpenImageIO module availability validation
- Manual `Recheck Availability` button.

### 9.3 One-Click FFmpeg Toolchain Download
- `Download FFmpeg + FFprobe` button in Settings.
- Installs portable binaries into user config, not app package:
- `~/.config/multi-converter/tools/ffmpeg-auto`
- Supports platform-specific download plans:
- Windows x64
- Linux x86_64
- macOS (separate ffmpeg/ffprobe zip flow)
- Safe archive extraction checks.
- Auto-updates FFmpeg and FFprobe tool paths after install.

### 9.4 Color Space Auto-Detection Configuration
- Custom suffix maps by detected bit depth:
- 8-bit map
- 16-bit map
- 32-bit map
- Pattern token fields:
- `raw`, `lin_srgb`, `acescg`, `srgb_texture`
- Custom pattern lists (comma-separated) for the same categories.

### 9.5 Conversion Policy Controls
- Output collision policy:
- `Increment Filename`
- `Overwrite`
- `Skip Existing`
- Sequence gap handling policy:
- `Continue`
- `Hold Last`
- `Fail`
- Metadata policy:
- `Preserve`
- `Strip`
- Strict preflight toggle for warning-confirmation behavior.

### 9.6 Diagnostics and Update Preferences
- Toggle to show/hide Diagnostics actions in Help menu.
- Optional startup update check toggle.
- Configurable update-feed URL for update checks.

## 10. Color Auto-Detection Behavior
- Filename/name-hint-based colorspace detection.
- Optional bit-depth-aware custom suffix maps.
- User pattern and custom substring matching.
- Texture type heuristics:
- color-texture keywords
- data-texture keywords
- Raw-data regex fallback.
- ACES name fallbacks.
- Extension fallbacks.
- Videos default to `sRGB - Display` when no stronger signal exists.
- Colorspace-to-color mapping for list indicator dots.

## 11. Video Conversion Engine (FFmpeg)

### 11.1 Video File Conversion
- Container remux/encode path.
- Codec mapping from UI labels.
- Audio codec mapping with `No Audio` support.
- Audio bitrate/sample-rate/channel controls for re-encoded audio streams.
- Optional loudness normalization audio filter (`loudnorm`).
- MP4 faststart flag.
- Resolution scaling/padding.
- Optional FPS conversion.
- Metadata policy support (`Preserve` or `Strip`) for FFmpeg outputs.
- Output collision handling policy for both single-file and sequence outputs.

### 11.2 Quality/Rate Control
- CRF path for supported codecs.
- Bitrate path for non-CRF modes.
- Codec-specific tuning logic for:
- x264/x265
- VP9
- libaom AV1
- SVT-AV1

### 11.3 Hardware Encoding
- Optional mapping for:
- NVENC
- AMF
- QSV
- VAAPI
- Includes encoder-specific option tuning where applicable.

### 11.4 Video -> Image Sequence Extraction
- Supports JPEG/PNG/EXR output.
- Time-range extraction via `-ss`/`-t`.
- Sequence numbering uses configured start frame.
- Output naming includes 4-digit counter.
- EXR metadata includes `oiio:ColorSpace` when applicable.
- Frame-limit handling driven by clip duration/FPS logic.

### 11.5 Media Probing and GPU Capability Discovery
- Uses FFprobe JSON probing for streams/format.
- Utility methods to inspect available HW encoders/decoders/hwaccels.

### 11.6 Progress Reporting
- Parses FFmpeg stderr `time=` values.
- Reports percent, elapsed, ETA, and final completion state.

## 12. Image Conversion Engine (OIIO/OCIO + FFmpeg)

### 12.1 Image File Conversion
- Converts image files between EXR/JPEG/PNG/TIFF.
- Bit-depth conversion via OIIO.
- Colorspace transform using OCIO (when available/configured).
- Auto-detect input colorspace option.
- Output suffix auto-derived from output colorspace when suffix not provided.
- Existing colorspace suffixes are stripped from basename before output naming.
- Metadata policy support for image outputs (`Preserve` / `Strip`).
- Output collision handling policy (`Increment`, `Overwrite`, `Skip Existing`).

### 12.2 EXR-Specific Output Controls
- Compression option mapping.
- Tile size control.
- Optional `oiio:ColorSpace` metadata write.
- Optional mipmap generation flag/path.

### 12.3 JPEG-Specific Controls
- Compression quality setting.

### 12.4 PNG HDR Metadata Tagging
- Optional insertion of PNG `cICP` chunk.
- Preset-based colorimetry values.
- Optional stripping of conflicting PNG chunks.

### 12.5 Image Sequence -> MP4 Conversion
- Sequence grouping support from selected files.
- Can auto-expand to sibling frames when one numbered frame is selected.
- Sequence gap policy support:
- `Continue` (ignore missing frame numbers)
- `Hold Last` (duplicate previous frame to fill gaps)
- `Fail` (abort conversion when gaps are detected)
- Optional OIIO+OCIO preprocessing of frames before encode (especially EXR).
- FFmpeg encode to MP4 with configurable codec/preset/CRF/FPS.

## 13. Queue, Concurrency, and Progress Infrastructure
- Thread-safe job queue with job IDs and status lifecycle.
- Job types:
- VIDEO
- IMAGE
- Concurrent processing with `max_workers=2`.
- Supports adding single or multiple jobs.
- Supports cancelling/removing/clearing jobs.
- Aggregated overall progress computation.
- Queue-complete callback flow and per-job callbacks.
- Supports per-job cancel requests and cancel propagation into converters.
- Includes `Skipped` status for policy-based skip outcomes.

## 14. Job Monitoring Panel
- Dedicated Jobs panel in main window with live per-job rows.
- Per-job status and progress columns.
- Context actions:
- Retry selected failed/cancelled job
- Cancel selected pending/running job
- Open output folder
- Copy error text
- Batch actions:
- Retry all failed jobs
- Clear job history list
- Export last report

## 15. Conversion UX Flow and Feedback
- Convert button starts queued processing.
- Stop button interrupts queue processing.
- Progress bar and status text updates during conversion.
- Completion summary includes completed/failed counts.
- Elapsed time display on success.
- Failure dialog summarizes up to first 5 failures and points to log path.
- Profile-lock behavior during active conversion:
- disables preset/settings/input profile controls while queue runs
- unlocks when queue ends/stops
- Preflight validation before queue start:
- tool/path validation
- range validation
- policy validation
- optional warning confirmation in strict mode

## 16. Logging and Diagnostics
- Rotating file logger (`~/.config/multi-converter/logs/app.log`).
- Console logging at INFO and file logging at DEBUG.
- Exceptions in conversion paths are logged with stack traces.
- Diagnostics dialog (Help menu):
- app/runtime/tool snapshot
- queue stats snapshot
- log file location
- copy diagnostics text
- Optional startup/manual update checks via configured update feed URL.

## 17. Reports
- Exportable conversion report (JSON or CSV).
- Report includes:
- job id
- input path
- output path
- status
- error/message
- per-job timestamps
- run summary totals

## 18. Persistence and Config Files
- App settings file:
- `~/.config/multi-converter/settings.json`
- Presets directory:
- `~/.config/multi-converter/presets`
- Tool download directory:
- `~/.config/multi-converter/tools/ffmpeg-auto`
- Settings persisted:
- tool paths
- color detection settings
- conversion policy settings
- diagnostics/update settings

## 19. About Dialog
- Built-in About window with app name/version and high-level capabilities.
