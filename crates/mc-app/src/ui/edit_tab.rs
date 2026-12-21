use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::Arc;

use egui::{
    Align, Color32, ColorImage, ComboBox, CornerRadius, CursorIcon, DragValue, FontId, Frame, Key,
    Layout, Margin, Pos2, Rect, RichText, Sense, Stroke, TextureHandle, TextureOptions, Ui, Vec2,
};
use mc_core::job_queue::{JobPayload, JobQueue};
use mc_core::sequence::{group_image_sequences, is_image_path, is_video_path};
use mc_core::settings::ImageFormat;
use mc_core::video_converter::probe_media;
use mc_edit::exporter::{export_joined_video, export_single_shot, EditExportOptions};
use mc_edit::playback::EditPlaybackEngine;
use mc_edit::shot_naming::preview_shot_names;
use mc_edit::timeline::{AutoSplitMode, MediaSource, QuickEditState, MIN_CLIP_DURATION};
use mc_native::{BakedLut3D, ExrCompression, OcioConfig};

use crate::theme::{
    danger_button, form_row_compact, outline_button, pill_badge, primary_button, section_card,
    section_card_header, tonal_button, ACCENT_BLUE, ACCENT_CYAN, ACCENT_GREEN, ACCENT_PINK,
    ACCENT_PLAYHEAD, BG_CANVAS, BG_CARD, BG_INPUT, BG_SURFACE_LOW, BORDER_STRONG, BORDER_SUBTLE,
    CLIP_PALETTE, TEXT_HEADING, TEXT_HINT, TEXT_MUTED, TEXT_PRIMARY,
};
use crate::viewport_gpu::viewport_paint_callback;

const EDIT_MEDIA_EXTS: &[&str] = &[
    "mp4", "mov", "avi", "mkv", "webm", "mxf", "m4v", "exr", "jpg", "jpeg", "png", "tif", "tiff",
];
const FALLBACK_DISPLAY_VIEWS: &[&str] = &[
    "Off (Raw)",
    "sRGB - Display",
    "Rec.1886 Rec.709 - Display",
    "Display P3 - Display",
    "Rec.2100-PQ - Display",
];
const EDIT_FPS_PRESETS: &[f64] = &[23.976, 24.0, 25.0, 29.97, 30.0, 48.0, 50.0, 60.0];

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum DragAction {
    None,
    ScrubRuler,
    DragOutMarker,
    TrimIn(u64),
    TrimOut(u64),
    Reorder(usize),
}

pub struct AutoSplitModalState {
    pub open: bool,
    pub first_name: String,
    pub second_name: String,
    pub count: usize,
    pub use_prefix: bool,
    pub mode_idx: usize, // 0=Frames, 1=Seconds, 2=Fill evenly
    pub frames_per_shot: u32,
    pub seconds_per_shot: u32,
}

impl Default for AutoSplitModalState {
    fn default() -> Self {
        Self {
            open: false,
            first_name: "sh0010".into(),
            second_name: "sh0020".into(),
            count: 6,
            use_prefix: true,
            mode_idx: 2,
            frames_per_shot: 100,
            seconds_per_shot: 4,
        }
    }
}

pub struct QuickEditUi {
    pub state: QuickEditState,
    pub playback: EditPlaybackEngine,
    pub muted: bool,
    pub volume: f32,
    pub px_per_sec: f32,
    pub preview_display: String,
    pub user_chose_display: bool,
    pub first_frame_number: u64,
    pub default_frames_per_clip: u32, // 0 = full clip duration
    pub export_output_path: String,
    pub shot_output_dir: String,
    pub export_codec: String,
    pub export_crf: u8,
    pub export_lossless_cuts: bool,
    pub shot_export_format_idx: usize, // 0=MP4, 1=EXR, 2=PNG, 3=JPEG
    pub exr_compression: ExrCompression,
    pub show_shot_table: bool,
    pub auto_split: AutoSplitModalState,
    drag: DragAction,
    drag_anchor_x: f32,
    drag_orig_val: f64,
    lut_ocio_spec: String,
    lut_cache: HashMap<String, Arc<BakedLut3D>>,
    thumb_cache: HashMap<String, Vec<TextureHandle>>,
}

impl QuickEditUi {
    pub fn new(ffmpeg_path: String) -> Self {
        Self {
            state: QuickEditState::default(),
            playback: EditPlaybackEngine::new(ffmpeg_path),
            muted: false,
            volume: 1.0,
            px_per_sec: 48.0,
            preview_display: "Off (Raw)".into(),
            user_chose_display: false,
            first_frame_number: 1001,
            default_frames_per_clip: 0,
            export_output_path: String::new(),
            shot_output_dir: String::new(),
            export_codec: "H.264 (libx264)".into(),
            export_crf: 18,
            export_lossless_cuts: false,
            shot_export_format_idx: 0,
            exr_compression: ExrCompression::Dwaa,
            show_shot_table: true,
            auto_split: AutoSplitModalState::default(),
            drag: DragAction::None,
            drag_anchor_x: 0.0,
            drag_orig_val: 0.0,
            lut_ocio_spec: String::new(),
            lut_cache: HashMap::new(),
            thumb_cache: HashMap::new(),
        }
    }

    pub fn sync_from_files(&mut self, files: &[PathBuf], ffmpeg: &str, ffprobe: &str) {
        self.playback.pause();
        self.state.clear();
        self.append_files(files, ffmpeg, ffprobe);
    }

    pub fn append_files(&mut self, files: &[PathBuf], ffmpeg: &str, ffprobe: &str) {
        let mut videos: Vec<PathBuf> = Vec::new();
        let mut images: Vec<PathBuf> = Vec::new();
        for p in files {
            if is_video_path(p) {
                videos.push(p.clone());
            } else if is_image_path(p) {
                images.push(p.clone());
            }
        }

        let default_cap = self.default_frames_per_clip;

        for vp in &videos {
            let info = probe_media(ffmpeg, ffprobe, vp).unwrap_or_default();
            let dur = if info.duration > 0.0 { info.duration } else { 5.0 };
            let w = if info.width > 0 { info.width } else { 1920 };
            let h = if info.height > 0 { info.height } else { 1080 };
            let fps = if info.fps > 0.0 { info.fps } else { 24.0 };
            let id = self.state.add_clip(
                MediaSource::Video(vp.clone()),
                None,
                dur,
                w,
                h,
                fps,
                info.has_audio,
            );
            if default_cap > 0 {
                let cap_sec = (default_cap as f64 / fps.max(1.0)).min(dur);
                self.state.trim_clip_out(id, cap_sec, false);
            }
        }

        for grp in group_image_sequences(&images) {
            let fps = self.state.fps.max(1.0);
            let dur = (grp.files.len() as f64 / fps).max(MIN_CLIP_DURATION);
            let (w, h) = grp
                .files
                .first()
                .and_then(|f| probe_image_dimensions_fast(f))
                .unwrap_or((1920, 1080));
            let id = self.state.add_clip(
                MediaSource::ImageSequence {
                    name: grp.name.clone(),
                    frames: grp.files,
                    fps,
                },
                Some(grp.name),
                dur,
                w,
                h,
                fps,
                false,
            );
            if default_cap > 0 {
                let cap_sec = (default_cap as f64 / fps).min(dur);
                self.state.trim_clip_out(id, cap_sec, false);
            }
        }

        if let Some(first) = self.state.clips.first() {
            if let Some(parent) = first.source.parent_dir() {
                let edit_dir = parent.join("Edit");
                if self.export_output_path.trim().is_empty() {
                    self.export_output_path = edit_dir
                        .join("assembly.mp4")
                        .to_string_lossy()
                        .to_string();
                }
                if self.shot_output_dir.trim().is_empty() {
                    self.shot_output_dir = edit_dir.to_string_lossy().to_string();
                }
            }
            for clip in &self.state.clips {
                self.playback.ensure_clip_preview(clip);
            }
            self.playback.seek_paused(&self.state, self.state.playhead);
        }
    }

    fn get_or_bake_lut(
        &mut self,
        ocio: Option<&OcioConfig>,
        is_scene_linear: bool,
    ) -> Option<Arc<BakedLut3D>> {
        if !self.user_chose_display && is_scene_linear && self.preview_display == "Off (Raw)" {
            self.preview_display = "sRGB - Display".into();
        }
        if self.preview_display == "Off (Raw)" {
            return None;
        }
        let src_cs = if is_scene_linear {
            "ACEScg"
        } else {
            "sRGB - Display"
        };
        if src_cs == self.preview_display {
            return None;
        }
        let key = format!("{src_cs}=>{}", self.preview_display);
        if let Some(cached) = self.lut_cache.get(&key) {
            return Some(cached.clone());
        }
        let cfg = ocio?;
        if let Ok(lut) = cfg.bake_viewport_lut3d(src_cs, &self.preview_display, 33) {
            let arc = Arc::new(lut);
            self.lut_cache.insert(key, arc.clone());
            return Some(arc);
        }
        None
    }

