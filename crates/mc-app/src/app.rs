use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::Instant;

use egui::{
    Align, Color32, CornerRadius, Frame, Key, Layout, Margin, RichText, Sense, Stroke, Ui, Vec2,
};
use mc_core::color_detection::{colorspace_badge_rgb, detect_colorspace};
use mc_core::job_queue::{JobPayload, JobQueue, JobStatus};
use mc_core::preflight::{run_preflight_image, run_preflight_video};
use mc_core::process_utils::format_elapsed;
use mc_core::sequence::{
    group_image_sequences, is_image_path, is_video_path, suggest_workflow_on_import, AutoWorkflow,
};
use mc_core::settings::{
    delete_user_preset, load_user_presets, save_user_preset, AppSettings, BitDepth,
    ImageConversionSettings, ImageFormat, ImageOutputMode, OcioProfile, UserPreset,
    VideoConversionSettings, VideoOutputMode,
};
use mc_core::video_converter::detect_available_hw_encoders;
use mc_native::OcioConfig;

use crate::theme::{
    apply_studio_theme, danger_button, gradient_progress_bar, outline_button, paint_dashed_rect,
    pill_badge, primary_button, tab_button, tonal_button, ACCENT_AMBER, ACCENT_BLUE,
    ACCENT_BLUE_SOFT, ACCENT_GREEN_BRIGHT, ACCENT_RED, BG_CANVAS, BG_CARD,
    BG_CARD_HIGH, BG_HOVER, BG_SURFACE_LOW, BORDER_STRONG, BORDER_SUBTLE, TEXT_HEADING, TEXT_HINT,
    TEXT_MUTED, TEXT_PRIMARY, TEXT_SECONDARY,
};
use crate::ui::dialogs::{
    show_about_dialog, show_batch_errors_dialog, show_custom_colorspace_dialog,
    show_diagnostics_dialog, show_exr_inspector_dialog, show_preflight_dialog,
    show_settings_dialog, DialogStates,
};
use crate::ui::edit_tab::QuickEditUi;
use crate::ui::image_panel::show_image_panel;
use crate::ui::video_panel::{show_video_panel, VideoClipPreviewState};

const MEDIA_EXTENSIONS: &[&str] = &[
    "mp4", "mov", "avi", "mkv", "webm", "mxf", "m4v", "exr", "jpg", "jpeg", "png", "tif", "tiff",
];

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum ActiveTab {
    Video,
    Image,
    Edit,
}

struct FileEntry {
    path: PathBuf,
    ext_upper: String,
    size_label: String,
    detected_cs: String,
}

pub struct MultiConverterApp {
    active_tab: ActiveTab,
    app_settings: AppSettings,
    video_settings: VideoConversionSettings,
    image_settings: ImageConversionSettings,
    video_preview: VideoClipPreviewState,
    ocio_config: Option<OcioConfig>,
    hw_encoders: Vec<String>,
    user_presets: Vec<UserPreset>,
    files: Vec<FileEntry>,
    selected_files: HashSet<PathBuf>,
    last_clicked_idx: Option<usize>,
    colorspace_overrides: HashMap<String, String>,
    sequence_summary: String,
    job_queue: JobQueue,
    active_workers: usize,
    was_busy: bool,
    batch_start: Option<Instant>,
    last_done_banner: Option<String>,
    last_output_dir: Option<PathBuf>,
    quick_edit: QuickEditUi,
    dialogs: DialogStates,
    status_message: String,
}

impl MultiConverterApp {
    pub fn new(cc: &eframe::CreationContext<'_>) -> Self {
        apply_studio_theme(&cc.egui_ctx);

        let mut app_settings = AppSettings::load();
        app_settings.tool_paths.ocio_profile = app_settings.tool_paths.resolved_ocio_profile();
        app_settings.tool_paths.use_custom_ocio =
            app_settings.tool_paths.ocio_profile == OcioProfile::Custom;
        let ffmpeg = app_settings.effective_ffmpeg();
        let ffprobe = app_settings.effective_ffprobe();
        let workers = app_settings.conversion.max_workers.clamp(1, 8);

        let ocio_config = app_settings
            .tool_paths
            .ocio_profile
            .load_config(&app_settings.tool_paths.ocio_config_path)
            .ok()
            .or_else(|| OcioConfig::aces_2_0_cg().ok())
            .or_else(|| OcioConfig::bundled_default().ok());

        let hw_encoders = detect_available_hw_encoders(&ffmpeg);
        let user_presets = load_user_presets();

        let mut video_settings = VideoConversionSettings::default();
        video_settings.ffmpeg_path = ffmpeg.clone();
        video_settings.ffprobe_path = ffprobe;
        video_settings.ocio_profile = app_settings.tool_paths.ocio_profile;
        video_settings.ocio_config_path = app_settings.tool_paths.ocio_config_path.clone();

        let mut image_settings = ImageConversionSettings::default();
        image_settings.ffmpeg_path = ffmpeg.clone();
        image_settings.ocio_profile = app_settings.tool_paths.ocio_profile;
        image_settings.use_custom_ocio = app_settings.tool_paths.use_custom_ocio;
        image_settings.ocio_config_path = app_settings.tool_paths.ocio_config_path.clone();

        let quick_edit = QuickEditUi::new(ffmpeg);
        quick_edit
            .playback
            .set_ocio_preview(ocio_config.as_ref(), &quick_edit.preview_display);

        Self {
            active_tab: ActiveTab::Video,
            app_settings,
            video_settings,
            image_settings,
            video_preview: VideoClipPreviewState::default(),
            ocio_config,
            hw_encoders,
            user_presets,
            files: Vec::new(),
            selected_files: HashSet::new(),
            last_clicked_idx: None,
            colorspace_overrides: HashMap::new(),
            sequence_summary: String::new(),
            job_queue: JobQueue::new(workers),
            active_workers: workers,
            was_busy: false,
            batch_start: None,
            last_done_banner: None,
            last_output_dir: None,
            quick_edit,
            dialogs: DialogStates::default(),
            status_message: "Ready — drop video or image files anywhere".into(),
        }
    }

    fn reload_ocio(&mut self) {
        let profile = self.app_settings.tool_paths.resolved_ocio_profile();
        self.app_settings.tool_paths.ocio_profile = profile;
        self.app_settings.tool_paths.use_custom_ocio = profile == OcioProfile::Custom;
        self.ocio_config = profile
            .load_config(&self.app_settings.tool_paths.ocio_config_path)
            .ok();
        self.quick_edit.playback.set_ocio_preview(
            self.ocio_config.as_ref(),
            &self.quick_edit.preview_display,
        );
    }

    fn refresh_colorspace_indicators(&mut self) {
        for entry in &mut self.files {
            let is_vid = is_video_path(&entry.path);
            let det = detect_colorspace(
                &entry.path,
                &self.colorspace_overrides,
                &self.app_settings.color_detection,
                is_vid,
            );
            entry.detected_cs = det.colorspace;
        }
    }

    fn sync_tool_paths(&mut self) {
        let ff = self.app_settings.effective_ffmpeg();
        let fp = self.app_settings.effective_ffprobe();
        let profile = self.app_settings.tool_paths.resolved_ocio_profile();
        self.app_settings.tool_paths.ocio_profile = profile;
        self.app_settings.tool_paths.use_custom_ocio = profile == OcioProfile::Custom;
        self.video_settings.ffmpeg_path = ff.clone();
        self.video_settings.ffprobe_path = fp;
        self.video_settings.ocio_profile = profile;
        self.video_settings.ocio_config_path = self.app_settings.tool_paths.ocio_config_path.clone();
        self.image_settings.ffmpeg_path = ff.clone();
        self.image_settings.ocio_profile = profile;
        self.image_settings.use_custom_ocio = self.app_settings.tool_paths.use_custom_ocio;
        self.image_settings.ocio_config_path = self.app_settings.tool_paths.ocio_config_path.clone();
        self.quick_edit.playback.set_ffmpeg_path(ff.clone());
        self.hw_encoders = detect_available_hw_encoders(&ff);
        self.reload_ocio();
        self.refresh_colorspace_indicators();

        let desired_workers = self.app_settings.conversion.max_workers.clamp(1, 8);
        if desired_workers != self.active_workers && !self.job_queue.is_busy() {
            self.job_queue = JobQueue::new(desired_workers);
            self.active_workers = desired_workers;
        }
    }

