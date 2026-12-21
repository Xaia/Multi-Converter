# Changelog

All notable changes to Multi-Converter are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.4.0] - 2026-12-21

### Added

- **Built-in ACES 2.0 CG & Studio OCIO 2.5 support:**
  - Official OpenColorIO 2.5 built-in configs (`ocio://cg-config-v4.0.0_aces-v2.0_ocio-v2.5` as default and `ocio://studio-config-v4.0.0_aces-v2.0_ocio-v2.5` with camera log spaces like ARRI LogC3/C4, RED Log3G10, Sony S-Log3, Apple Log, Canon Log), alongside bundled **ACES 1.3** and custom `.ocio` files.
  - Explicit **Display View Transform** selector in the Image tab (e.g. `ACES 2.0 - SDR 100 nits (Rec.709)`, `ACES 2.0 - HDR 500/1000/2000/4000 nits`, `Un-tone-mapped`).
  - Dynamic OCIO colorspace and display menus across Image, Video, Quick Edit, and the searchable Custom Colorspace Override picker.
- **Quick Edit ImageSequence export & HDR EXR playback:**
  - Full `ImageSequence` support for single-pass joined MP4 export and per-shot MP4/EXR/PNG/JPEG export (with sanitized shot names, selectable EXR compression, and `First Frame #` numbering).
  - Full-precision `f32` OCIO preview transforms for EXR viewport frames and filmstrip thumbnails (eliminates HDR > 1.0 highlight clipping and dark linear thumbnails).
- **Workflow & UX improvements:**
  - `auto_expand_sequence` setting to automatically expand sibling numbered frames on import.
  - Multi-select right-click colorspace overrides across all selected files.
  - **Open Output Folder** button beside the green `✓ Done` completion banner.
  - `.mxf` and `.m4v` support in file pickers, plus adjustable `DWA Level` for Video → EXR.

### Fixed

- **Windows Unicode EXR paths:** Open EXR files via `MultiByteToWideChar` + `Imf::StdOFStream`/`Imf::StdIFStream` so non-ASCII filenames read and write cleanly on Windows.
- **Video scrubber & range bugs:** Fixed `clamp(i + 0.05, dur)` panic, throttled FFmpeg scrub requests (`75ms`), preserved 16:9 preview aspect ratio, stopped infinite repaint loops, and decoupled `FrameRange` (1-based clip frames) from `sequence_start_frame` (`1001` output numbering).
- **Video encoding fixes:** Fixed `libx265` Two-Pass parameters (`-x265-params`), Linux VAAPI device & `hwupload` filter, and wired actual FPS, DWA level, and active OCIO config into Video → EXR extraction.
- **Color pipeline fixes:** Fixed `srgb_rec709_scene` alias mapping, added 1-channel monochrome OCIO transforms, fixed UTF-8/dotted-stem panic in `strip_colorspace_suffix`, accepted both `=` and `:` in custom suffix maps, stopped forcing `emissive` maps to `Raw`, and surfaced OCIO load errors in the job queue.
- **UI polish:** Buffered Settings edits in a draft so **Cancel** properly reverts changes, wired Quick Edit undo snapshots on inspector trims and timeline drags, replaced full image decoding on Quick Edit import with fast header/dimension probing, cleaned up Diagnostics output, and added `$ORIGIN/lib` Linux RPATH.

---

## [0.3.0] - 2026-12-21

- Rewrote Multi-Converter in **Rust + egui/wgpu** with native **OpenEXR 3.3.2** (DWAA default, tiled mipmaps, `displayWindow` normalization), **OpenColorIO 2.5.1**, real-time audio-synced **Quick Edit** (`cpal` + `ringbuf`), and new **MC** monogram app icons. Legacy Python version preserved on `python-legacy`.

---

## [0.2.0] - 2026-05-20

### Added

#### Edit tab — Cut Shots & Assemble