    fn ensure_thumb_textures(&mut self, ctx: &egui::Context) {
        let mut pending = false;
        for clip in &self.state.clips {
            let key = clip.source.cache_key();
            if self.thumb_cache.contains_key(&key) {
                continue;
            }
            if let Some(prev) = self.playback.get_clip_preview(&clip.source) {
                let mut handles = Vec::with_capacity(prev.thumbnails.len());
                for (idx, frame) in prev.thumbnails.iter().enumerate() {
                    let img = ColorImage::from_rgba_unmultiplied(
                        [frame.width as usize, frame.height as usize],
                        &frame.rgba,
                    );
                    let tex = ctx.load_texture(
                        format!("qe_thumb_{key}_{idx}"),
                        img,
                        TextureOptions::LINEAR,
                    );
                    handles.push(tex);
                }
                self.thumb_cache.insert(key, handles);
            } else if !self.playback.is_preview_ready(&clip.source) {
                pending = true;
            }
        }
        if pending && !self.state.clips.is_empty() {
            ctx.request_repaint_after(std::time::Duration::from_millis(200));
        }
    }

    fn trim_selected_in_to_playhead(&mut self) -> bool {
        let Some((_idx, clip, local_src_t)) = self.state.resolve_clip_at(self.state.playhead)
        else {
            return false;
        };
        let id = clip.id;
        self.playback.pause();
        let changed = self.state.trim_clip_in(id, local_src_t, true);
        if changed {
            self.playback.seek_paused(&self.state, self.state.playhead);
        }
        changed
    }

    fn trim_selected_out_to_playhead(&mut self) -> bool {
        let Some((_idx, clip, local_src_t)) = self.state.resolve_clip_at(self.state.playhead)
        else {
            return false;
        };
        let id = clip.id;
        self.playback.pause();
        let changed = self.state.trim_clip_out(id, local_src_t, true);
        if changed {
            self.playback.seek_paused(&self.state, self.state.playhead);
        }
        changed
    }