    fn pick_media_files(&mut self) {
        if let Some(files) = rfd::FileDialog::new()
            .add_filter("Media Files", MEDIA_EXTENSIONS)
            .pick_files()
        {
            self.add_paths(files);
        }
    }

    fn pick_media_folder(&mut self) {
        if let Some(folder) = rfd::FileDialog::new().pick_folder() {
            self.add_paths(vec![folder]);
        }
    }

    fn add_paths(&mut self, incoming: Vec<PathBuf>) {
        let had_files_before = !self.files.is_empty();
        let mut expanded = Vec::new();
        let mut loose_images = Vec::new();
        for p in incoming {
            if p.is_file() && is_image_path(&p) {
                loose_images.push(p);
            } else if p.is_file() && is_video_path(&p) {
                expanded.push(p);
            } else if p.is_dir() {
                if let Ok(entries) = fs::read_dir(&p) {
                    let mut dir_files: Vec<PathBuf> = entries
                        .flatten()
                        .map(|e| e.path())
                        .filter(|ep| ep.is_file() && (is_image_path(ep) || is_video_path(ep)))
                        .collect();
                    dir_files.sort();
                    expanded.extend(dir_files);
                }
            }
        }
        if !loose_images.is_empty() {
            if self.app_settings.conversion.auto_expand_sequence {
                for grp in group_image_sequences(&loose_images) {
                    expanded.extend(grp.files);
                }
            } else {
                expanded.extend(loose_images);
            }
        }
        if expanded.is_empty() {
            return;
        }

        let existing: HashSet<PathBuf> = self.files.iter().map(|f| f.path.clone()).collect();
        let mut newly_added = Vec::new();
        for path in expanded {
            if !existing.contains(&path) && !newly_added.contains(&path) {
                newly_added.push(path);
            }
        }
        if newly_added.is_empty() {
            return;
        }

        for path in &newly_added {
            let size = fs::metadata(path).map(|m| m.len()).unwrap_or(0);
            let ext_upper = path
                .extension()
                .and_then(|s| s.to_str())
                .map(|s| format!(".{}", s.to_ascii_uppercase()))
                .unwrap_or_default();
            let is_vid = is_video_path(path);
            let det = detect_colorspace(
                path,
                &self.colorspace_overrides,
                &self.app_settings.color_detection,
                is_vid,
            );
            self.files.push(FileEntry {
                path: path.clone(),
                ext_upper,
                size_label: format_size(size),
                detected_cs: det.colorspace,
            });
        }

        let all_paths: Vec<PathBuf> = self.files.iter().map(|f| f.path.clone()).collect();
        self.refresh_sequence_summary(&all_paths);

        let suggestion = suggest_workflow_on_import(
            &all_paths,
            &newly_added,
            self.active_tab == ActiveTab::Edit,
            had_files_before,
            &self.colorspace_overrides,
            &self.app_settings.color_detection,
        );
        match suggestion {
            AutoWorkflow::VideoTab { output_mode } => {
                self.active_tab = ActiveTab::Video;
                self.video_settings.output_mode = output_mode;
            }
            AutoWorkflow::ImageTab {
                output_mode,
                format,
                bit_depth,
                input_colorspace,
                output_colorspace,
            } => {
                self.active_tab = ActiveTab::Image;
                self.image_settings.output_mode = output_mode;
                self.image_settings.format = format;
                self.image_settings.bit_depth = bit_depth;
                self.image_settings.input_colorspace = input_colorspace;
                self.image_settings.output_colorspace = output_colorspace;
            }
            AutoWorkflow::NoChange => {}
        }

        if self.active_tab == ActiveTab::Edit {
            let ff = self.app_settings.effective_ffmpeg();
            let fp = self.app_settings.effective_ffprobe();
            self.quick_edit.sync_from_files(&all_paths, &ff, &fp);
        }

        self.status_message = format!(
            "Added {} file(s) · {} total",
            newly_added.len(),
            self.files.len()
        );
    }

    fn remove_selected_files(&mut self) {
        if self.selected_files.is_empty() {
            return;
        }
        let sel = self.selected_files.clone();
        self.files.retain(|e| !sel.contains(&e.path));
        self.selected_files.clear();
        self.last_clicked_idx = None;
        let all: Vec<PathBuf> = self.files.iter().map(|f| f.path.clone()).collect();
        self.refresh_sequence_summary(&all);
    }

    fn refresh_sequence_summary(&mut self, all_paths: &[PathBuf]) {
        let groups = group_image_sequences(all_paths);
        let lines: Vec<String> = groups
            .into_iter()
            .filter(|g| g.files.len() > 1 && g.first_frame.is_some())
            .map(|g| {
                format!(
                    "{}: {} frames ({}–{})",
                    g.name,
                    g.files.len(),
                    g.first_frame.unwrap_or_default(),
                    g.last_frame.unwrap_or_default()
                )
            })
            .collect();
        self.sequence_summary = lines.join("  ·  ");
    }

    fn request_start_conversion(&mut self) {
        if self.files.is_empty() {
            self.status_message = "No files selected to convert".into();
            return;
        }
        let all_paths: Vec<PathBuf> = self.files.iter().map(|f| f.path.clone()).collect();

        let report = match self.active_tab {
            ActiveTab::Video => {
                let mut s = self.video_settings.clone();
                s.ffmpeg_path = self.app_settings.effective_ffmpeg();
                run_preflight_video(&all_paths, &s)
            }
            ActiveTab::Image => {
                let mut s = self.image_settings.clone();
                s.ffmpeg_path = self.app_settings.effective_ffmpeg();
                s.sequence_gap_policy = self.app_settings.conversion.sequence_gap_policy;
                run_preflight_image(&all_paths, &s, self.ocio_config.is_some())
            }
            ActiveTab::Edit => return,
        };

        if report.has_errors()
            || (self.app_settings.conversion.strict_preflight && report.has_warnings())
        {
            self.dialogs.preflight_report = report;
            self.dialogs.preflight_open = true;
            self.dialogs.preflight_pending_action = true;
            return;
        }

        self.enqueue_current_conversion();
    }

    fn enqueue_current_conversion(&mut self) {
        let all_paths: Vec<PathBuf> = self.files.iter().map(|f| f.path.clone()).collect();
        if all_paths.is_empty() {
            return;
        }
        self.last_done_banner = None;
        self.batch_start = Some(Instant::now());

        match self.active_tab {
            ActiveTab::Video => {
                let mut settings = self.video_settings.clone();
                settings.collision_policy = self.app_settings.conversion.collision_policy;
                settings.metadata_policy = self.app_settings.conversion.metadata_policy;
                settings.ffmpeg_path = self.app_settings.effective_ffmpeg();
                settings.ffprobe_path = self.app_settings.effective_ffprobe();
                settings.ocio_profile = self.app_settings.tool_paths.resolved_ocio_profile();
                settings.ocio_config_path = self.app_settings.tool_paths.ocio_config_path.clone();
                for path in &all_paths {
                    self.job_queue.enqueue(JobPayload::Video {
                        input_path: path.clone(),
                        settings: settings.clone(),
                    });
                }
                self.status_message = format!("Queued {} video job(s)", all_paths.len());
            }
            ActiveTab::Image => {
                let mut settings = self.image_settings.clone();
                settings.collision_policy = self.app_settings.conversion.collision_policy;
                settings.sequence_gap_policy = self.app_settings.conversion.sequence_gap_policy;
                settings.metadata_policy = self.app_settings.conversion.metadata_policy;
                settings.ffmpeg_path = self.app_settings.effective_ffmpeg();
                settings.colorspace_overrides = self.colorspace_overrides.clone();
                settings.color_detection = self.app_settings.color_detection.clone();

                if settings.output_mode == ImageOutputMode::SequenceToMp4 {
                    let groups = group_image_sequences(&all_paths);
                    let count = groups.len();
                    for g in groups {
                        self.job_queue.enqueue(JobPayload::SequenceToMp4 {
                            sequence_name: g.name,
                            files: g.files,
                            settings: settings.clone(),
                        });
                    }
                    self.status_message = format!("Queued {count} sequence-to-MP4 job(s)");
                } else {
                    for path in &all_paths {
                        self.job_queue.enqueue(JobPayload::Image {
                            input_path: path.clone(),
                            settings: settings.clone(),
                        });
                    }
                    self.status_message = format!("Queued {} image job(s)", all_paths.len());
                }
            }
            ActiveTab::Edit => {}
        }
    }