- **Edit** as a third main tab with **Cut Shots** and **Assemble** submodes (segment bar below main tabs).
- **Cut Shots**: load a source take, set in/out on the timeline, build a shot list, and export segments to `{source folder}/Edit/`.
- **Create Shots** dialog with auto naming (`sh0010` → `sh0020` → … + count), frames/seconds per shot, or fill source evenly.
- **Send Shots to Assemble** to load exported clips into the assembly timeline.
- **Assemble**: multi-clip timeline synced from the main file list; drag to reorder; trim per clip (handle + inspector).
- **Default frames per clip** when loading from the file list.
- **Sequence OUT** marker on the ruler — export and playback end at the chosen point (no black past used clips).
- Horizontal timeline scroll when clips exceed the viewport width.
- Default assemble output: `{first clip folder}/Edit/assembly.mp4`.
- **Run Edit** queues cut jobs (one per shot) or a single assemble job via `JobType.EDIT` and `EditConverter`.

#### UI & theme

- Shared theme module (`app_theme.py`): slim scrollbars (vertical and horizontal), scroll areas, dialog forms, message boxes.
- Borderless dialogs with custom title bars (`frameless_dialog.py`): Create Shots, Settings, Diagnostics.
- Global chrome stylesheet applied at application startup.

### Changed

- Assemble timeline uses a fixed scale (32 px/s) instead of fit-to-width, so only the edited clip changes width.
- Edit segment bar lives in the main window to avoid overlapping Video / Image / Edit tabs.
- Assemble uses the left file list as the clip source (no separate media pool column).

### Fixed

- Assemble export creates the output parent folder (e.g. `Edit/`) before FFmpeg runs.
- Clip trim can be extended again after shortening to minimum length.
- Timeline no longer makes other clips appear longer when one clip is trimmed.
- Assemble output path auto-fills on load, validate, and export.
- Shot table and assemble timeline: reliable selection, **Remove**, and **Delete** / **Backspace**.
- Export respects per-clip durations and sequence OUT (trimmed segments, no full-file concat past OUT).

### Build

- Windows onedir build via `scripts/build_windows.ps1` → `dist/Multi-Converter/Multi-Converter.exe`.

### Known limitations

- Assemble preview uses FFmpeg frame grabs (not full OCIO display transform).
- FFmpeg is not bundled by default; configure path in Settings.
- Removing a clip from the assemble timeline does not remove it from the main file list.

---

## [0.1.0] - Initial release

- Video conversion (MP4, WebM, MKV, MOV, AVI; H.264/H.265 and related options).
- Image conversion with OpenColorIO / OpenImageIO (EXR, JPG, PNG, TIFF).
- Drag-and-drop input, per-file colorspace overrides, presets, job queue.
- Frameless main window with custom title bar.
- Timeline in/out for video and image sequence export.
- Settings, diagnostics, and preflight checks.

[0.2.0]: https://github.com/your-org/Multi-Converter/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/your-org/Multi-Converter/releases/tag/v0.1.0


Here are draft **release notes** and **patch notes** you can paste into `CHANGELOG.md`, a GitHub release, or internal docs. Version is suggested as **0.2.0** (Edit tab is a major addition); bump to **0.1.1** if you treat it as a small patch on 0.1.0.

---

## Multi-Converter 0.2.0 — Release notes

### Edit tab — cut shots & assemble sequences

Multi-Converter now includes a film-style **Edit** workflow alongside Video and Image conversion.

**Cut Shots** — Split one long take into named shots:
- Load a source video, set in/out on the timeline, and build a shot list
- **Create Shots** dialog with auto naming (`sh0010` → `sh0020` → … + count)
- Length per shot: frames, seconds, or fill source evenly
- Export shots to `{source folder}/Edit/` (created automatically)
- **Send Shots to Assemble** to load exported clips into the assembly timeline