    #[allow(clippy::too_many_arguments)]
    pub fn show(
        &mut self,
        ctx: &egui::Context,
        ui: &mut Ui,
        dropped_files: &[PathBuf],
        ffmpeg: &str,
        ffprobe: &str,
        ocio: Option<&OcioConfig>,
        queue: &JobQueue,
    ) -> Option<String> {
        let mut status_toast: Option<String> = None;

        // Invalidate LUT/thumbnail caches and refresh playback preview whenever OCIO config or view changes
        let cur_ocio_spec = ocio
            .map(|c| c.source_spec().to_string())
            .unwrap_or_default();
        if cur_ocio_spec != self.lut_ocio_spec {
            self.lut_ocio_spec = cur_ocio_spec;
            self.lut_cache.clear();
            self.thumb_cache.clear();
        }
        // Auto-select sRGB - Display for EXR clips if user hasn't manually picked a view yet
        if !self.user_chose_display && self.preview_display == "Off (Raw)" {
            let has_exr = self.state.clips.iter().any(|c| match &c.source {
                MediaSource::ImageSequence { frames, .. } => frames.first().is_some_and(|p| {
                    p.extension()
                        .and_then(|e| e.to_str())
                        .is_some_and(|e| e.eq_ignore_ascii_case("exr"))
                }),
                _ => false,
            });
            if has_exr {
                self.preview_display = "sRGB - Display".into();
            }
        }
        if self.playback.set_ocio_preview(ocio, &self.preview_display)
            && !self.state.clips.is_empty()
            && !self.playback.is_playing()
        {
            self.playback.seek_paused(&self.state, self.state.playhead);
        }

        if self.playback.tick(&mut self.state) {
            ctx.request_repaint();
        }
        self.ensure_thumb_textures(ctx);

        // Keyboard shortcuts when not editing a text field
        if !ctx.wants_keyboard_input() {
            let space = ctx.input(|i| i.key_pressed(Key::Space));
            let comma = ctx.input(|i| i.key_pressed(Key::Comma) || i.key_pressed(Key::ArrowLeft));
            let period =
                ctx.input(|i| i.key_pressed(Key::Period) || i.key_pressed(Key::ArrowRight));
            let split_key = ctx.input(|i| {
                i.key_pressed(Key::S) || (i.modifiers.command && i.key_pressed(Key::K))
            });
            let mark_in = ctx.input(|i| !i.modifiers.command && i.key_pressed(Key::I));
            let mark_out =
                ctx.input(|i| !i.modifiers.command && !i.modifiers.shift && i.key_pressed(Key::O));
            let seq_out =
                ctx.input(|i| !i.modifiers.command && i.modifiers.shift && i.key_pressed(Key::O));
            let del_key =
                ctx.input(|i| i.key_pressed(Key::Delete) || i.key_pressed(Key::Backspace));
            let undo_key =
                ctx.input(|i| i.modifiers.command && !i.modifiers.shift && i.key_pressed(Key::Z));
            let redo_key = ctx.input(|i| {
                i.modifiers.command
                    && ((i.modifiers.shift && i.key_pressed(Key::Z)) || i.key_pressed(Key::Y))
            });

            if space {
                if self.playback.is_playing() {
                    self.playback.pause();
                } else {
                    self.playback.play(&self.state);
                }
            }
            if comma {
                self.playback.pause();
                self.state.step_frames(-1);
                self.playback.seek_paused(&self.state, self.state.playhead);
            }
            if period {
                self.playback.pause();
                self.state.step_frames(1);
                self.playback.seek_paused(&self.state, self.state.playhead);
            }
            if split_key {
                self.playback.pause();
                if self.state.split_at_playhead().is_some() {
                    status_toast = Some("Split clip at playhead".into());
                }
            }
            if mark_in && self.trim_selected_in_to_playhead() {
                status_toast = Some("Trimmed clip IN to playhead".into());
            }
            if mark_out && self.trim_selected_out_to_playhead() {
                status_toast = Some("Trimmed clip OUT to playhead".into());
            }
            if seq_out && self.state.total_duration() > 0.0 {
                self.state
                    .set_sequence_out(Some(self.state.playhead.max(MIN_CLIP_DURATION)), true);
                status_toast = Some("Set Sequence OUT to playhead".into());
            }
            if del_key {
                if let Some(id) = self.state.selected_id {
                    self.playback.pause();
                    self.state.remove_clip(id);
                    self.playback.seek_paused(&self.state, self.state.playhead);
                }
            }
            if undo_key && self.state.undo() {
                self.playback.pause();
                self.playback.seek_paused(&self.state, self.state.playhead);
            }
            if redo_key && self.state.redo() {
                self.playback.pause();
                self.playback.seek_paused(&self.state, self.state.playhead);
            }
        }

        // Right Side Panel: Compact Material Inspector + Shot List + Quick Export
        egui::SidePanel::right("quick_edit_right")
            .resizable(true)
            .default_width(310.0)
            .min_width(265.0)
            .max_width(420.0)
            .frame(Frame::new().fill(BG_CANVAS).inner_margin(Margin {
                left: 8,
                right: 0,
                top: 0,
                bottom: 0,
            }))
            .show_inside(ui, |ui| {
                egui::ScrollArea::vertical()
                    .id_salt("qe_right_scroll")
                    .show(ui, |ui| {
                        // 1. Selected Clip Inspector
                        let sel_meta = self.state.selected_clip().map(|c| {
                            format!(
                                "{}×{} · {:.1}fps{}",
                                c.width,
                                c.height,
                                c.fps,
                                if c.has_audio { " · Audio" } else { "" }
                            )
                        });
                        section_card_header(
                            ui,
                            "Selected Clip",
                            ACCENT_BLUE,
                            sel_meta.as_deref().map(|m| (m, ACCENT_BLUE)),
                            |ui| {
                                if let Some(sel_id) = self.state.selected_id {
                                    let first_f = self.first_frame_number;
                                    let mut remove_now = false;
                                    let mut seek_needed = false;
                                    let mut push_undo_now = false;
                                    let mut new_in_out: Option<(f64, f64)> = None;
                                    if let Some(clip) =
                                        self.state.clips.iter_mut().find(|c| c.id == sel_id)
                                    {
                                        let fps = clip.fps.max(1.0);
                                        let max_d = clip.source_duration;

                                        form_row_compact(ui, "Shot Name", |ui, w| {
                                            ui.add(
                                                egui::TextEdit::singleline(&mut clip.name)
                                                    .desired_width(w),
                                            );
                                        });

                                        let mut in_val = clip.source_in;
                                        let mut out_val = clip.source_out;
                                        let mut dur_val = clip.duration();
                                        let mut frames_val = (dur_val * fps).round().max(1.0) as u32;
                                        let in_f = first_f + (in_val * fps).round() as u64;
                                        let out_f = first_f + (out_val * fps).round() as u64;

                                        form_row_compact(ui, "In / Out (s)", |ui, _w| {
                                            let r_in = ui.add(
                                                DragValue::new(&mut in_val)
                                                    .speed(0.05)
                                                    .range(
                                                        0.0..=(out_val - MIN_CLIP_DURATION)
                                                            .max(0.0),
                                                    )
                                                    .suffix(" s"),
                                            );
                                            if r_in.drag_started() || (!r_in.dragged() && r_in.changed()) {
                                                push_undo_now = true;
                                            }
                                            if r_in.changed() {
                                                new_in_out = Some((in_val, out_val));
                                                seek_needed = true;
                                            }
                                            ui.label(RichText::new("→").color(TEXT_MUTED));
                                            let r_out = ui.add(
                                                DragValue::new(&mut out_val)
                                                    .speed(0.05)
                                                    .range(
                                                        (in_val + MIN_CLIP_DURATION).min(max_d)
                                                            ..=max_d,
                                                    )
                                                    .suffix(" s"),
                                            );
                                            if r_out.drag_started() || (!r_out.dragged() && r_out.changed()) {
                                                push_undo_now = true;
                                            }
                                            if r_out.changed() {
                                                new_in_out = Some((in_val, out_val));
                                                seek_needed = true;
                                            }
                                        });

                                        form_row_compact(ui, "Duration / Fr", |ui, _w| {
                                            let max_span = (max_d - clip.source_in).max(MIN_CLIP_DURATION);
                                            let r_dur = ui.add(
                                                DragValue::new(&mut dur_val)
                                                    .speed(0.05)
                                                    .range(MIN_CLIP_DURATION..=max_span)
                                                    .suffix(" s"),
                                            );
                                            if r_dur.drag_started() || (!r_dur.dragged() && r_dur.changed()) {
                                                push_undo_now = true;
                                            }
                                            if r_dur.changed() {
                                                new_in_out = Some((
                                                    clip.source_in,
                                                    (clip.source_in + dur_val).min(max_d),
                                                ));
                                                seek_needed = true;
                                            }
                                            let max_frames = (max_span * fps).round().max(1.0) as u32;
                                            let r_fr = ui.add(
                                                DragValue::new(&mut frames_val)
                                                    .range(1..=max_frames)
                                                    .suffix(" f"),
                                            );
                                            if r_fr.drag_started() || (!r_fr.dragged() && r_fr.changed()) {
                                                push_undo_now = true;
                                            }
                                            if r_fr.changed() {
                                                new_in_out = Some((
                                                    clip.source_in,
                                                    (clip.source_in + frames_val as f64 / fps)
                                                        .min(max_d),
                                                ));
                                                seek_needed = true;
                                            }
                                        });

                                        ui.label(
                                            RichText::new(format!(
                                                "Frames: f{in_f}–f{out_f}   ·   Source max: {max_d:.2} s"
                                            ))
                                            .monospace()
                                            .size(10.5)
                                            .color(TEXT_MUTED),
                                        );
                                        ui.add_space(6.0);
                                        if danger_button(
                                            ui,
                                            "Remove Clip",
                                            Vec2::new(ui.available_width(), 28.0),
                                        )
                                        .clicked()
                                        {
                                            remove_now = true;
                                        }
                                    }
                                    if push_undo_now {
                                        self.state.push_undo();
                                    }
                                    if let Some((ni, no)) = new_in_out {
                                        if let Some(clip) =
                                            self.state.clips.iter_mut().find(|c| c.id == sel_id)
                                        {
                                            clip.source_in = ni;
                                            clip.source_out = no;
                                        }
                                    }
                                    if seek_needed {
                                        self.playback.pause();
                                        self.playback.seek_paused(&self.state, self.state.playhead);
                                    }
                                    if remove_now {
                                        self.playback.pause();
                                        self.state.remove_clip(sel_id);
                                        self.playback.seek_paused(&self.state, self.state.playhead);
                                    }
                                } else {
                                    ui.label(
                                        RichText::new(
                                            "Add clips or click a clip on the timeline to inspect & trim.",
                                        )
                                        .size(11.5)
                                        .color(TEXT_MUTED),
                                    );
                                }
                            },
                        );

                        // 2. Compact Shot List Overview (for quick review & rename after Auto-Split)
                        if !self.state.clips.is_empty() {
                            let badge = format!("{} clip(s)", self.state.clips.len());
                            section_card_header(
                                ui,
                                "Shot List",
                                ACCENT_CYAN,
                                Some((&badge, ACCENT_CYAN)),
                                |ui| {
                                    ui.horizontal(|ui| {
                                        ui.checkbox(&mut self.show_shot_table, "Show shot list");
                                        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                                            ui.label(
                                                RichText::new("Click row to jump")
                                                    .size(10.5)
                                                    .color(TEXT_HINT),
                                            );
                                        });
                                    });
                                    if self.show_shot_table {
                                        ui.add_space(4.0);
                                        Frame::new()
                                            .fill(BG_SURFACE_LOW)
                                            .stroke(Stroke::new(1.0, BORDER_SUBTLE))
                                            .corner_radius(CornerRadius::same(8))
                                            .inner_margin(Margin::same(6))
                                            .show(ui, |ui| {
                                                let mut jump_to: Option<(u64, f64)> = None;
                                                let mut acc_t = 0.0;
                                                egui::ScrollArea::vertical()
                                                    .id_salt("qe_shot_table")
                                                    .max_height(130.0)
                                                    .show(ui, |ui| {
                                                        for (idx, clip) in
                                                            self.state.clips.iter_mut().enumerate()
                                                        {
                                                            let is_sel =
                                                                self.state.selected_id == Some(clip.id);
                                                            let dur = clip.duration();
                                                            let fr = (dur * clip.fps.max(1.0))
                                                                .round()
                                                                as u64;
                                                            let start_t = acc_t;
                                                            acc_t += dur;

                                                            ui.horizontal(|ui| {
                                                                let col = CLIP_PALETTE
                                                                    [clip.color_index % CLIP_PALETTE.len()];
                                                                if ui
                                                                    .selectable_label(
                                                                        is_sel,
                                                                        RichText::new(format!(
                                                                            "{:02}",
                                                                            idx + 1
                                                                        ))
                                                                        .monospace()
                                                                        .size(11.0)
                                                                        .color(col),
                                                                    )
                                                                    .clicked()
                                                                {
                                                                    jump_to = Some((clip.id, start_t));
                                                                }
                                                                ui.add(
                                                                    egui::TextEdit::singleline(
                                                                        &mut clip.name,
                                                                    )
                                                                    .desired_width(110.0),
                                                                );
                                                                ui.with_layout(
                                                                    Layout::right_to_left(
                                                                        Align::Center,
                                                                    ),
                                                                    |ui| {
                                                                        ui.label(
                                                                            RichText::new(format!(
                                                                                "{dur:.1}s ({fr}f)"
                                                                            ))
                                                                            .monospace()
                                                                            .size(10.5)
                                                                            .color(TEXT_MUTED),
                                                                        );
                                                                    },
                                                                );
                                                            });
                                                        }
                                                    });
                                                if let Some((cid, t)) = jump_to {
                                                    self.state.selected_id = Some(cid);
                                                    self.playback.pause();
                                                    self.state.playhead =
                                                        t.clamp(0.0, self.state.export_duration());
                                                    self.playback
                                                        .seek_paused(&self.state, self.state.playhead);
                                                }
                                            });
                                    }
                                },
                            );
                        }

                        // 3. Timeline Settings & Quick Export Card
                        section_card(ui, "Quick Export", ACCENT_GREEN, |ui| {
                            form_row_compact(ui, "Output FPS", |ui, w| {
                                ComboBox::from_id_salt("qe_fps")
                                    .selected_text(format!("{:.3} fps", self.state.fps))
                                    .width(w)
                                    .show_ui(ui, |ui| {
                                        for &f in EDIT_FPS_PRESETS {
                                            ui.selectable_value(
                                                &mut self.state.fps,
                                                f,
                                                format!("{f} fps"),
                                            );
                                        }
                                    });
                            });

                            form_row_compact(ui, "First Frame #", |ui, _w| {
                                ui.add(
                                    DragValue::new(&mut self.first_frame_number)
                                        .range(0..=1_000_000),
                                );
                                ui.label(RichText::new("Load cap:").size(10.5).color(TEXT_MUTED));
                                ui.add(
                                    DragValue::new(&mut self.default_frames_per_clip)
                                        .range(0..=100_000)
                                        .suffix(" f"),
                                )
                                .on_hover_text(
                                    "Default frames per clip when loading (0 = full clip duration)",
                                );
                            });

                            let total_d = self.state.total_duration();
                            if total_d > 0.0 {
                                let mut out_sec = self.state.export_duration();
                                form_row_compact(ui, "Sequence OUT", |ui, _w| {
                                    if ui
                                        .add(
                                            DragValue::new(&mut out_sec)
                                                .speed(0.05)
                                                .range(MIN_CLIP_DURATION..=total_d)
                                                .suffix(" s"),
                                        )
                                        .changed()
                                    {
                                        self.state.set_sequence_out(Some(out_sec), false);
                                    }
                                    if tonal_button(ui, "Out → End", Vec2::new(72.0, 24.0))
                                        .clicked()
                                    {
                                        self.state.set_sequence_out(None, true);
                                    }
                                });
                            }

                            ui.separator();

                            form_row_compact(ui, "Joined MP4", |ui, w| {
                                ui.add(
                                    egui::TextEdit::singleline(&mut self.export_output_path)
                                        .hint_text("Edit/assembly.mp4")
                                        .desired_width((w - 36.0).max(90.0)),
                                );
                                if tonal_button(ui, "…", Vec2::new(28.0, 24.0)).clicked() {
                                    if let Some(p) = rfd::FileDialog::new()
                                        .add_filter("MP4 Video", &["mp4"])
                                        .set_file_name("assembly.mp4")
                                        .save_file()
                                    {
                                        self.export_output_path = p.to_string_lossy().to_string();
                                    }
                                }
                            });

                            form_row_compact(ui, "Codec / CRF", |ui, w| {
                                ComboBox::from_id_salt("edit_codec")
                                    .selected_text(if self.export_codec.contains("265") {
                                        "H.265"
                                    } else {
                                        "H.264"
                                    })
                                    .width((w * 0.48).max(74.0))
                                    .show_ui(ui, |ui| {
                                        for c in ["H.264 (libx264)", "H.265 (libx265)"] {
                                            ui.selectable_value(&mut self.export_codec, c.into(), c);
                                        }
                                    });
                                ui.add(
                                    DragValue::new(&mut self.export_crf)
                                        .range(0..=40)
                                        .prefix("CRF "),
                                );
                            });

                            let can_export = !self.state.clips.is_empty();
                            ui.add_space(4.0);
                            ui.add_enabled_ui(can_export, |ui| {
                                if primary_button(
                                    ui,
                                    "Export Joined MP4 (Single-Pass)",
                                    Vec2::new(ui.available_width(), 36.0),
                                )
                                .clicked()
                                {
                                    let out = self.resolve_export_path();
                                    let st = self.state.clone();
                                    let opts = EditExportOptions {
                                        ffmpeg_path: ffmpeg.to_string(),
                                        codec: self.export_codec.clone(),
                                        crf: self.export_crf,
                                        preset: "medium".into(),
                                        output_path: out,
                                        lossless_cut_copy: false,
                                        shot_sequence_format: None,
                                        exr_compression: self.exr_compression,
                                        first_frame_number: self.first_frame_number.min(u32::MAX as u64) as u32,
                                        target_colorspace: "ACEScg".into(),
                                        ocio_spec: ocio.map(|c| c.source_spec().to_string()),
                                    };
                                    queue.enqueue(JobPayload::Custom {
                                        label: format!("Assemble ({} clips)", st.clips.len()),
                                        runner: Arc::new(move |cancel, prog| {
                                            export_joined_video(&st, &opts, cancel, prog)
                                        }),
                                    });
                                    status_toast = Some("Queued single-pass joined export".into());
                                }

                                ui.add_space(8.0);
                                ui.separator();
                                ui.label(
                                    RichText::new("Export Each Clip as Individual Shot")
                                        .strong()
                                        .size(11.5)
                                        .color(TEXT_PRIMARY),
                                );
                                ui.add_space(4.0);

                                form_row_compact(ui, "Shot Folder", |ui, w| {
                                    ui.add(
                                        egui::TextEdit::singleline(&mut self.shot_output_dir)
                                            .hint_text("Edit/")
                                            .desired_width((w - 36.0).max(90.0)),
                                    );
                                    if tonal_button(ui, "…", Vec2::new(28.0, 24.0)).clicked() {
                                        if let Some(dir) = rfd::FileDialog::new().pick_folder() {
                                            self.shot_output_dir =
                                                dir.to_string_lossy().to_string();
                                        }
                                    }
                                });

                                form_row_compact(ui, "Shot Format", |ui, w| {
                                    ComboBox::from_id_salt("edit_shot_fmt")
                                        .selected_text(match self.shot_export_format_idx {
                                            1 => "EXR Seq (DWAA ACEScg)",
                                            2 => "PNG Sequence",
                                            3 => "JPEG Sequence",
                                            _ => "MP4 Video Clips",
                                        })
                                        .width(w)
                                        .show_ui(ui, |ui| {
                                            ui.selectable_value(
                                                &mut self.shot_export_format_idx,
                                                0,
                                                "MP4 Video Clips",
                                            );
                                            ui.selectable_value(
                                                &mut self.shot_export_format_idx,
                                                1,
                                                "EXR Seq (DWAA ACEScg)",
                                            );
                                            ui.selectable_value(
                                                &mut self.shot_export_format_idx,
                                                2,
                                                "PNG Sequence",
                                            );
                                            ui.selectable_value(
                                                &mut self.shot_export_format_idx,
                                                3,
                                                "JPEG Sequence",
                                            );
                                        });
                                });

                                if self.shot_export_format_idx == 0 {
                                    ui.checkbox(
                                        &mut self.export_lossless_cuts,
                                        "Fast lossless stream copy (-c copy)",
                                    );
                                } else if self.shot_export_format_idx == 1 {
                                    form_row_compact(ui, "EXR Comp", |ui, w| {
                                        let cur = if self.exr_compression == ExrCompression::Dwaa {
                                            "DWAA (Default)"
                                        } else {
                                            self.exr_compression.label()
                                        };
                                        ComboBox::from_id_salt("edit_shot_exr_comp")
                                            .selected_text(cur)
                                            .width(w)
                                            .show_ui(ui, |ui| {
                                                for &c in ExrCompression::ALL {
                                                    let lbl = if c == ExrCompression::Dwaa {
                                                        "DWAA (Default)"
                                                    } else {
                                                        c.label()
                                                    };
                                                    ui.selectable_value(
                                                        &mut self.exr_compression,
                                                        c,
                                                        lbl,
                                                    );
                                                }
                                            });
                                    });
                                }

                                ui.add_space(4.0);
                                if tonal_button(
                                    ui,
                                    &format!("Export {} Shot(s)", self.state.clips.len()),
                                    Vec2::new(ui.available_width(), 32.0),
                                )
                                .clicked()
                                {
                                    let out_dir = self.resolve_shot_output_dir();
                                    let seq_fmt = match self.shot_export_format_idx {
                                        1 => Some(ImageFormat::Exr),
                                        2 => Some(ImageFormat::Png),
                                        3 => Some(ImageFormat::Jpeg),
                                        _ => None,
                                    };
                                    let ocio_spec = ocio.map(|c| c.source_spec().to_string());
                                    for clip in self.state.clips.clone() {
                                        let dir = out_dir.clone();
                                        let opts = EditExportOptions {
                                            ffmpeg_path: ffmpeg.to_string(),
                                            codec: self.export_codec.clone(),
                                            crf: self.export_crf,
                                            preset: "medium".into(),
                                            output_path: dir.clone(),
                                            lossless_cut_copy: self.export_lossless_cuts,
                                            shot_sequence_format: seq_fmt,
                                            exr_compression: self.exr_compression,
                                            first_frame_number: self.first_frame_number.min(u32::MAX as u64) as u32,
                                            target_colorspace: "ACEScg".into(),
                                            ocio_spec: ocio_spec.clone(),
                                        };
                                        let label = format!("Shot: {}", clip.name);
                                        queue.enqueue(JobPayload::Custom {
                                            label,
                                            runner: Arc::new(move |cancel, prog| {
                                                export_single_shot(&clip, &dir, &opts, cancel, prog)
                                            }),
                                        });
                                    }
                                    status_toast = Some(format!(
                                        "Queued {} shot export(s)",
                                        self.state.clips.len()
                                    ));
                                }
                            });
                        });
                    });
            });

        // Main Center Workspace: Cinema GPU Viewport + Clean Material Transport + Filmstrip Clip Strip
        egui::CentralPanel::default()
            .frame(Frame::new().fill(BG_CANVAS).inner_margin(Margin::ZERO))
            .show_inside(ui, |ui| {
                // 1. Cinema GPU Viewport
                let avail_h = ui.available_height();
                let viewport_h = (avail_h - 245.0).clamp(190.0, 480.0);
                let (vp_rect, _) = ui.allocate_exact_size(
                    Vec2::new(ui.available_width(), viewport_h),
                    Sense::hover(),
                );
                ui.painter().rect_filled(
                    vp_rect,
                    CornerRadius::same(12),
                    Color32::from_rgb(0x0B, 0x0C, 0x0F),
                );
                ui.painter().rect_stroke(
                    vp_rect,
                    CornerRadius::same(12),
                    Stroke::new(1.0, BORDER_SUBTLE),
                    egui::StrokeKind::Inside,
                );

                if let Some(frame) = self.playback.current_frame() {
                    let lut = self.get_or_bake_lut(ocio, frame.is_scene_linear);
                    let lut_key = format!(
                        "{}=>{}",
                        if frame.is_scene_linear {
                            "ACEScg"
                        } else {
                            "sRGB - Display"
                        },
                        self.preview_display
                    );
                    let inner = vp_rect.shrink(3.0);
                    ui.painter().add(viewport_paint_callback(
                        inner,
                        frame.width,
                        frame.height,
                        frame.rgba,
                        lut_key,
                        lut,
                    ));

                    // Floating translucent HUD pill in top-left of viewport
                    if let Some((_, active_clip, _)) =
                        self.state.resolve_clip_at(self.state.playhead)
                    {
                        let hud_text = format!(
                            "{}  ·  {}×{}  ·  {:.2} fps",
                            active_clip.name, active_clip.width, active_clip.height, active_clip.fps
                        );
                        let badge_rect = Rect::from_min_size(
                            Pos2::new(vp_rect.min.x + 12.0, vp_rect.min.y + 10.0),
                            Vec2::new((hud_text.len() as f32 * 6.8 + 18.0).min(vp_rect.width() - 24.0), 22.0),
                        );
                        ui.painter().rect_filled(
                            badge_rect,
                            CornerRadius::same(11),
                            Color32::from_rgba_unmultiplied(15, 16, 20, 195),
                        );
                        ui.painter().text(
                            badge_rect.center(),
                            egui::Align2::CENTER_CENTER,
                            hud_text,
                            FontId::proportional(11.0),
                            TEXT_PRIMARY,
                        );
                    }
                } else {
                    // Clean centered empty state with quick action buttons
                    let mut empty_ui = ui.new_child(
                        egui::UiBuilder::new()
                            .max_rect(vp_rect.shrink(24.0))
                            .layout(Layout::top_down(Align::Center)),
                    );
                    empty_ui.add_space((viewport_h * 0.28).max(20.0));
                    empty_ui.label(
                        RichText::new("Quick Edit — Fast Cut, Trim & Assemble")
                            .strong()
                            .size(16.0)
                            .color(TEXT_HEADING),
                    );
                    empty_ui.add_space(4.0);
                    empty_ui.label(
                        RichText::new(
                            "Drop videos or image sequences into the File List, or load clips directly below.",
                        )
                        .size(12.0)
                        .color(TEXT_MUTED),
                    );
                    empty_ui.add_space(12.0);
                    empty_ui.horizontal(|ui| {
                        let btn_w = 136.0;
                        let total_w = btn_w * 2.0 + 10.0;
                        let pad = ((ui.available_width() - total_w) * 0.5).max(0.0);
                        ui.add_space(pad);
                        if primary_button(ui, "+ Add Media…", Vec2::new(btn_w, 34.0)).clicked() {
                            if let Some(files) = rfd::FileDialog::new()
                                .add_filter("Media Files", EDIT_MEDIA_EXTS)
                                .pick_files()
                            {
                                self.append_files(&files, ffmpeg, ffprobe);
                                status_toast = Some(format!(
                                    "Loaded {} clip(s) into Quick Edit",
                                    self.state.clips.len()
                                ));
                            }
                        }
                        if tonal_button(ui, "↻ Sync File List", Vec2::new(btn_w, 34.0)).clicked() {
                            self.sync_from_files(dropped_files, ffmpeg, ffprobe);
                            status_toast = Some(format!(
                                "Synced {} clip(s) from File List",
                                self.state.clips.len()
                            ));
                        }
                    });
                }

                ui.add_space(8.0);

                // 2. Material Transport & Quick-Tools Bar (2 sleek rows)
                Frame::new()
                    .fill(BG_CARD)
                    .stroke(Stroke::new(1.0, BORDER_SUBTLE))
                    .corner_radius(CornerRadius::same(12))
                    .inner_margin(Margin::symmetric(12, 8))
                    .show(ui, |ui| {
                        ui.set_min_width(ui.available_width());
                        // Row 1: Timecode · Transport · Audio · OCIO View
                        ui.horizontal_wrapped(|ui| {
                            let tc = format_timecode(self.state.playhead, self.state.fps);
                            let total_tc =
                                format_timecode(self.state.export_duration(), self.state.fps);
                            let frame_num = self.first_frame_number
                                + (self.state.playhead * self.state.fps).round() as u64;

                            Frame::new()
                                .fill(BG_SURFACE_LOW)
                                .stroke(Stroke::new(1.0, BORDER_SUBTLE))
                                .corner_radius(CornerRadius::same(7))
                                .inner_margin(Margin::symmetric(9, 4))
                                .show(ui, |ui| {
                                    ui.horizontal(|ui| {
                                        ui.label(
                                            RichText::new(tc)
                                                .monospace()
                                                .strong()
                                                .size(12.5)
                                                .color(ACCENT_PLAYHEAD),
                                        );
                                        ui.label(
                                            RichText::new(format!("/ {total_tc}  f{frame_num}"))
                                                .monospace()
                                                .size(11.0)
                                                .color(TEXT_MUTED),
                                        );
                                    });
                                });

                            ui.add_space(4.0);
                            if tonal_button(ui, "⏮", Vec2::new(30.0, 28.0))
                                .on_hover_text("Previous clip")
                                .clicked()
                            {
                                self.playback.pause();
                                self.state.jump_prev_clip();
                                self.playback.seek_paused(&self.state, self.state.playhead);
                            }
                            if tonal_button(ui, "◀", Vec2::new(30.0, 28.0))
                                .on_hover_text("Step -1 frame (← / ,)")
                                .clicked()
                            {
                                self.playback.pause();
                                self.state.step_frames(-1);
                                self.playback.seek_paused(&self.state, self.state.playhead);
                            }
                            let is_playing = self.playback.is_playing();
                            let play_resp = if is_playing {
                                primary_button(ui, "⏸ Pause", Vec2::new(82.0, 28.0))
                            } else {
                                tonal_button(ui, "▶ Play", Vec2::new(82.0, 28.0))
                            };
                            if play_resp.on_hover_text("Play / Pause (Space)").clicked() {
                                if is_playing {
                                    self.playback.pause();
                                } else {
                                    self.playback.play(&self.state);
                                }
                            }
                            if tonal_button(ui, "▶", Vec2::new(30.0, 28.0))
                                .on_hover_text("Step +1 frame (→ / .)")
                                .clicked()
                            {
                                self.playback.pause();
                                self.state.step_frames(1);
                                self.playback.seek_paused(&self.state, self.state.playhead);
                            }
                            if tonal_button(ui, "⏭", Vec2::new(30.0, 28.0))
                                .on_hover_text("Next clip")
                                .clicked()
                            {
                                self.playback.pause();
                                self.state.jump_next_clip();
                                self.playback.seek_paused(&self.state, self.state.playhead);
                            }

                            ui.separator();
                            let mute_lbl = if self.muted { "🔇" } else { "🔊" };
                            if tonal_button(ui, mute_lbl, Vec2::new(32.0, 28.0))
                                .on_hover_text("Mute / Unmute synced audio")
                                .clicked()
                            {
                                self.muted = !self.muted;
                                self.playback.set_muted(self.muted);
                            }
                            if ui
                                .add_sized(
                                    [86.0, 22.0],
                                    egui::Slider::new(&mut self.volume, 0.0..=1.5)
                                        .show_value(false),
                                )
                                .on_hover_text(format!("Volume: {:.0}%", self.volume * 100.0))
                                .changed()
                            {
                                self.playback.set_volume(self.volume);
                            }

                            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                                let display_views: Vec<String> = {
                                    let mut list = vec!["Off (Raw)".to_string()];
                                    if let Some(cfg) = ocio {
                                        let ds = cfg.displays();
                                        if !ds.is_empty() {
                                            list.extend(ds);
                                        } else {
                                            list.extend(
                                                FALLBACK_DISPLAY_VIEWS
                                                    .iter()
                                                    .skip(1)
                                                    .map(|d| (*d).to_string()),
                                            );
                                        }
                                    } else {
                                        list.extend(
                                            FALLBACK_DISPLAY_VIEWS
                                                .iter()
                                                .skip(1)
                                                .map(|d| (*d).to_string()),
                                        );
                                    }
                                    list
                                };
                                if !display_views.iter().any(|d| d == &self.preview_display) {
                                    self.preview_display = display_views
                                        .get(1)
                                        .cloned()
                                        .unwrap_or_else(|| "Off (Raw)".into());
                                }
                                let prev_disp = self.preview_display.clone();
                                ComboBox::from_id_salt("edit_ocio_view")
                                    .selected_text(&self.preview_display)
                                    .width(155.0)
                                    .show_ui(ui, |ui| {
                                        for v in &display_views {
                                            ui.selectable_value(
                                                &mut self.preview_display,
                                                v.clone(),
                                                v,
                                            );
                                        }
                                    });
                                if self.preview_display != prev_disp {
                                    self.user_chose_display = true;
                                    if self.playback.set_ocio_preview(ocio, &self.preview_display)
                                        && !self.state.clips.is_empty()
                                        && !self.playback.is_playing()
                                    {
                                        self.playback.seek_paused(&self.state, self.state.playhead);
                                    }
                                }
                                ui.label(RichText::new("View").size(11.0).color(TEXT_MUTED));
                            });
                        });

                        ui.add_space(6.0);

                        // Row 2: Quick Edit Tools (Trim In/Out · Split · Auto-Split · Undo/Redo · Load/Sync/Clear)
                        ui.horizontal_wrapped(|ui| {
                            if tonal_button(ui, "I  Trim In", Vec2::new(72.0, 26.0))
                                .on_hover_text("Trim active clip start to playhead (I)")
                                .clicked()
                                && self.trim_selected_in_to_playhead()
                            {
                                status_toast = Some("Trimmed clip IN to playhead".into());
                            }
                            if tonal_button(ui, "O  Trim Out", Vec2::new(82.0, 26.0))
                                .on_hover_text("Trim active clip end to playhead (O)")
                                .clicked()
                                && self.trim_selected_out_to_playhead()
                            {
                                status_toast = Some("Trimmed clip OUT to playhead".into());
                            }
                            if tonal_button(ui, "✂ Split", Vec2::new(66.0, 26.0))
                                .on_hover_text("Split clip at playhead (S / Ctrl+K)")
                                .clicked()
                            {
                                self.playback.pause();
                                if self.state.split_at_playhead().is_some() {
                                    status_toast = Some("Split clip at playhead".into());
                                }
                            }
                            if tonal_button(ui, "Auto-Split Shots…", Vec2::new(124.0, 26.0))
                                .clicked()
                            {
                                self.auto_split.open = true;
                            }
                            if tonal_button(ui, "Set Seq OUT", Vec2::new(88.0, 26.0))
                                .on_hover_text("Set pink Sequence OUT marker to playhead (Shift+O)")
                                .clicked()
                                && self.state.total_duration() > 0.0
                            {
                                self.state.set_sequence_out(
                                    Some(self.state.playhead.max(MIN_CLIP_DURATION)),
                                    true,
                                );
                            }

                            ui.separator();
                            ui.add_enabled_ui(self.state.can_undo(), |ui| {
                                if tonal_button(ui, "↶", Vec2::new(28.0, 26.0))
                                    .on_hover_text("Undo (Ctrl+Z)")
                                    .clicked()
                                {
                                    self.playback.pause();
                                    self.state.undo();
                                    self.playback.seek_paused(&self.state, self.state.playhead);
                                }
                            });
                            ui.add_enabled_ui(self.state.can_redo(), |ui| {
                                if tonal_button(ui, "↷", Vec2::new(28.0, 26.0))
                                    .on_hover_text("Redo (Ctrl+Shift+Z)")
                                    .clicked()
                                {
                                    self.playback.pause();
                                    self.state.redo();
                                    self.playback.seek_paused(&self.state, self.state.playhead);
                                }
                            });

                            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                                if outline_button(ui, "Clear", Vec2::new(56.0, 26.0))
                                    .on_hover_text("Clear Quick Edit timeline")
                                    .clicked()
                                {
                                    self.playback.pause();
                                    self.state.clear();
                                    self.thumb_cache.clear();
                                }
                                if tonal_button(ui, "↻ Sync", Vec2::new(66.0, 26.0))
                                    .on_hover_text("Replace timeline with files from left File List")
                                    .clicked()
                                {
                                    self.sync_from_files(dropped_files, ffmpeg, ffprobe);
                                    status_toast = Some(format!(
                                        "Loaded {} clip(s) into Quick Edit",
                                        self.state.clips.len()
                                    ));
                                }
                                if tonal_button(ui, "+ Add", Vec2::new(60.0, 26.0))
                                    .on_hover_text("Browse and append video or image clips")
                                    .clicked()
                                {
                                    if let Some(files) = rfd::FileDialog::new()
                                        .add_filter("Media Files", EDIT_MEDIA_EXTS)
                                        .pick_files()
                                    {
                                        self.append_files(&files, ffmpeg, ffprobe);
                                    }
                                }
                            });
                        });
                    });

                ui.add_space(8.0);

                // 3. Polished Single-Track Filmstrip Clip Strip
                self.show_clip_strip(ctx, ui);
            });

        // Auto-Split Shots Modal
        if self.auto_split.open {
            let mut open = self.auto_split.open;
            egui::Window::new("Auto-Split into Named Shots")
                .open(&mut open)
                .collapsible(false)
                .resizable(false)
                .default_width(470.0)
                .show(ctx, |ui| {
                    section_card(ui, "Shot Naming", ACCENT_CYAN, |ui| {
                        ui.horizontal(|ui| {
                            ui.checkbox(&mut self.auto_split.use_prefix, "Use prefix");
                            ui.label("First:");
                            ui.add(
                                egui::TextEdit::singleline(&mut self.auto_split.first_name)
                                    .desired_width(92.0),
                            );
                            ui.label("Second:");
                            ui.add(
                                egui::TextEdit::singleline(&mut self.auto_split.second_name)
                                    .desired_width(92.0),
                            );
                            ui.label("Count:");
                            ui.add(DragValue::new(&mut self.auto_split.count).range(1..=500));
                        });
                        let prev = preview_shot_names(
                            &self.auto_split.first_name,
                            &self.auto_split.second_name,
                            self.auto_split.count,
                            self.auto_split.use_prefix,
                            4,
                        );
                        ui.add_space(4.0);
                        pill_badge(
                            ui,
                            &format!("Preview: {prev}"),
                            ACCENT_CYAN,
                            ACCENT_CYAN.gamma_multiply(0.15),
                        );
                    });

                    section_card(ui, "Split Length", ACCENT_BLUE, |ui| {
                        ui.horizontal(|ui| {
                            ui.selectable_value(&mut self.auto_split.mode_idx, 2, "Fill evenly");
                            ui.selectable_value(&mut self.auto_split.mode_idx, 0, "Frames / shot");
                            ui.selectable_value(&mut self.auto_split.mode_idx, 1, "Seconds / shot");
                        });
                        if self.auto_split.mode_idx == 0 {
                            form_row_compact(ui, "Frames per shot", |ui, _w| {
                                ui.add(
                                    DragValue::new(&mut self.auto_split.frames_per_shot)
                                        .range(1..=100_000),
                                );
                            });
                        } else if self.auto_split.mode_idx == 1 {
                            form_row_compact(ui, "Seconds per shot", |ui, _w| {
                                ui.add(
                                    DragValue::new(&mut self.auto_split.seconds_per_shot)
                                        .range(1..=3600),
                                );
                            });
                        }
                    });

                    ui.horizontal(|ui| {
                        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                            if primary_button(ui, "Create Shots", Vec2::new(118.0, 30.0)).clicked()
                            {
                                let mode = match self.auto_split.mode_idx {
                                    0 => AutoSplitMode::FramesPerShot(
                                        self.auto_split.frames_per_shot,
                                    ),
                                    1 => AutoSplitMode::SecondsPerShot(
                                        self.auto_split.seconds_per_shot,
                                    ),
                                    _ => AutoSplitMode::FillEvenly,
                                };
                                self.playback.pause();
                                let n = self.state.auto_split_into_shots(
                                    &self.auto_split.first_name,
                                    &self.auto_split.second_name,
                                    self.auto_split.count,
                                    self.auto_split.use_prefix,
                                    mode,
                                );
                                status_toast = Some(format!("Split into {n} named shot(s)"));
                                self.auto_split.open = false;
                            }
                            if outline_button(ui, "Cancel", Vec2::new(78.0, 30.0)).clicked() {
                                self.auto_split.open = false;
                            }
                        });
                    });
                });
            if !open {
                self.auto_split.open = false;
            }
        }

        status_toast
    }

    fn resolve_export_path(&self) -> PathBuf {
        let trimmed = self.export_output_path.trim();
        if !trimmed.is_empty() {
            return PathBuf::from(trimmed);
        }
        self.state
            .clips
            .first()
            .and_then(|c| c.source.parent_dir())
            .unwrap_or_else(|| PathBuf::from("."))
            .join("Edit")
            .join("assembly.mp4")
    }

    fn resolve_shot_output_dir(&self) -> PathBuf {
        let trimmed = self.shot_output_dir.trim();
        if !trimmed.is_empty() {
            return PathBuf::from(trimmed);
        }
        self.resolve_export_path()
            .parent()
            .map(PathBuf::from)
            .unwrap_or_else(|| PathBuf::from("Edit"))
    }

    fn show_clip_strip(&mut self, ctx: &egui::Context, ui: &mut Ui) {
        let total_dur = self.state.total_duration();
        let avail_w = ui.available_width();

        // Strip header & Zoom controls
        ui.horizontal(|ui| {
            ui.label(
                RichText::new("Edges: trim · Body: reorder · Ruler: scrub · Pink flag: Sequence OUT")
                    .size(11.0)
                    .color(TEXT_MUTED),
            );
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                if tonal_button(ui, "Fit", Vec2::new(38.0, 22.0))
                    .on_hover_text("Fit entire timeline to width")
                    .clicked()
                    && total_dur > 0.05
                {
                    self.px_per_sec = ((avail_w - 48.0) / total_dur as f32).clamp(12.0, 220.0);
                }
                ui.add_sized(
                    [110.0, 20.0],
                    egui::Slider::new(&mut self.px_per_sec, 12.0..=220.0).show_value(false),
                )
                .on_hover_text(format!("Timeline Zoom ({:.0} px/s)", self.px_per_sec));
                ui.label(RichText::new("Zoom").size(11.0).color(TEXT_MUTED));
            });
        });
        ui.add_space(4.0);

        let ruler_h = 26.0;
        let track_h = 76.0;
        let strip_h = ruler_h + track_h + 14.0;
        let side_pad = 14.0;

        Frame::new()
            .fill(BG_SURFACE_LOW)
            .stroke(Stroke::new(1.0, BORDER_SUBTLE))
            .corner_radius(CornerRadius::same(10))
            .inner_margin(Margin::same(4))
            .show(ui, |ui| {
                egui::ScrollArea::horizontal()
                    .id_salt("quick_edit_strip_scroll")
                    .show(ui, |ui| {
                        let content_w = (total_dur as f32 * self.px_per_sec + side_pad * 2.0 + 48.0)
                            .max(ui.available_width());
                        let (rect, response) = ui.allocate_exact_size(
                            Vec2::new(content_w, strip_h),
                            Sense::click_and_drag(),
                        );
                        let painter = ui.painter_at(rect);

                        // Track tray background & Ruler header
                        painter.rect_filled(rect, CornerRadius::same(8), BG_SURFACE_LOW);
                        let ruler_rect =
                            Rect::from_min_size(rect.min, Vec2::new(rect.width(), ruler_h));
                        painter.rect_filled(ruler_rect, CornerRadius::ZERO, BG_CARD);
                        painter.line_segment(
                            [
                                Pos2::new(ruler_rect.min.x, ruler_rect.max.y),
                                Pos2::new(ruler_rect.max.x, ruler_rect.max.y),
                            ],
                            Stroke::new(1.0, BORDER_SUBTLE),
                        );

                        let time_to_x =
                            |t: f64| rect.min.x + side_pad + (t as f32) * self.px_per_sec;
                        let x_to_time =
                            |x: f32| ((x - rect.min.x - side_pad) / self.px_per_sec).max(0.0) as f64;

                        // Major + Minor Ruler Ticks
                        let major_step = if self.px_per_sec > 110.0 {
                            0.5
                        } else if self.px_per_sec > 42.0 {
                            1.0
                        } else if self.px_per_sec > 20.0 {
                            2.0
                        } else {
                            5.0
                        };
                        let minor_step = major_step * 0.25;
                        let max_t = total_dur.max(6.0);
                        let mut mt = 0.0;
                        while mt <= max_t + major_step {
                            let x = time_to_x(mt);
                            let is_major = ((mt / major_step).round() * major_step - mt).abs() < 1e-4;
                            let tick_h = if is_major { 9.0 } else { 4.5 };
                            painter.line_segment(
                                [
                                    Pos2::new(x, ruler_rect.max.y - tick_h),
                                    Pos2::new(x, ruler_rect.max.y),
                                ],
                                Stroke::new(
                                    1.0,
                                    if is_major { BORDER_STRONG } else { BORDER_SUBTLE },
                                ),
                            );
                            if is_major {
                                painter.text(
                                    Pos2::new(x + 4.0, ruler_rect.min.y + 4.0),
                                    egui::Align2::LEFT_TOP,
                                    format!("{mt:.1}s"),
                                    FontId::monospace(10.0),
                                    TEXT_MUTED,
                                );
                            }
                            mt += minor_step;
                        }

                        // Draw clips with Filmstrip Thumbnails + Audio Waveforms + Trim Grips
                        let track_top = rect.min.y + ruler_h + 6.0;
                        let mut clip_rects: Vec<(usize, u64, Rect)> = Vec::new();
                        let mut acc = 0.0;
                        let hover_pos = response.hover_pos();

                        for (i, clip) in self.state.clips.iter().enumerate() {
                            let x0 = time_to_x(acc);
                            let x1 = time_to_x(acc + clip.duration());
                            let crect = Rect::from_min_max(
                                Pos2::new(x0, track_top),
                                Pos2::new(x1.max(x0 + 22.0), track_top + track_h),
                            );
                            let accent = CLIP_PALETTE[clip.color_index % CLIP_PALETTE.len()];
                            let is_sel = self.state.selected_id == Some(clip.id);

                            // Base Material clip surface
                            painter.rect_filled(
                                crect,
                                CornerRadius::same(7),
                                accent.gamma_multiply(0.32),
                            );

                            // Filmstrip thumbnails tiled cleanly across clip width
                            let cache_key = clip.source.cache_key();
                            if let Some(thumbs) = self.thumb_cache.get(&cache_key) {
                                if !thumbs.is_empty() && crect.width() > 28.0 {
                                    let inner = crect.shrink(1.5);
                                    let clip_painter = ui.painter_at(inner);
                                    let tile_h = inner.height();
                                    let tile_w = (tile_h * (16.0 / 9.0)).max(44.0);
                                    let start_frac = (clip.source_in
                                        / clip.source_duration.max(0.01))
                                    .clamp(0.0, 1.0);
                                    let end_frac = (clip.source_out
                                        / clip.source_duration.max(0.01))
                                    .clamp(0.0, 1.0);
                                    let span_frac = (end_frac - start_frac).max(0.01);
                                    let count = ((inner.width() / tile_w).ceil() as usize).max(1);
                                    let actual_w = inner.width() / count as f32;
                                    for ti in 0..count {
                                        let u = (ti as f64 + 0.5) / count as f64;
                                        let src_f = (start_frac + u * span_frac).clamp(0.0, 0.999);
                                        let thumb_idx = ((src_f * thumbs.len() as f64) as usize)
                                            .min(thumbs.len() - 1);
                                        let trect = Rect::from_min_size(
                                            Pos2::new(
                                                inner.min.x + ti as f32 * actual_w,
                                                inner.min.y,
                                            ),
                                            Vec2::new(actual_w + 0.5, inner.height()),
                                        );
                                        clip_painter.image(
                                            thumbs[thumb_idx].id(),
                                            trect,
                                            Rect::from_min_max(Pos2::ZERO, Pos2::new(1.0, 1.0)),
                                            Color32::from_rgba_unmultiplied(255, 255, 255, 170),
                                        );
                                    }
                                    // Subtle scrim so waveform & label stay razor sharp
                                    clip_painter.rect_filled(
                                        Rect::from_min_max(
                                            Pos2::new(inner.min.x, inner.min.y + inner.height() * 0.45),
                                            inner.max,
                                        ),
                                        CornerRadius::ZERO,
                                        Color32::from_rgba_unmultiplied(12, 13, 18, 135),
                                    );
                                }
                            }

                            // Audio waveform overlay along bottom band
                            if let Some(prev) = self.playback.get_clip_preview(&clip.source) {
                                if !prev.waveform.is_empty() && crect.width() > 30.0 {
                                    let wf_h = track_h * 0.36;
                                    let wf_mid = crect.max.y - wf_h * 0.5 - 4.0;
                                    let start_frac = (clip.source_in
                                        / clip.source_duration.max(0.01))
                                    .clamp(0.0, 1.0);
                                    let end_frac = (clip.source_out
                                        / clip.source_duration.max(0.01))
                                    .clamp(0.0, 1.0);
                                    let n = prev.waveform.len();
                                    let i0 = ((start_frac * n as f64) as usize)
                                        .min(n.saturating_sub(1));
                                    let i1 = ((end_frac * n as f64).ceil() as usize)
                                        .clamp(i0 + 1, n);
                                    let slice = &prev.waveform[i0..i1];
                                    let bar_w = (crect.width() - 12.0).max(1.0)
                                        / (slice.len().max(1) as f32);
                                    for (bi, &peak) in slice.iter().enumerate() {
                                        let bx = crect.min.x + 6.0 + bi as f32 * bar_w;
                                        let bh = (peak * wf_h).max(2.0);
                                        painter.line_segment(
                                            [
                                                Pos2::new(bx, wf_mid - bh * 0.5),
                                                Pos2::new(bx, wf_mid + bh * 0.5),
                                            ],
                                            Stroke::new(
                                                (bar_w * 0.72).max(1.0),
                                                Color32::from_rgba_unmultiplied(235, 244, 255, 165),
                                            ),
                                        );
                                    }
                                }
                            }

                            // Colored top bar on clip
                            painter.rect_filled(
                                Rect::from_min_size(crect.min, Vec2::new(crect.width(), 4.5)),
                                CornerRadius {
                                    nw: 7,
                                    ne: 7,
                                    sw: 0,
                                    se: 0,
                                },
                                accent,
                            );

                            // Left & Right Trim Grip Handles with hover highlight
                            let left_hover = hover_pos
                                .map(|p| crect.contains(p) && (p.x - crect.min.x).abs() <= 10.0)
                                .unwrap_or(false);
                            let right_hover = hover_pos
                                .map(|p| crect.contains(p) && (p.x - crect.max.x).abs() <= 10.0)
                                .unwrap_or(false);
                            if left_hover || right_hover {
                                ctx.set_cursor_icon(CursorIcon::ResizeHorizontal);
                            }
                            let lh_col = if left_hover {
                                Color32::WHITE
                            } else {
                                Color32::from_rgba_unmultiplied(255, 255, 255, 150)
                            };
                            let rh_col = if right_hover {
                                Color32::WHITE
                            } else {
                                Color32::from_rgba_unmultiplied(255, 255, 255, 150)
                            };
                            painter.rect_filled(
                                Rect::from_min_max(
                                    Pos2::new(crect.min.x + 1.0, crect.min.y + 6.0),
                                    Pos2::new(crect.min.x + 5.5, crect.max.y - 4.0),
                                ),
                                CornerRadius::same(2),
                                lh_col,
                            );
                            painter.rect_filled(
                                Rect::from_min_max(
                                    Pos2::new(crect.max.x - 5.5, crect.min.y + 6.0),
                                    Pos2::new(crect.max.x - 1.0, crect.max.y - 4.0),
                                ),
                                CornerRadius::same(2),
                                rh_col,
                            );

                            // Selection / outline stroke
                            painter.rect_stroke(
                                crect,
                                CornerRadius::same(7),
                                Stroke::new(
                                    if is_sel { 2.0 } else { 1.0 },
                                    if is_sel { Color32::WHITE } else { BG_INPUT },
                                ),
                                egui::StrokeKind::Inside,
                            );

                            // Floating translucent label pill inside clip
                            if crect.width() > 38.0 {
                                let label_txt = format!("{} ({:.1}s)", clip.name, clip.duration());
                                let pill_w =
                                    (label_txt.len() as f32 * 6.4 + 12.0).min(crect.width() - 18.0);
                                let pill_rect = Rect::from_min_size(
                                    Pos2::new(crect.min.x + 9.0, crect.min.y + 8.0),
                                    Vec2::new(pill_w.max(20.0), 18.0),
                                );
                                painter.rect_filled(
                                    pill_rect,
                                    CornerRadius::same(5),
                                    Color32::from_rgba_unmultiplied(15, 16, 22, 200),
                                );
                                painter.text(
                                    Pos2::new(pill_rect.min.x + 5.0, pill_rect.center().y),
                                    egui::Align2::LEFT_CENTER,
                                    label_txt,
                                    FontId::proportional(10.5),
                                    TEXT_HEADING,
                                );
                            }

                            clip_rects.push((i, clip.id, crect));
                            acc += clip.duration();
                        }

                        // Dim region past Sequence OUT
                        let out_t = self.state.export_duration();
                        let out_x = time_to_x(out_t);
                        if out_t < total_dur - 0.01 {
                            let dim_rect = Rect::from_min_max(
                                Pos2::new(out_x, track_top),
                                Pos2::new(time_to_x(total_dur), track_top + track_h),
                            );
                            painter.rect_filled(
                                dim_rect,
                                CornerRadius::ZERO,
                                Color32::from_rgba_unmultiplied(0, 0, 0, 155),
                            );
                        }

                        // Pink Sequence OUT marker
                        if total_dur > 0.0 {
                            painter.line_segment(
                                [Pos2::new(out_x, rect.min.y), Pos2::new(out_x, rect.max.y)],
                                Stroke::new(2.0, ACCENT_PINK),
                            );
                            let flag = Rect::from_center_size(
                                Pos2::new(out_x, ruler_rect.min.y + 11.0),
                                Vec2::new(28.0, 15.0),
                            );
                            painter.rect_filled(flag, CornerRadius::same(4), ACCENT_PINK);
                            painter.text(
                                flag.center(),
                                egui::Align2::CENTER_CENTER,
                                "OUT",
                                FontId::proportional(9.0),
                                Color32::WHITE,
                            );
                        }

                        // Amber Playhead Needle with Triangular Top Cap
                        let ph_x = time_to_x(self.state.playhead);
                        painter.line_segment(
                            [Pos2::new(ph_x, rect.min.y + 8.0), Pos2::new(ph_x, rect.max.y)],
                            Stroke::new(2.0, ACCENT_PLAYHEAD),
                        );
                        painter.add(egui::Shape::convex_polygon(
                            vec![
                                Pos2::new(ph_x - 6.0, rect.min.y + 1.0),
                                Pos2::new(ph_x + 6.0, rect.min.y + 1.0),
                                Pos2::new(ph_x, rect.min.y + 10.0),
                            ],
                            ACCENT_PLAYHEAD,
                            Stroke::NONE,
                        ));

                        // Pointer interactions
                        if let Some(pos) = response.interact_pointer_pos() {
                            if response.drag_started() || response.clicked() {
                                self.drag_anchor_x = pos.x;
                                if total_dur > 0.0
                                    && (pos.x - out_x).abs() <= 11.0
                                    && pos.y <= ruler_rect.max.y + 8.0
                                {
                                    if response.drag_started() {
                                        self.state.push_undo();
                                    }
                                    self.drag = DragAction::DragOutMarker;
                                    self.drag_orig_val = out_t;
                                } else if pos.y <= ruler_rect.max.y {
                                    self.drag = DragAction::ScrubRuler;
                                    self.playback.pause();
                                    self.state.playhead =
                                        x_to_time(pos.x).clamp(0.0, self.state.export_duration());
                                    self.playback.seek_paused(&self.state, self.state.playhead);
                                } else if let Some(&(idx, id, crect)) =
                                    clip_rects.iter().find(|(_, _, r)| r.contains(pos))
                                {
                                    self.state.selected_id = Some(id);
                                    let clip_in = self.state.clips[idx].source_in;
                                    let clip_out = self.state.clips[idx].source_out;
                                    if (pos.x - crect.min.x).abs() <= 10.0 {
                                        if response.drag_started() {
                                            self.state.push_undo();
                                        }
                                        self.drag = DragAction::TrimIn(id);
                                        self.drag_orig_val = clip_in;
                                    } else if (pos.x - crect.max.x).abs() <= 10.0 {
                                        if response.drag_started() {
                                            self.state.push_undo();
                                        }
                                        self.drag = DragAction::TrimOut(id);
                                        self.drag_orig_val = clip_out;
                                    } else {
                                        self.drag = DragAction::Reorder(idx);
                                    }
                                }
                            }

                            if response.dragged() {
                                let dx = pos.x - self.drag_anchor_x;
                                let dt = (dx / self.px_per_sec) as f64;
                                match self.drag {
                                    DragAction::ScrubRuler => {
                                        self.playback.pause();
                                        self.state.playhead = x_to_time(pos.x)
                                            .clamp(0.0, self.state.export_duration());
                                        self.playback.seek_paused(&self.state, self.state.playhead);
                                    }
                                    DragAction::DragOutMarker => {
                                        let new_out =
                                            x_to_time(pos.x).clamp(MIN_CLIP_DURATION, total_dur);
                                        self.state.set_sequence_out(Some(new_out), false);
                                    }
                                    DragAction::TrimIn(id) => {
                                        ctx.set_cursor_icon(CursorIcon::ResizeHorizontal);
                                        self.playback.pause();
                                        self.state.trim_clip_in(id, self.drag_orig_val + dt, false);
                                    }
                                    DragAction::TrimOut(id) => {
                                        ctx.set_cursor_icon(CursorIcon::ResizeHorizontal);
                                        self.playback.pause();
                                        self.state
                                            .trim_clip_out(id, self.drag_orig_val + dt, false);
                                    }
                                    DragAction::Reorder(from_idx) => {
                                        ctx.set_cursor_icon(CursorIcon::Grabbing);
                                        if dx.abs() > 14.0 {
                                            if let Some(&(to_idx, _, target_rect)) = clip_rects
                                                .iter()
                                                .find(|(_, _, r)| pos.x >= r.min.x && pos.x <= r.max.x)
                                            {
                                                painter.line_segment(
                                                    [
                                                        Pos2::new(target_rect.min.x, track_top),
                                                        Pos2::new(
                                                            target_rect.min.x,
                                                            track_top + track_h,
                                                        ),
                                                    ],
                                                    Stroke::new(3.0, ACCENT_BLUE),
                                                );
                                                if to_idx != from_idx
                                                    && self.state.reorder_clip(from_idx, to_idx)
                                                {
                                                    self.drag = DragAction::Reorder(to_idx);
                                                    self.drag_anchor_x = pos.x;
                                                }
                                            }
                                        }
                                    }
                                    DragAction::None => {}
                                }
                            }
                        }
                        if response.drag_stopped() {
                            self.drag = DragAction::None;
                        }
                    });
            });
    }
}

fn probe_image_dimensions_fast(path: &std::path::Path) -> Option<(u32, u32)> {
    let is_exr = path
        .extension()
        .and_then(|e| e.to_str())
        .is_some_and(|e| e.eq_ignore_ascii_case("exr"));
    if is_exr {
        if let Ok(h) = mc_native::read_exr_header(path) {
            return Some((h.full_width.max(1) as u32, h.full_height.max(1) as u32));
        }
    } else if let Ok((w, h)) = image::image_dimensions(path) {
        return Some((w.max(1), h.max(1)));
    }
    mc_core::image_io::read_image_f32(path)
        .ok()
        .map(|im| (im.width.max(1), im.height.max(1)))
}

fn format_timecode(secs: f64, fps: f64) -> String {
    let s = secs.max(0.0);
    let mins = (s as u64) / 60;
    let rem_s = (s as u64) % 60;
    let frames = ((s - s.floor()) * fps.max(1.0)).floor() as u64;
    format!("{mins:02}:{rem_s:02}:{frames:02}")
}