    fn export_report_dialog(&mut self, csv_format: bool) {
        let (label, ext, fname) = if csv_format {
            ("CSV", "csv", "conversion-report.csv")
        } else {
            ("JSON", "json", "conversion-report.json")
        };
        if let Some(p) = rfd::FileDialog::new()
            .add_filter(label, &[ext])
            .set_file_name(fname)
            .save_file()
        {
            let res = if csv_format {
                self.job_queue.export_report_csv(&p)
            } else {
                self.job_queue.export_report_json(&p)
            };
            match res {
                Ok(()) => self.status_message = format!("Saved report: {}", p.display()),
                Err(e) => self.status_message = format!("Report error: {e}"),
            }
        }
    }

    fn show_menu_bar(&mut self, ctx: &egui::Context) {
        egui::TopBottomPanel::top("top_menu_bar")
            .frame(
                Frame::new()
                    .fill(BG_SURFACE_LOW)
                    .stroke(Stroke::new(1.0, BORDER_SUBTLE))
                    .inner_margin(Margin::symmetric(14, 7)),
            )
            .show(ctx, |ui| {
                egui::menu::bar(ui, |ui| {
                    ui.menu_button(RichText::new("File").size(12.5), |ui| {
                        if ui.button("Open Files…   (Ctrl+O)").clicked() {
                            ui.close_menu();
                            self.pick_media_files();
                        }
                        if ui.button("Open Folder…  (Ctrl+Shift+O)").clicked() {
                            ui.close_menu();
                            self.pick_media_folder();
                        }
                        ui.separator();
                        if ui.button("Export Report (JSON)…").clicked() {
                            ui.close_menu();
                            self.export_report_dialog(false);
                        }
                        if ui.button("Export Report (CSV)…").clicked() {
                            ui.close_menu();
                            self.export_report_dialog(true);
                        }
                        ui.separator();
                        if ui.button("Exit   (Ctrl+Q)").clicked() {
                            ctx.send_viewport_cmd(egui::ViewportCommand::Close);
                        }
                    });

                    ui.menu_button(RichText::new("Edit").size(12.5), |ui| {
                        if ui.button("Select All Files").clicked() {
                            self.selected_files = self.files.iter().map(|f| f.path.clone()).collect();
                            ui.close_menu();
                        }
                        if ui.button("Remove Selected Files").clicked() {
                            self.remove_selected_files();
                            ui.close_menu();
                        }
                        if ui.button("Clear File List").clicked() {
                            self.files.clear();
                            self.selected_files.clear();
                            self.sequence_summary.clear();
                            ui.close_menu();
                        }
                        ui.separator();
                        if ui.button("Settings…").clicked() {
                            self.dialogs.settings_open = true;
                            ui.close_menu();
                        }
                    });

                    ui.menu_button(RichText::new("Presets").size(12.5), |ui| {
                        ui.menu_button("Video", |ui| {
                            if ui.button("YouTube 1080p").clicked() {
                                self.active_tab = ActiveTab::Video;
                                self.video_settings.output_mode = VideoOutputMode::VideoFile;
                                self.video_settings.container = "MP4".into();
                                self.video_settings.codec = "H.264 (libx264)".into();
                                self.video_settings.audio_codec = "AAC".into();
                                self.video_settings.resolution = "1080p (1920x1080)".into();
                                self.video_settings.quality_mode = "CRF (Constant Quality)".into();
                                self.video_settings.crf = 18;
                                self.video_settings.preset = "slow".into();
                                ui.close_menu();
                            }
                            if ui.button("YouTube 4K").clicked() {
                                self.active_tab = ActiveTab::Video;
                                self.video_settings.output_mode = VideoOutputMode::VideoFile;
                                self.video_settings.container = "MP4".into();
                                self.video_settings.codec = "H.264 (libx264)".into();
                                self.video_settings.audio_codec = "AAC".into();
                                self.video_settings.resolution = "4K (3840x2160)".into();
                                self.video_settings.quality_mode = "CRF (Constant Quality)".into();
                                self.video_settings.crf = 18;
                                self.video_settings.preset = "slow".into();
                                ui.close_menu();
                            }
                            if ui.button("Web VP9").clicked() {
                                self.active_tab = ActiveTab::Video;
                                self.video_settings.output_mode = VideoOutputMode::VideoFile;
                                self.video_settings.container = "WebM".into();
                                self.video_settings.codec = "VP9".into();
                                self.video_settings.audio_codec = "Opus".into();
                                self.video_settings.quality_mode = "CRF (Constant Quality)".into();
                                self.video_settings.crf = 28;
                                self.video_settings.preset = "medium".into();
                                ui.close_menu();
                            }
                            if ui.button("High Quality Archive").clicked() {
                                self.active_tab = ActiveTab::Video;
                                self.video_settings.output_mode = VideoOutputMode::VideoFile;
                                self.video_settings.container = "MKV".into();
                                self.video_settings.codec = "H.265 (libx265)".into();
                                self.video_settings.audio_codec = "Copy".into();
                                self.video_settings.resolution = "Original".into();
                                self.video_settings.quality_mode = "CRF (Constant Quality)".into();
                                self.video_settings.crf = 16;
                                self.video_settings.preset = "slow".into();
                                ui.close_menu();
                            }
                            ui.separator();
                            if ui.button("Video → EXR (ACEScg DWAA)").clicked() {
                                self.active_tab = ActiveTab::Video;
                                self.video_settings.output_mode = VideoOutputMode::ImageSequence;
                                self.video_settings.sequence_format = ImageFormat::Exr;
                                self.video_settings.sequence_exr_compression =
                                    mc_native::ExrCompression::Dwaa;
                                self.video_settings.sequence_colorspace = "ACEScg".into();
                                self.video_settings.suffix = "_acescg".into();
                                ui.close_menu();
                            }
                        });
                        ui.menu_button("Image", |ui| {
                            if ui.button("EXR (ACEScg) → JPG").clicked() {
                                self.active_tab = ActiveTab::Image;
                                self.image_settings.output_mode = ImageOutputMode::ImageFiles;
                                self.image_settings.format = ImageFormat::Jpeg;
                                self.image_settings.bit_depth = BitDepth::U8;
                                self.image_settings.input_colorspace = "ACEScg".into();
                                self.image_settings.output_colorspace = "sRGB - Display".into();
                                ui.close_menu();
                            }
                            if ui.button("Images → EXR (ACEScg DWAA)").clicked() {
                                self.active_tab = ActiveTab::Image;
                                self.image_settings.output_mode = ImageOutputMode::ImageFiles;
                                self.image_settings.format = ImageFormat::Exr;
                                self.image_settings.bit_depth = BitDepth::F16;
                                self.image_settings.exr_compression =
                                    mc_native::ExrCompression::Dwaa;
                                self.image_settings.input_colorspace = "Auto-detect".into();
                                self.image_settings.output_colorspace = "ACEScg".into();
                                ui.close_menu();
                            }
                        });
                        ui.separator();
                        let can_save_preset = self.active_tab != ActiveTab::Edit;
                        ui.add_enabled_ui(can_save_preset, |ui| {
                            if ui
                                .button("Save Current Settings as Preset…")
                                .on_disabled_hover_text(
                                    "Switch to the Video or Image tab to save a conversion preset",
                                )
                                .clicked()
                            {
                                self.dialogs.save_preset_open = true;
                                ui.close_menu();
                            }
                        });
                        if !self.user_presets.is_empty() {
                            ui.separator();
                            let presets = self.user_presets.clone();
                            let mut to_delete: Option<UserPreset> = None;
                            for preset in presets {
                                ui.horizontal(|ui| {
                                    if ui.button(&preset.name).clicked() {
                                        if preset.kind == "video" {
                                            if let Ok(mut v) =
                                                serde_json::from_value::<VideoConversionSettings>(
                                                    preset.settings.clone(),
                                                )
                                            {
                                                v.output_dir =
                                                    self.video_settings.output_dir.clone();
                                                v.ffmpeg_path =
                                                    self.app_settings.effective_ffmpeg();
                                                v.ffprobe_path =
                                                    self.app_settings.effective_ffprobe();
                                                self.video_settings = v;
                                                self.active_tab = ActiveTab::Video;
                                            }
                                        } else if let Ok(mut im) =
                                            serde_json::from_value::<ImageConversionSettings>(
                                                preset.settings.clone(),
                                            )
                                        {
                                            im.output_dir =
                                                self.image_settings.output_dir.clone();
                                            im.ffmpeg_path = self.app_settings.effective_ffmpeg();
                                            self.image_settings = im;
                                            self.active_tab = ActiveTab::Image;
                                        }
                                        self.status_message =
                                            format!("Loaded preset '{}'", preset.name);
                                        ui.close_menu();
                                    }
                                    if ui
                                        .small_button("✕")
                                        .on_hover_text("Delete preset")
                                        .clicked()
                                    {
                                        to_delete = Some(preset);
                                    }
                                });
                            }
                            if let Some(del) = to_delete {
                                let _ = delete_user_preset(&del);
                                self.user_presets = load_user_presets();
                                self.status_message = format!("Deleted preset '{}'", del.name);
                            }
                        }
                    });

                    ui.menu_button(RichText::new("Help").size(12.5), |ui| {
                        if self.app_settings.conversion.show_diagnostics_menu
                            && ui.button("Diagnostics…").clicked()
                        {
                            self.dialogs.diagnostics_open = true;
                            ui.close_menu();
                        }
                        if ui.button("Open Log File").clicked() {
                            let _ = open::that(AppSettings::log_file());
                            ui.close_menu();
                        }
                        ui.separator();
                        if ui.button("About Multi-Converter").clicked() {
                            self.dialogs.about_open = true;
                            ui.close_menu();
                        }
                    });

                    // Right-aligned app branding + live native engine status pill
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        ui.label(
                            RichText::new("CONVERTER")
                                .size(12.5)
                                .color(TEXT_MUTED),
                        );
                        ui.label(
                            RichText::new("MULTI")
                                .strong()
                                .size(12.5)
                                .color(ACCENT_BLUE),
                        );
                        ui.add_space(10.0);
                        let (ocio_lbl, ocio_col) = if self.ocio_config.is_some() {
                            (
                                format!(
                                    "{} ✓",
                                    self.app_settings.tool_paths.resolved_ocio_profile().short_badge()
                                ),
                                ACCENT_GREEN_BRIGHT,
                            )
                        } else {
                            ("OCIO Missing".to_string(), ACCENT_RED)
                        };
                        pill_badge(ui, &ocio_lbl, ocio_col, ocio_col.gamma_multiply(0.14));
                    });
                });
            });
    }

    fn show_left_panel(&mut self, ctx: &egui::Context, ui: &mut Ui) {
        let is_dragging_files = ctx.input(|i| !i.raw.hovered_files.is_empty());

        // 1. Dashed Drop Zone (matches Python drop_area.py with Material elevation)
        let drop_h = if self.sequence_summary.is_empty() { 104.0 } else { 124.0 };
        let (drop_rect, drop_resp) =
            ui.allocate_exact_size(Vec2::new(ui.available_width(), drop_h), Sense::click());
        let drop_active = is_dragging_files || drop_resp.hovered();
        let drop_bg = if is_dragging_files {
            ACCENT_BLUE_SOFT
        } else if drop_resp.hovered() {
            BG_CARD_HIGH
        } else {
            BG_CARD
        };
        let border_col = if drop_active { ACCENT_BLUE } else { BORDER_STRONG };

        ui.painter()
            .rect_filled(drop_rect, CornerRadius::same(12), drop_bg);
        paint_dashed_rect(
            ui.painter(),
            drop_rect.shrink(1.0),
            Stroke::new(1.6, border_col),
            7.0,
            5.0,
        );

        let mut content_ui = ui.new_child(
            egui::UiBuilder::new()
                .max_rect(drop_rect.shrink(10.0))
                .layout(Layout::top_down(Align::Center)),
        );
        content_ui.add_space(if self.sequence_summary.is_empty() { 16.0 } else { 10.0 });
        content_ui.label(
            RichText::new(if is_dragging_files {
                "Release to add media files"
            } else {
                "Drop files or folders here"
            })
            .strong()
            .size(15.0)
            .color(if drop_active { TEXT_HEADING } else { TEXT_SECONDARY }),
        );
        content_ui.add_space(2.0);
        content_ui.label(
            RichText::new("Video (MP4, MOV, MKV, WebM) or Images (EXR, JPG, PNG, TIFF)")
                .size(11.0)
                .color(TEXT_HINT),
        );
        if !self.sequence_summary.is_empty() {
            content_ui.add_space(6.0);
            pill_badge(
                &mut content_ui,
                &self.sequence_summary,
                ACCENT_BLUE,
                ACCENT_BLUE.gamma_multiply(0.16),
            );
        }
        if drop_resp.clicked() {
            self.pick_media_files();
        }

        ui.add_space(8.0);

        // 2. Action buttons directly under drop zone (matching Python drop_area.py)
        ui.horizontal(|ui| {
            if tonal_button(ui, "+ Add Files", Vec2::new(96.0, 30.0)).clicked() {
                self.pick_media_files();
            }
            if tonal_button(ui, "+ Folder", Vec2::new(82.0, 30.0)).clicked() {
                self.pick_media_folder();
            }
            if outline_button(ui, "Clear", Vec2::new(66.0, 30.0)).clicked() {
                self.files.clear();
                self.selected_files.clear();
                self.last_clicked_idx = None;
                self.sequence_summary.clear();
            }
        });

        ui.add_space(10.0);

        // 3. Files header
        ui.horizontal(|ui| {
            ui.label(RichText::new("Files").strong().size(13.0).color(TEXT_SECONDARY));
            pill_badge(
                ui,
                &format!("{}", self.files.len()),
                TEXT_SECONDARY,
                BG_CARD_HIGH,
            );
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                if !self.files.is_empty()
                    && ui
                        .add(
                            egui::Button::new(RichText::new("Select All").size(11.0).color(TEXT_MUTED))
                                .frame(false),
                        )
                        .clicked()
                {
                    if self.selected_files.len() == self.files.len() {
                        self.selected_files.clear();
                    } else {
                        self.selected_files = self.files.iter().map(|f| f.path.clone()).collect();
                    }
                }
            });
        });
        ui.add_space(4.0);

        // 4. Material File List Card
        let list_h = (ui.available_height() * 0.44).max(130.0);
        Frame::new()
            .fill(BG_CARD)
            .stroke(Stroke::new(1.0, BORDER_SUBTLE))
            .corner_radius(CornerRadius::same(10))
            .inner_margin(Margin::same(6))
            .show(ui, |ui| {
                egui::ScrollArea::vertical()
                    .id_salt("file_list_scroll")
                    .max_height(list_h)
                    .min_scrolled_height(110.0)
                    .show(ui, |ui| {
                        ui.set_min_width(ui.available_width());
                        if self.files.is_empty() {
                            ui.add_space(28.0);
                            ui.vertical_centered(|ui| {
                                ui.label(
                                    RichText::new("No files added yet")
                                        .size(12.0)
                                        .color(TEXT_HINT),
                                );
                            });
                            ui.add_space(28.0);
                            return;
                        }

                        let mut override_update: Option<(String, Option<String>)> = None;
                        let mut open_custom_cs: Option<(String, String)> = None;
                        let mut inspect_exr: Option<PathBuf> = None;
                        let mut remove_path: Option<PathBuf> = None;
                        let mut clicked_row: Option<(usize, bool, bool)> = None;

                        let shift_down = ctx.input(|i| i.modifiers.shift);
                        let ctrl_down = ctx.input(|i| i.modifiers.command);

                        for (idx, entry) in self.files.iter().enumerate() {
                            let path_str = entry.path.to_string_lossy().to_string();
                            let name = entry
                                .path
                                .file_name()
                                .and_then(|s| s.to_str())
                                .unwrap_or("file");
                            let is_overridden = self.colorspace_overrides.contains_key(&path_str);
                            let effective_cs = self
                                .colorspace_overrides
                                .get(&path_str)
                                .cloned()
                                .unwrap_or_else(|| entry.detected_cs.clone());
                            let dot_col = if is_overridden {
                                Color32::from_rgb(0xEA, 0xB3, 0x08) // Python amber override dot
                            } else {
                                let [r, g, b] = colorspace_badge_rgb(&effective_cs);
                                Color32::from_rgb(r, g, b)
                            };
                            let selected = self.selected_files.contains(&entry.path);

                            let row_h = 30.0;
                            let (row_rect, row_resp) = ui.allocate_exact_size(
                                Vec2::new(ui.available_width(), row_h),
                                Sense::click(),
                            );
                            let row_bg = if selected {
                                ACCENT_BLUE_SOFT
                            } else if row_resp.hovered() {
                                BG_HOVER
                            } else {
                                Color32::TRANSPARENT
                            };
                            ui.painter()
                                .rect_filled(row_rect, CornerRadius::same(6), row_bg);

                            // Subtle row divider
                            if idx + 1 < self.files.len() && !selected {
                                ui.painter().line_segment(
                                    [
                                        egui::pos2(row_rect.min.x + 8.0, row_rect.max.y),
                                        egui::pos2(row_rect.max.x - 8.0, row_rect.max.y),
                                    ],
                                    Stroke::new(1.0, Color32::from_rgb(0x26, 0x28, 0x2E)),
                                );
                            }

                            let mut row_ui = ui.new_child(
                                egui::UiBuilder::new()
                                    .max_rect(row_rect.shrink2(Vec2::new(8.0, 2.0)))
                                    .layout(Layout::left_to_right(Align::Center)),
                            );
                            let short_name = truncate_middle(name, 26);
                            row_ui.label(
                                RichText::new(short_name)
                                    .size(12.0)
                                    .color(if selected { Color32::WHITE } else { TEXT_PRIMARY }),
                            );
                            row_ui.label(
                                RichText::new(format!("{} · {}", entry.ext_upper, entry.size_label))
                                    .size(10.5)
                                    .color(TEXT_HINT),
                            );
                            row_ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                                ui.label(
                                    RichText::new(&effective_cs)
                                        .size(10.5)
                                        .color(if is_overridden { ACCENT_AMBER } else { TEXT_MUTED }),
                                );
                                ui.label(RichText::new("●").size(9.5).color(dot_col));
                            });

                            let row_resp = row_resp.on_hover_text(format!(
                                "{}\nColorspace: {}{}",
                                entry.path.display(),
                                effective_cs,
                                if is_overridden { " (manual override)" } else { " (auto)" }
                            ));

                            if row_resp.clicked() {
                                clicked_row = Some((idx, shift_down, ctrl_down));
                            }

                            let is_exr = entry.ext_upper == ".EXR";
                            let apply_to_multi = selected && self.selected_files.len() > 1;
                            let menu_title = if apply_to_multi {
                                format!("Input Colorspace ({} selected)", self.selected_files.len())
                            } else {
                                "Input Colorspace Override".to_string()
                            };
                            row_resp.context_menu(|ui| {
                                ui.label(
                                    RichText::new(menu_title)
                                        .strong()
                                        .size(11.5)
                                        .color(TEXT_HEADING),
                                );
                                if ui.button("Auto-detect").clicked() {
                                    override_update = Some((path_str.clone(), None));
                                    ui.close_menu();
                                }
                                ui.separator();
                                for cs in [
                                    "ACEScg",
                                    "ACES2065-1",
                                    "ACEScct",
                                    "sRGB - Texture",
                                    "Linear Rec.709 (sRGB)",
                                    "sRGB - Display",
                                    "Raw",
                                ] {
                                    if ui.button(cs).clicked() {
                                        override_update = Some((path_str.clone(), Some(cs.into())));
                                        ui.close_menu();
                                    }
                                }
                                if ui.button("Custom…").clicked() {
                                    open_custom_cs = Some((path_str.clone(), effective_cs.clone()));
                                    ui.close_menu();
                                }
                                if is_exr {
                                    ui.separator();
                                    if ui.button("Inspect EXR Header…").clicked() {
                                        inspect_exr = Some(entry.path.clone());
                                        ui.close_menu();
                                    }
                                }
                                ui.separator();
                                if ui.button("Remove from list").clicked() {
                                    remove_path = Some(entry.path.clone());
                                    ui.close_menu();
                                }
                            });
                        }

                        if let Some((idx, shift, ctrl)) = clicked_row {
                            if shift {
                                let anchor = self.last_clicked_idx.unwrap_or(idx);
                                let (lo, hi) = if anchor <= idx { (anchor, idx) } else { (idx, anchor) };
                                if !ctrl {
                                    self.selected_files.clear();
                                }
                                for e in &self.files[lo..=hi] {
                                    self.selected_files.insert(e.path.clone());
                                }
                            } else if ctrl {
                                let p = self.files[idx].path.clone();
                                if !self.selected_files.remove(&p) {
                                    self.selected_files.insert(p);
                                }
                                self.last_clicked_idx = Some(idx);
                            } else {
                                let p = self.files[idx].path.clone();
                                let already_only = self.selected_files.len() == 1
                                    && self.selected_files.contains(&p);
                                self.selected_files.clear();
                                if !already_only {
                                    self.selected_files.insert(p);
                                }
                                self.last_clicked_idx = Some(idx);
                            }
                        }

                        if let Some((k, val)) = override_update {
                            let clicked_pb = PathBuf::from(&k);
                            let targets: Vec<String> = if self.selected_files.len() > 1
                                && self.selected_files.contains(&clicked_pb)
                            {
                                self.selected_files
                                    .iter()
                                    .map(|p| p.to_string_lossy().to_string())
                                    .collect()
                            } else {
                                vec![k]
                            };
                            for tk in targets {
                                match &val {
                                    Some(cs) => {
                                        self.colorspace_overrides.insert(tk, cs.clone());
                                    }
                                    None => {
                                        self.colorspace_overrides.remove(&tk);
                                    }
                                }
                            }
                        }
                        if let Some((path_k, cur_cs)) = open_custom_cs {
                            self.dialogs.custom_cs_target_path = Some(path_k);
                            self.dialogs.custom_cs_draft = cur_cs;
                            self.dialogs.custom_cs_filter.clear();
                            self.dialogs.custom_cs_open = true;
                        }
                        if let Some(exr_p) = inspect_exr {
                            self.dialogs.open_exr_inspector(exr_p);
                        }
                        if let Some(rp) = remove_path {
                            self.files.retain(|e| e.path != rp);
                            self.selected_files.remove(&rp);
                            let all: Vec<PathBuf> =
                                self.files.iter().map(|f| f.path.clone()).collect();
                            self.refresh_sequence_summary(&all);
                        }
                    });
            });

        ui.add_space(6.0);
        // Remove Selected button (matches Python drop_area.py)
        ui.horizontal(|ui| {
            let sel_n = self.selected_files.len();
            let lbl = if sel_n > 0 {
                format!("Remove Selected ({sel_n})")
            } else {
                "Remove".into()
            };
            ui.add_enabled_ui(sel_n > 0, |ui| {
                if outline_button(ui, &lbl, Vec2::new(112.0, 28.0)).clicked() {
                    self.remove_selected_files();
                }
            });
        });

        ui.add_space(10.0);

        // 5. Jobs Monitor Card (matching Python jobs_panel with summary counts & 3-column header)
        let snaps = self.job_queue.snapshots();
        let counts = self.job_queue.summary_counts();

        Frame::new()
            .fill(BG_CARD)
            .stroke(Stroke::new(1.0, BORDER_SUBTLE))
            .corner_radius(CornerRadius::same(12))
            .inner_margin(Margin::symmetric(12, 10))
            .show(ui, |ui| {
                ui.set_min_width(ui.available_width());
                ui.horizontal(|ui| {
                    ui.label(RichText::new("Jobs").strong().size(13.0).color(TEXT_HEADING));
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        ui.label(
                            RichText::new(format!(
                                "P:{} R:{} C:{} F:{} S:{} X:{}",
                                counts.pending,
                                counts.running,
                                counts.completed,
                                counts.failed,
                                counts.skipped,
                                counts.cancelled
                            ))
                            .monospace()
                            .size(10.5)
                            .color(TEXT_MUTED),
                        );
                    });
                });
                ui.add_space(6.0);

                // Inset 3-column table
                let table_h = (ui.available_height() - 36.0).max(90.0);
                Frame::new()
                    .fill(BG_SURFACE_LOW)
                    .stroke(Stroke::new(1.0, BORDER_SUBTLE))
                    .corner_radius(CornerRadius::same(8))
                    .inner_margin(Margin::same(6))
                    .show(ui, |ui| {
                        ui.set_min_width(ui.available_width());
                        // Header row
                        ui.horizontal(|ui| {
                            ui.label(RichText::new("File").strong().size(11.0).color(TEXT_MUTED));
                            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                                ui.add_sized(
                                    [44.0, 16.0],
                                    egui::Label::new(
                                        RichText::new("Prog").strong().size(11.0).color(TEXT_MUTED),
                                    ),
                                );
                                ui.add_sized(
                                    [62.0, 16.0],
                                    egui::Label::new(
                                        RichText::new("Status").strong().size(11.0).color(TEXT_MUTED),
                                    ),
                                );
                            });
                        });
                        ui.separator();

                        egui::ScrollArea::vertical()
                            .id_salt("jobs_scroll")
                            .max_height(table_h)
                            .show(ui, |ui| {
                                ui.set_min_width(ui.available_width());
                                if snaps.is_empty() {
                                    ui.add_space(16.0);
                                    ui.vertical_centered(|ui| {
                                        ui.label(
                                            RichText::new("Idle — no jobs queued")
                                                .size(11.5)
                                                .color(TEXT_HINT),
                                        );
                                    });
                                    ui.add_space(16.0);
                                }
                                for job in &snaps {
                                    let (status_txt, status_col) = match job.status {
                                        JobStatus::Pending => ("Pending", TEXT_MUTED),
                                        JobStatus::Running => ("Running", ACCENT_BLUE),
                                        JobStatus::Completed => ("Done", ACCENT_GREEN_BRIGHT),
                                        JobStatus::Skipped => ("Skipped", ACCENT_AMBER),
                                        JobStatus::Failed => ("Failed", ACCENT_RED),
                                        JobStatus::Cancelled => ("Cancelled", ACCENT_AMBER),
                                    };
                                    let resp = ui
                                        .horizontal(|ui| {
                                            ui.label(
                                                RichText::new(truncate_middle(&job.display_name, 22))
                                                    .size(11.5)
                                                    .color(TEXT_PRIMARY),
                                            );
                                            ui.with_layout(
                                                Layout::right_to_left(Align::Center),
                                                |ui| {
                                                    ui.add_sized(
                                                        [44.0, 18.0],
                                                        egui::Label::new(
                                                            RichText::new(format!(
                                                                "{:.0}%",
                                                                job.progress
                                                            ))
                                                            .monospace()
                                                            .size(10.5)
                                                            .color(TEXT_MUTED),
                                                        ),
                                                    );
                                                    ui.add_sized(
                                                        [62.0, 18.0],
                                                        egui::Label::new(
                                                            RichText::new(status_txt)
                                                                .size(11.0)
                                                                .strong()
                                                                .color(status_col),
                                                        ),
                                                    );
                                                },
                                            );
                                        })
                                        .response
                                        .on_hover_text(format!("{}\n{}", job.display_name, job.message));

                                    resp.context_menu(|ui| {
                                        if matches!(
                                            job.status,
                                            JobStatus::Failed
                                                | JobStatus::Cancelled
                                                | JobStatus::Completed
                                        ) && ui.button("Retry Job").clicked()
                                        {
                                            self.job_queue.retry_job(job.id);
                                            self.batch_start = Some(Instant::now());
                                            ui.close_menu();
                                        }
                                        if let Some(out) = &job.output_path {
                                            if ui.button("Open Output Folder").clicked() {
                                                let p = Path::new(out);
                                                let folder = p.parent().unwrap_or(p);
                                                let _ = open::that(folder);
                                                ui.close_menu();
                                            }
                                        }
                                        if let Some(err) = &job.error {
                                            if ui.button("Copy Error").clicked() {
                                                if let Ok(mut cb) = arboard::Clipboard::new() {
                                                    let _ = cb.set_text(err.clone());
                                                }
                                                ui.close_menu();
                                            }
                                        }
                                        if matches!(job.status, JobStatus::Pending | JobStatus::Running)
                                            && ui.button("Cancel Job").clicked()
                                        {
                                            self.job_queue.cancel_job(job.id);
                                            ui.close_menu();
                                        }
                                    });
                                }
                            });
                    });

                ui.add_space(6.0);
                // Jobs bottom action bar (matching Python: Retry Failed, Clear List, Export Report)
                ui.horizontal(|ui| {
                    if tonal_button(ui, "Retry Failed", Vec2::new(86.0, 26.0)).clicked() {
                        let n = self.job_queue.retry_failed();
                        if n > 0 {
                            self.batch_start = Some(Instant::now());
                            self.last_done_banner = None;
                            self.status_message = format!("Retried {n} failed job(s)");
                        }
                    }
                    if tonal_button(ui, "Clear List", Vec2::new(72.0, 26.0)).clicked() {
                        self.job_queue.clear_finished();
                        self.last_done_banner = None;
                    }
                    ui.menu_button(RichText::new("Export Report ▾").size(11.5), |ui| {
                        if ui.button("Export JSON…").clicked() {
                            ui.close_menu();
                            self.export_report_dialog(false);
                        }
                        if ui.button("Export CSV…").clicked() {
                            ui.close_menu();
                            self.export_report_dialog(true);
                        }
                    });
                });
            });
    }

    fn show_convert_footer(&mut self, ui: &mut Ui) {
        let busy = self.job_queue.is_busy();
        let w = ui.available_width();
        let stop_w = 104.0;
        let convert_w = (w - stop_w - 10.0).max(160.0);

        ui.horizontal(|ui| {
            ui.add_enabled_ui(!self.files.is_empty(), |ui| {
                let lbl = if busy { "Queue More" } else { "Convert" };
                if primary_button(ui, lbl, Vec2::new(convert_w, 42.0)).clicked() {
                    self.request_start_conversion();
                }
            });
            ui.add_enabled_ui(busy, |ui| {
                if danger_button(ui, "Stop", Vec2::new(stop_w, 42.0)).clicked() {
                    self.job_queue.cancel_all();
                    self.status_message = "Stopped active jobs".into();
                }
            });
        });

        if busy {
            ui.add_space(6.0);
            let pct = self.job_queue.overall_progress() / 100.0;
            gradient_progress_bar(ui, pct, 6.0);
        } else if let Some(banner) = self.last_done_banner.clone() {
            ui.add_space(4.0);
            ui.horizontal(|ui| {
                ui.label(
                    RichText::new(&banner)
                        .strong()
                        .size(12.5)
                        .color(ACCENT_GREEN_BRIGHT),
                );
                if let Some(dir) = self.last_output_dir.clone() {
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if tonal_button(ui, "Open Output Folder", Vec2::new(132.0, 24.0)).clicked()
                        {
                            let _ = open::that(&dir);
                        }
                    });
                }
            });
        }

        ui.add_space(6.0);
        if outline_button(ui, "Save as Preset", Vec2::new(w, 32.0)).clicked() {
            self.dialogs.save_preset_open = true;
        }
    }
}

