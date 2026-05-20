# Changelog

All notable changes to Multi-Converter are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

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