**Assemble** — Join ordered clips into one video:
- Timeline built from the **main file list** (left panel) — drag to reorder
- Per-clip trim (right edge + inspector duration/frames)
- **Default frames per clip** when syncing from the file list
- **Sequence OUT** marker — export and playback end at your chosen point (no extra black past clips)
- Horizontal scroll when the timeline is wider than the window
- Default output: `{first clip folder}/Edit/assembly.mp4`

**Run Edit** runs cut jobs (one per shot) or a single assemble job via the existing job queue.

### UI consistency

- Unified slim scrollbars (vertical and horizontal) across the app
- **Borderless dialogs** with custom title bars: Create Shots, Settings, Diagnostics
- Shared dark theme for forms, buttons, and message boxes

### Fixes in this release

- Assemble export no longer fails when the `Edit` output folder does not exist yet
- Clip trim can be extended again after shortening to minimum length
- Timeline clip lengths no longer appear to change other clips when one is edited (fixed-scale timeline)
- Shot/timeline selection and **Delete** / **Remove** work reliably
- Assemble output path auto-fills from the first clip’s folder

### Build

Windows onedir build: `dist/Multi-Converter/Multi-Converter.exe` (PyInstaller, OCIO/OIIO/PyQt6 bundled).

---

## Patch notes (changelog)

### Added

| Area | Detail |
|------|--------|
| **Edit tab** | Third main tab with **Cut Shots** / **Assemble** submodes (`EditSegmentBar` below tabs) |
| **Cut** | `EditSourceViewer`, shot table, in/out range, split at playhead, batch shot creator |
| **Assemble** | `AssembleEditor`: viewer, transport, multi-clip `SequenceTimelineWidget`, Deliver inspector |
| **Naming** | `shot_naming.py` — resolve/preview sequential shot names from first + second + count |
| **Jobs** | `JobType.EDIT`, `EditConverter` — `cut_shot` (FFmpeg segment) and `assemble` (trim + concat) |
| **Timeline** | Reorder clips, trim end, playhead scrub, play/pause, shot prev/next |
| **Export** | `assemble_sequence_out`, per-clip specs capped at OUT; `_build_export_clip_specs()` |
| **Theme** | `app_theme.py` — shared scrollbars, dialog forms, QMessageBox styling |
| **Dialogs** | `frameless_dialog.py` — `FramelessDialog` + `DialogTitleBar` |

### Changed

- Assemble timeline uses **fixed 32 px/s** scale (not fit-to-width)
- Edit segment bar moved to main window (avoids overlap with Video/Image/Edit tabs)
- Global `application_chrome_stylesheet()` applied at app startup (`main.py`)
- Settings, Create Shots, Diagnostics use frameless chrome

### Fixed

- **`edit_converter`**: `_ensure_output_parent()` creates `Edit/` (and any parent path) before FFmpeg write
- **Trim**: `_x_to_time` capped at per-clip `source_duration`, not stale total timeline length
- **Trim handle**: positioned at true clip end (not minimum visual width only)
- **Preflight**: assemble output default `{first_clip_parent}/Edit/assembly.mp4` on load/validate
- **Delete**: event filters on shot table and assemble timeline; click-to-select vs drag-to-reorder
- **Concat**: trim segments when timeline duration &lt; source; respect sequence OUT on export

### Known limitations

- Assemble preview is still FFmpeg frame grabs (not full OCIO display transform)
- `QMessageBox` styling depends on Qt; some native chrome may remain on certain platforms
- FFmpeg is not bundled in the default build (configure in Settings)
- Edit tab does not remove clips from the main file list when removed from the assemble timeline only

---

### Short patch summary (one paragraph)

**0.2.0** adds the **Edit** tab for cutting a single take into named shots and assembling ordered clips with a Resolve-style timeline, OUT marker, and export to `Edit/assembly.mp4`. UI scrollbars and popups are unified with the main app’s borderless design. Fixes include auto-creating output folders, correct clip trim extension, independent clip lengths on the timeline, and reliable shot delete/select behavior.

---

If you want this written into `CHANGELOG.md` or tagged in git, switch to **Agent mode** and say the target version (e.g. `v0.2.0`).