impl eframe::App for MultiConverterApp {
    fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        // Track batch completion transition for green Done banner & error summary modal
        let busy = self.job_queue.is_busy();
        if busy {
            ctx.request_repaint_after(std::time::Duration::from_millis(80));
        } else if self.was_busy {
            let counts = self.job_queue.summary_counts();
            let elapsed_str = self
                .batch_start
                .take()
                .map(|s| format_elapsed(s.elapsed().as_secs_f64()))
                .unwrap_or_else(|| "0.0s".into());
            self.status_message = format!(
                "Done! {} completed, {} skipped, {} failed, {} cancelled ({elapsed_str})",
                counts.completed, counts.skipped, counts.failed, counts.cancelled
            );
            if counts.failed == 0 && counts.completed > 0 {
                self.last_done_banner = Some(format!("✓ Done: {elapsed_str}"));
                self.last_output_dir = self
                    .job_queue
                    .snapshots()
                    .into_iter()
                    .rev()
                    .find(|j| j.status == JobStatus::Completed)
                    .and_then(|j| j.output_path)
                    .map(|p| {
                        let pb = PathBuf::from(p);
                        if pb.is_dir() {
                            pb
                        } else {
                            pb.parent().map(PathBuf::from).unwrap_or(pb)
                        }
                    });
            } else if counts.failed > 0 {
                let errs: Vec<(String, String)> = self
                    .job_queue
                    .snapshots()
                    .into_iter()
                    .filter(|j| j.status == JobStatus::Failed)
                    .map(|j| {
                        (
                            j.display_name,
                            j.error.unwrap_or(j.message),
                        )
                    })
                    .collect();
                if !errs.is_empty() {
                    self.dialogs.batch_errors = errs;
                    self.dialogs.errors_open = true;
                }
            }
        }
        self.was_busy = busy;

        // Global keyboard shortcuts (Ctrl+O, Ctrl+Shift+O, Ctrl+Q, Delete files)
        if !ctx.wants_keyboard_input() {
            let open_files = ctx.input(|i| i.modifiers.command && !i.modifiers.shift && i.key_pressed(Key::O));
            let open_folder = ctx.input(|i| i.modifiers.command && i.modifiers.shift && i.key_pressed(Key::O));
            let quit = ctx.input(|i| i.modifiers.command && i.key_pressed(Key::Q));
            let del_files = self.active_tab != ActiveTab::Edit
                && ctx.input(|i| i.key_pressed(Key::Delete) || i.key_pressed(Key::Backspace));

            if open_files {
                self.pick_media_files();
            }
            if open_folder {
                self.pick_media_folder();
            }
            if quit {
                ctx.send_viewport_cmd(egui::ViewportCommand::Close);
            }
            if del_files && !self.selected_files.is_empty() {
                self.remove_selected_files();
            }
        }

        // Handle OS drag-and-drop
        let dropped: Vec<PathBuf> = ctx.input(|i| {
            i.raw
                .dropped_files
                .iter()
                .filter_map(|f| f.path.clone())
                .collect()
        });
        if !dropped.is_empty() {
            self.add_paths(dropped);
        }

        self.show_menu_bar(ctx);

        // Status bar
        egui::TopBottomPanel::bottom("status_bar")
            .frame(
                Frame::new()
                    .fill(BG_SURFACE_LOW)
                    .stroke(Stroke::new(1.0, BORDER_SUBTLE))
                    .inner_margin(Margin::symmetric(14, 6)),
            )
            .show(ctx, |ui| {
                ui.horizontal(|ui| {
                    let active_msg = if busy {
                        self.job_queue
                            .snapshots()
                            .into_iter()
                            .find(|j| j.status == JobStatus::Running)
                            .map(|j| format!("{} — {}", j.display_name, j.message))
                            .unwrap_or_else(|| self.status_message.clone())
                    } else {
                        self.status_message.clone()
                    };
                    ui.label(RichText::new(active_msg).size(11.5).color(TEXT_MUTED));
                    if busy {
                        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                            ui.label(
                                RichText::new(format!("{:.0}%", self.job_queue.overall_progress()))
                                    .monospace()
                                    .size(11.5)
                                    .color(ACCENT_BLUE),
                            );
                        });
                    }
                });
            });

        // Left panel (Drop zone + File list + Jobs monitor)
        egui::SidePanel::left("left_panel")
            .resizable(true)
            .default_width(395.0)
            .min_width(310.0)
            .max_width(540.0)
            .frame(Frame::new().fill(BG_CANVAS).inner_margin(Margin::same(12)))
            .show(ctx, |ui| {
                self.show_left_panel(ctx, ui);
            });

        // Main right workspace: Material Segmented Tabs (Video | Image | Quick Edit) + Content + Footer
        egui::CentralPanel::default()
            .frame(Frame::new().fill(BG_CANVAS).inner_margin(Margin::same(12)))
            .show(ctx, |ui| {
                ui.horizontal(|ui| {
                    for (tab, label) in [
                        (ActiveTab::Video, "Video"),
                        (ActiveTab::Image, "Image"),
                        (ActiveTab::Edit, "Quick Edit"),
                    ] {
                        let active = self.active_tab == tab;
                        if tab_button(ui, label, active, 114.0).clicked() {
                            if tab != ActiveTab::Edit {
                                self.quick_edit.playback.pause();
                            }
                            self.active_tab = tab;
                            if tab == ActiveTab::Edit
                                && self.quick_edit.state.clips.is_empty()
                                && !self.files.is_empty()
                            {
                                let all: Vec<PathBuf> =
                                    self.files.iter().map(|f| f.path.clone()).collect();
                                let ff = self.app_settings.effective_ffmpeg();
                                let fp = self.app_settings.effective_ffprobe();
                                self.quick_edit.sync_from_files(&all, &ff, &fp);
                            }
                        }
                    }
                });
                ui.add_space(10.0);

                match self.active_tab {
                    ActiveTab::Video => {
                        let first_video = self
                            .files
                            .iter()
                            .find(|f| is_video_path(&f.path))
                            .map(|f| f.path.clone());
                        let example_stem = first_video
                            .as_deref()
                            .and_then(|p| p.file_stem())
                            .and_then(|s| s.to_str())
                            .unwrap_or("shot_v001")
                            .to_string();

                        egui::TopBottomPanel::bottom("video_convert_footer")
                            .frame(Frame::new().fill(BG_CANVAS).inner_margin(Margin {
                                left: 0,
                                right: 0,
                                top: 8,
                                bottom: 0,
                            }))
                            .show_inside(ui, |ui| {
                                self.show_convert_footer(ui);
                            });

                        egui::CentralPanel::default()
                            .frame(Frame::new().fill(BG_CANVAS).inner_margin(Margin::ZERO))
                            .show_inside(ui, |ui| {
                                egui::ScrollArea::vertical()
                                    .id_salt("video_panel_scroll")
                                    .auto_shrink([false, false])
                                    .show(ui, |ui| {
                                        show_video_panel(
                                            ui,
                                            ctx,
                                            &mut self.video_settings,
                                            &self.hw_encoders,
                                            &example_stem,
                                            first_video.as_deref(),
                                            &mut self.video_preview,
                                            self.ocio_config.as_ref(),
                                        );
                                    });
                            });
                    }
                    ActiveTab::Image => {
                        egui::TopBottomPanel::bottom("image_convert_footer")
                            .frame(Frame::new().fill(BG_CANVAS).inner_margin(Margin {
                                left: 0,
                                right: 0,
                                top: 8,
                                bottom: 0,
                            }))
                            .show_inside(ui, |ui| {
                                self.show_convert_footer(ui);
                            });

                        egui::CentralPanel::default()
                            .frame(Frame::new().fill(BG_CANVAS).inner_margin(Margin::ZERO))
                            .show_inside(ui, |ui| {
                                egui::ScrollArea::vertical()
                                    .id_salt("image_panel_scroll")
                                    .auto_shrink([false, false])
                                    .show(ui, |ui| {
                                        if show_image_panel(
                                            ui,
                                            &mut self.image_settings,
                                            self.ocio_config.as_ref(),
                                        ) {
                                            self.app_settings.tool_paths.ocio_profile =
                                                self.image_settings.ocio_profile;
                                            self.app_settings.tool_paths.use_custom_ocio =
                                                self.image_settings.ocio_profile
                                                    == OcioProfile::Custom;
                                            self.app_settings.tool_paths.ocio_config_path =
                                                self.image_settings.ocio_config_path.clone();
                                            self.video_settings.ocio_profile =
                                                self.image_settings.ocio_profile;
                                            self.video_settings.ocio_config_path =
                                                self.image_settings.ocio_config_path.clone();
                                            let _ = self.app_settings.save();
                                            self.reload_ocio();
                                            self.dialogs.refresh_tool_statuses(&self.app_settings);
                                            self.status_message = format!(
                                                "Switched OCIO config to {}",
                                                self.image_settings.ocio_profile.label()
                                            );
                                        }
                                    });
                            });
                    }
                    ActiveTab::Edit => {
                        let all_paths: Vec<PathBuf> =
                            self.files.iter().map(|f| f.path.clone()).collect();
                        let ff = self.app_settings.effective_ffmpeg();
                        let fp = self.app_settings.effective_ffprobe();
                        if let Some(msg) = self.quick_edit.show(
                            ctx,
                            ui,
                            &all_paths,
                            &ff,
                            &fp,
                            self.ocio_config.as_ref(),
                            &self.job_queue,
                        ) {
                            self.status_message = msg;
                        }
                    }
                }
            });

        // Modals
        if show_settings_dialog(ctx, &mut self.dialogs, &mut self.app_settings) {
            self.sync_tool_paths();
            self.status_message = "Settings saved".into();
        }
        show_diagnostics_dialog(ctx, &mut self.dialogs, &self.app_settings, &self.hw_encoders);
        show_about_dialog(ctx, &mut self.dialogs);
        show_batch_errors_dialog(ctx, &mut self.dialogs);
        show_exr_inspector_dialog(ctx, &mut self.dialogs);

        if let Some(proceed) = show_preflight_dialog(ctx, &mut self.dialogs) {
            if proceed && self.dialogs.preflight_pending_action {
                self.enqueue_current_conversion();
            }
            self.dialogs.preflight_pending_action = false;
        }

        if let Some((path_k, cs)) =
            show_custom_colorspace_dialog(ctx, &mut self.dialogs, self.ocio_config.as_ref())
        {
            let target_pb = PathBuf::from(&path_k);
            let targets: Vec<String> = if self.selected_files.len() > 1
                && self.selected_files.contains(&target_pb)
            {
                self.selected_files
                    .iter()
                    .map(|p| p.to_string_lossy().to_string())
                    .collect()
            } else {
                vec![path_k]
            };
            let n = targets.len();
            for tk in targets {
                self.colorspace_overrides.insert(tk, cs.clone());
            }
            self.status_message = if n > 1 {
                format!("Set custom colorspace override ({n} files): {cs}")
            } else {
                format!("Set custom colorspace override: {cs}")
            };
        }

        if self.dialogs.save_preset_open {
            let mut open = self.dialogs.save_preset_open;
            egui::Window::new("Save Preset")
                .open(&mut open)
                .collapsible(false)
                .resizable(false)
                .default_width(360.0)
                .show(ctx, |ui| {
                    ui.label(
                        RichText::new("Output folder is omitted so presets stay portable.")
                            .size(11.0)
                            .color(TEXT_MUTED),
                    );
                    ui.add_space(6.0);
                    ui.horizontal(|ui| {
                        ui.label("Name:");
                        ui.add(
                            egui::TextEdit::singleline(&mut self.dialogs.preset_name_draft)
                                .desired_width(250.0),
                        );
                    });
                    ui.add_space(8.0);
                    ui.horizontal(|ui| {
                        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                            if primary_button(ui, "Save Preset", Vec2::new(108.0, 28.0)).clicked()
                                && !self.dialogs.preset_name_draft.trim().is_empty()
                            {
                                let (kind, mut val) = if self.active_tab == ActiveTab::Video {
                                    (
                                        "video",
                                        serde_json::to_value(&self.video_settings)
                                            .unwrap_or_default(),
                                    )
                                } else {
                                    (
                                        "image",
                                        serde_json::to_value(&self.image_settings)
                                            .unwrap_or_default(),
                                    )
                                };
                                if let Some(obj) = val.as_object_mut() {
                                    obj.remove("output_dir");
                                }
                                let preset = UserPreset {
                                    name: self.dialogs.preset_name_draft.trim().to_string(),
                                    kind: kind.into(),
                                    settings: val,
                                };
                                if save_user_preset(&preset).is_ok() {
                                    self.user_presets = load_user_presets();
                                    self.status_message =
                                        format!("Saved preset '{}'", preset.name);
                                }
                                self.dialogs.preset_name_draft.clear();
                                self.dialogs.save_preset_open = false;
                            }
                            if outline_button(ui, "Cancel", Vec2::new(76.0, 28.0)).clicked() {
                                self.dialogs.save_preset_open = false;
                            }
                        });
                    });
                });
            if !open {
                self.dialogs.save_preset_open = false;
            }
        }
    }
}

fn format_size(bytes: u64) -> String {
    let mut v = bytes as f64;
    for unit in ["B", "KB", "MB", "GB", "TB"] {
        if v < 1024.0 {
            return format!("{v:.1} {unit}");
        }
        v /= 1024.0;
    }
    format!("{v:.1} PB")
}

fn truncate_middle(s: &str, max_chars: usize) -> String {
    let chars: Vec<char> = s.chars().collect();
    if chars.len() <= max_chars {
        return s.to_string();
    }
    let head = max_chars.saturating_sub(8).max(6);
    let tail = max_chars.saturating_sub(head + 1);
    let mut out: String = chars[..head].iter().collect();
    out.push('…');
    out.extend(chars[chars.len() - tail..].iter());
    out
}
