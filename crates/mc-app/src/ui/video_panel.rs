use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use std::thread;
use std::time::{Duration, Instant};

use egui::{
    Color32, ColorImage, ComboBox, CornerRadius, DragValue, FontId, Pos2, Rect,
    RichText, Sense, Stroke, TextureHandle, TextureOptions, Ui, Vec2,
};
use mc_core::sequence::preview_sequence_filename;
use mc_core::settings::{
    ImageFormat, ScalingMode, SequenceRangeMode, VideoConversionSettings, VideoOutputMode,
};
use mc_core::video_converter::{
    extract_video_filmstrip_and_waveform, grab_video_frame_rgba, probe_media, MediaInfo,
};
use mc_native::{ExrCompression, OcioConfig};
use parking_lot::Mutex;

use crate::theme::{
    form_row, section_card, section_card_header, tonal_button, ACCENT_AMBER, ACCENT_BLUE,
    ACCENT_CYAN, ACCENT_GREEN, ACCENT_PINK, ACCENT_PLAYHEAD, ACCENT_PURPLE, ACCENT_TEAL,
    BG_SURFACE_LOW, BORDER_SUBTLE, TEXT_HINT, TEXT_MUTED, TEXT_PRIMARY,
};

const CONTAINERS: &[&str] = &["MP4", "WebM", "MKV", "MOV", "AVI"];
const PRESETS: &[&str] = &[
    "ultrafast",
    "superfast",
    "veryfast",
    "faster",
    "fast",
    "medium",
    "slow",
    "slower",
    "veryslow",
];
const RESOLUTIONS: &[&str] = &[
    "Original",
    "4K (3840x2160)",
    "1440p (2560x1440)",
    "1080p (1920x1080)",
    "720p (1280x720)",
    "480p (854x480)",
    "Custom",
];
const FPS_OPTIONS: &[&str] = &["Original", "60", "30", "24", "25", "29.97", "23.976"];
const AUDIO_BITRATES: &[u32] = &[64, 96, 128, 160, 192, 256, 320];
const AUDIO_RATES: &[&str] = &["Original", "48000", "44100", "96000"];
const AUDIO_CHANNELS: &[&str] = &["Original", "2 (Stereo)", "1 (Mono)", "6 (5.1)"];
const SEQ_COLORSPACES: &[&str] = &[
    "ACEScg",
    "ACES2065-1",
    "ACEScct",
    "Linear Rec.709 (sRGB)",
    "sRGB - Display",
    "Raw (No Conversion)",
];
const FALLBACK_PREVIEW_DISPLAYS: &[&str] = &[
    "Raw (No Conversion)",
    "sRGB - Display",
    "Rec.1886 Rec.709 - Display",
    "Display P3 - Display",
    "Rec.2100-PQ - Display",
];

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum RangeDrag {
    None,
    InHandle,
    OutHandle,
    Span,
    Playhead,
}

struct AsyncClipData {
    info: Option<MediaInfo>,
    thumbs: Vec<(u32, u32, Vec<u8>)>,
    thumbs_done: bool,
    waveform: Vec<f32>,
    latest_frame: Option<(u64, u32, u32, Vec<u8>)>,
}

pub struct VideoClipPreviewState {
    loaded_path: Option<PathBuf>,
    info: Option<MediaInfo>,
    playhead_secs: f64,
    preview_display: String,
    frame_tex: Option<TextureHandle>,
    frame_gen_loaded: u64,
    thumb_textures: Vec<TextureHandle>,
    thumbs_done: bool,
    waveform: Vec<f32>,
    shared: Arc<Mutex<AsyncClipData>>,
    frame_req_gen: Arc<AtomicU64>,
    last_frame_req: Option<Instant>,
    drag: RangeDrag,
    drag_anchor_t: f64,
    drag_orig_in: f64,
    drag_orig_out: f64,
    applied_initial_bounds: bool,
}

impl Default for VideoClipPreviewState {
    fn default() -> Self {
        Self {
            loaded_path: None,
            info: None,
            playhead_secs: 0.0,
            preview_display: "Raw (No Conversion)".into(),
            frame_tex: None,
            frame_gen_loaded: 0,
            thumb_textures: Vec::new(),
            thumbs_done: false,
            waveform: Vec::new(),
            shared: Arc::new(Mutex::new(AsyncClipData {
                info: None,
                thumbs: Vec::new(),
                thumbs_done: false,
                waveform: Vec::new(),
                latest_frame: None,
            })),
            frame_req_gen: Arc::new(AtomicU64::new(0)),
            last_frame_req: None,
            drag: RangeDrag::None,
            drag_anchor_t: 0.0,
            drag_orig_in: 0.0,
            drag_orig_out: 0.0,
            applied_initial_bounds: false,
        }
    }
}

impl VideoClipPreviewState {
    fn ensure_loaded(&mut self, video_path: Option<&Path>, ffmpeg: &str, ffprobe: &str) {
        if self.loaded_path.as_deref() == video_path {
            return;
        }
        self.loaded_path = video_path.map(PathBuf::from);
        self.info = None;
        self.playhead_secs = 0.0;
        self.frame_tex = None;
        self.frame_gen_loaded = 0;
        self.thumb_textures.clear();
        self.thumbs_done = false;
        self.waveform.clear();
        self.last_frame_req = None;
        self.applied_initial_bounds = false;
        {
            let mut guard = self.shared.lock();
            guard.info = None;
            guard.thumbs.clear();
            guard.thumbs_done = false;
            guard.waveform.clear();
            guard.latest_frame = None;
        }

        let Some(path) = self.loaded_path.clone() else {
            return;
        };
        let ff = ffmpeg.to_string();
        let fp = ffprobe.to_string();
        let shared = self.shared.clone();
        let gen_ctr = self.frame_req_gen.clone();
        let req_gen = gen_ctr.fetch_add(1, Ordering::Relaxed) + 1;

        thread::spawn(move || {
            let info = probe_media(&ff, &fp, &path).unwrap_or_default();
            let dur = info.duration.max(0.1);
            {
                let mut g = shared.lock();
                g.info = Some(info.clone());
            }
            if let Ok((w, h, rgba)) = grab_video_frame_rgba(&ff, &path, 0.0, 320, 180) {
                if gen_ctr.load(Ordering::Relaxed) == req_gen {
                    shared.lock().latest_frame = Some((req_gen, w, h, rgba));
                }
            }
            let (raw_thumbs, wave) =
                extract_video_filmstrip_and_waveform(&ff, &path, dur, 14, 96, 54, 240);
            let mut g = shared.lock();
            g.thumbs = raw_thumbs.into_iter().map(|b| (96, 54, b)).collect();
            g.waveform = wave;
            g.thumbs_done = true;
        });
    }

    fn request_frame(&mut self, ffmpeg: &str, time_secs: f64, force: bool) {
        if !force {
            if let Some(last) = self.last_frame_req {
                if last.elapsed() < Duration::from_millis(75) {
                    return;
                }
            }
        }
        let Some(path) = self.loaded_path.clone() else {
            return;
        };
        self.last_frame_req = Some(Instant::now());
        let ff = ffmpeg.to_string();
        let shared = self.shared.clone();
        let gen_ctr = self.frame_req_gen.clone();
        let my_gen = gen_ctr.fetch_add(1, Ordering::Relaxed) + 1;
        thread::spawn(move || {
            if let Ok((w, h, rgba)) = grab_video_frame_rgba(&ff, &path, time_secs, 320, 180) {
                if gen_ctr.load(Ordering::Relaxed) == my_gen {
                    shared.lock().latest_frame = Some((my_gen, w, h, rgba));
                }
            }
        });
    }

    fn poll_async(
        &mut self,
        ctx: &egui::Context,
        settings: &mut VideoConversionSettings,
        ocio: Option<&OcioConfig>,
    ) {
        let mut g = self.shared.lock();
        if self.info.is_none() {
            if let Some(info) = g.info.clone() {
                self.info = Some(info.clone());
                if !self.applied_initial_bounds && info.duration > 0.0 {
                    self.applied_initial_bounds = true;
                    settings.sequence_start_time = 0.0;
                    settings.sequence_end_time = info.duration;
                    let fps = if info.fps > 0.0 { info.fps } else { 24.0 };
                    let total_frames = (info.duration * fps).round().max(1.0) as u32;
                    settings.range_start_frame = 1;
                    settings.range_end_frame = total_frames;
                    settings.sequence_end_frame =
                        settings.sequence_start_frame.saturating_add(total_frames - 1);
                }
            }
        }
        if self.thumb_textures.is_empty() && !g.thumbs.is_empty() {
            let taken = std::mem::take(&mut g.thumbs);
            for (idx, (w, h, rgba)) in taken.into_iter().enumerate() {
                let img = ColorImage::from_rgba_unmultiplied([w as usize, h as usize], &rgba);
                let tex = ctx.load_texture(
                    format!("vid_clip_thumb_{idx}"),
                    img,
                    TextureOptions::LINEAR,
                );
                self.thumb_textures.push(tex);
            }
        }
        if g.thumbs_done {
            self.thumbs_done = true;
        }
        if self.waveform.is_empty() && !g.waveform.is_empty() {
            self.waveform = std::mem::take(&mut g.waveform);
        }
        if let Some((gen_id, w, h, mut rgba)) = g.latest_frame.take() {
            if gen_id >= self.frame_gen_loaded {
                self.frame_gen_loaded = gen_id;
                if self.preview_display != "Raw (No Conversion)" {
                    if let Some(cfg) = ocio {
                        if let Ok(proc) = cfg.processor("sRGB - Display", &self.preview_display) {
                            let mut fbuf: Vec<f32> =
                                rgba.iter().map(|&b| b as f32 / 255.0).collect();
                            if proc.apply_interleaved(&mut fbuf, 4).is_ok() {
                                for (dst, &src) in rgba.iter_mut().zip(fbuf.iter()) {
                                    *dst = (src.clamp(0.0, 1.0) * 255.0 + 0.5) as u8;
                                }
                            }
                        }
                    }
                }
                let img = ColorImage::from_rgba_unmultiplied([w as usize, h as usize], &rgba);
                self.frame_tex = Some(ctx.load_texture(
                    "vid_clip_preview_frame",
                    img,
                    TextureOptions::LINEAR,
                ));
            }
        }
    }
}

fn compatible_video_codecs(container: &str) -> &'static [&'static str] {
    match container {
        "WebM" => &["VP9", "AV1 (libaom)", "AV1 (SVT-AV1)"],
        "MOV" => &["H.264 (libx264)", "H.265 (libx265)"],
        "AVI" => &["H.264 (libx264)"],
        "MKV" => &[
            "H.264 (libx264)",
            "H.265 (libx265)",
            "VP9",
            "AV1 (libaom)",
            "AV1 (SVT-AV1)",
        ],
        _ => &[
            "H.264 (libx264)",
            "H.265 (libx265)",
            "AV1 (libaom)",
            "AV1 (SVT-AV1)",
        ],
    }
}

fn compatible_audio_codecs(container: &str) -> &'static [&'static str] {
    match container {
        "WebM" => &["Opus", "Copy", "No Audio"],
        "AVI" => &["MP3", "Copy", "No Audio"],
        "MKV" => &["AAC", "Opus", "MP3", "Copy", "No Audio"],
        _ => &["AAC", "MP3", "Copy", "No Audio"],
    }
}

#[allow(clippy::too_many_arguments)]
pub fn show_video_panel(
    ui: &mut Ui,
    ctx: &egui::Context,
    s: &mut VideoConversionSettings,
    hw_encoders: &[String],
    example_basename: &str,
    first_video_path: Option<&Path>,
    preview: &mut VideoClipPreviewState,
    ocio: Option<&OcioConfig>,
) {
    let is_seq = s.output_mode == VideoOutputMode::ImageSequence;
    let is_audio = s.output_mode == VideoOutputMode::AudioOnlyMp3;
    let is_video = s.output_mode == VideoOutputMode::VideoFile;

    preview.ensure_loaded(first_video_path, &s.ffmpeg_path, &s.ffprobe_path);
    preview.poll_async(ctx, s, ocio);
    if first_video_path.is_some() && (preview.info.is_none() || !preview.thumbs_done) {
        ctx.request_repaint_after(Duration::from_millis(120));
    }

    // 1. Output Format Card
    section_card(ui, "Output Format", ACCENT_BLUE, |ui| {
        form_row(ui, "Mode", |ui, w| {
            ComboBox::from_id_salt("vid_mode")
                .selected_text(s.output_mode.label())
                .width(w)
                .show_ui(ui, |ui| {
                    for &m in VideoOutputMode::ALL {
                        if ui.selectable_value(&mut s.output_mode, m, m.label()).changed() {
                            match m {
                                VideoOutputMode::AudioOnlyMp3 => s.suffix = "_audio".into(),
                                VideoOutputMode::ImageSequence => {
                                    s.suffix = if s.sequence_format == ImageFormat::Exr {
                                        "_acescg".into()
                                    } else {
                                        "_frames".into()
                                    };
                                }
                                VideoOutputMode::VideoFile => s.suffix = "_converted".into(),
                            }
                        }
                    }
                });
        });

        if is_video {
            form_row(ui, "Container", |ui, w| {
                ComboBox::from_id_salt("vid_container")
                    .selected_text(&s.container)
                    .width(w)
                    .show_ui(ui, |ui| {
                        for &c in CONTAINERS {
                            if ui.selectable_value(&mut s.container, c.into(), c).changed() {
                                let vc = compatible_video_codecs(c);
                                if !vc.contains(&s.codec.as_str()) {
                                    s.codec = vc[0].into();
                                }
                                let ac = compatible_audio_codecs(c);
                                if !ac.contains(&s.audio_codec.as_str()) {
                                    s.audio_codec = ac[0].into();
                                }
                            }
                        }
                    });
            });

            form_row(ui, "Video Codec", |ui, w| {
                let vcodecs = compatible_video_codecs(&s.container);
                ComboBox::from_id_salt("vid_codec")
                    .selected_text(&s.codec)
                    .width(w)
                    .show_ui(ui, |ui| {
                        for &vc in vcodecs {
                            ui.selectable_value(&mut s.codec, vc.into(), vc);
                        }
                    });
            });

            form_row(ui, "Audio Codec", |ui, w| {
                let acodecs = compatible_audio_codecs(&s.container);
                ComboBox::from_id_salt("vid_acodec")
                    .selected_text(&s.audio_codec)
                    .width(w)
                    .show_ui(ui, |ui| {
                        for &ac in acodecs {
                            ui.selectable_value(&mut s.audio_codec, ac.into(), ac);
                        }
                    });
            });
        }
    });

    // 2. Interactive Clip Preview & Timeline Range Card (matching Python's SequenceClipPreview + TimelineRangePanel)
    let badge_text = preview.info.as_ref().map(|i| {
        format!(
            "{}×{} · {:.2}fps · {:.1}s",
            i.width,
            i.height,
            if i.fps > 0.0 { i.fps } else { 24.0 },
            i.duration
        )
    });
    section_card_header(
        ui,
        "Clip Range & Preview",
        ACCENT_AMBER,
        badge_text.as_deref().map(|b| (b, ACCENT_AMBER)),
        |ui| {
            // Live video frame preview + OCIO Preview Display selector
            if first_video_path.is_some() {
                let preview_displays: Vec<String> = {
                    let mut list = vec!["Raw (No Conversion)".to_string()];
                    if let Some(cfg) = ocio {
                        let ds = cfg.displays();
                        if !ds.is_empty() {
                            list.extend(ds);
                        } else {
                            list.extend(
                                FALLBACK_PREVIEW_DISPLAYS
                                    .iter()
                                    .skip(1)
                                    .map(|d| (*d).to_string()),
                            );
                        }
                    } else {
                        list.extend(
                            FALLBACK_PREVIEW_DISPLAYS
                                .iter()
                                .skip(1)
                                .map(|d| (*d).to_string()),
                        );
                    }
                    list
                };
                if !preview_displays.iter().any(|d| d == &preview.preview_display) {
                    preview.preview_display = "Raw (No Conversion)".into();
                }

                ui.horizontal(|ui| {
                    let preview_w = 248.0_f32.min(ui.available_width() * 0.52).max(120.0);
                    let preview_h = (preview_w * 9.0 / 16.0).round().clamp(84.0, 140.0);
                    let (prect, _) =
                        ui.allocate_exact_size(Vec2::new(preview_w, preview_h), Sense::hover());
                    ui.painter().rect_filled(
                        prect,
                        CornerRadius::same(8),
                        Color32::from_rgb(10, 10, 12),
                    );
                    ui.painter().rect_stroke(
                        prect,
                        CornerRadius::same(8),
                        Stroke::new(1.0, BORDER_SUBTLE),
                        egui::StrokeKind::Inside,
                    );
                    if let Some(tex) = &preview.frame_tex {
                        ui.painter().image(
                            tex.id(),
                            prect.shrink(2.0),
                            Rect::from_min_max(Pos2::ZERO, Pos2::new(1.0, 1.0)),
                            Color32::WHITE,
                        );
                    } else {
                        ui.painter().text(
                            prect.center(),
                            egui::Align2::CENTER_CENTER,
                            "Loading preview…",
                            FontId::proportional(11.5),
                            TEXT_HINT,
                        );
                    }

                    ui.add_space(10.0);
                    ui.vertical(|ui| {
                        ui.label(RichText::new("Preview Display (OCIO)").size(11.0).color(TEXT_MUTED));
                        let prev_disp = preview.preview_display.clone();
                        ComboBox::from_id_salt("vid_preview_disp")
                            .selected_text(&preview.preview_display)
                            .width(ui.available_width().min(220.0))
                            .show_ui(ui, |ui| {
                                for d in &preview_displays {
                                    ui.selectable_value(&mut preview.preview_display, d.clone(), d);
                                }
                            });
                        if preview.preview_display != prev_disp {
                            preview.request_frame(&s.ffmpeg_path, preview.playhead_secs, true);
                        }

                        ui.add_space(6.0);
                        let fps = preview
                            .info
                            .as_ref()
                            .map(|i| if i.fps > 0.0 { i.fps } else { 24.0 })
                            .unwrap_or(24.0);
                        let dur = preview.info.as_ref().map(|i| i.duration).unwrap_or(10.0);
                        let (in_t, out_t) = match s.sequence_range_mode {
                            SequenceRangeMode::FullClip => (0.0, dur),
                            SequenceRangeMode::TimeRange => (
                                s.sequence_start_time.clamp(0.0, dur),
                                s.sequence_end_time.clamp(0.0, dur),
                            ),
                            SequenceRangeMode::FrameRange => {
                                let start_f = s.range_start_frame.max(1);
                                let end_f = s.range_end_frame.max(start_f);
                                let start_t = ((start_f - 1) as f64 / fps).min(dur);
                                let end_t = (end_f as f64 / fps).min(dur);
                                (start_t, end_t)
                            }
                        };
                        let ph_frame = 1u64 + (preview.playhead_secs.max(0.0) * fps).round() as u64;
                        ui.label(
                            RichText::new(format!(
                                "In: {:.2}s   Out: {:.2}s\nSpan: {:.2}s   Playhead: {:.2}s (f{})",
                                in_t,
                                out_t,
                                (out_t - in_t).max(0.0),
                                preview.playhead_secs,
                                ph_frame
                            ))
                            .monospace()
                            .size(11.0)
                            .color(TEXT_PRIMARY),
                        );
                    });
                });

                ui.add_space(8.0);
                // Interactive Filmstrip + Waveform Range Scrubber
                draw_clip_range_scrubber(ui, s, preview);
                ui.add_space(6.0);
            }

            form_row(ui, "Range Mode", |ui, w| {
                ComboBox::from_id_salt("vid_range")
                    .selected_text(s.sequence_range_mode.label())
                    .width(w)
                    .show_ui(ui, |ui| {
                        for &rm in SequenceRangeMode::ALL {
                            ui.selectable_value(&mut s.sequence_range_mode, rm, rm.label());
                        }
                    });
            });

            match s.sequence_range_mode {
                SequenceRangeMode::TimeRange => {
                    let max_dur = preview
                        .info
                        .as_ref()
                        .map(|i| i.duration.max(0.5))
                        .unwrap_or(86400.0);
                    form_row(ui, "Start / End (s)", |ui, _w| {
                        if ui
                            .add(
                                DragValue::new(&mut s.sequence_start_time)
                                    .speed(0.05)
                                    .range(0.0..=max_dur)
                                    .suffix(" s"),
                            )
                            .changed()
                        {
                            if s.sequence_end_time <= s.sequence_start_time + 0.05 {
                                s.sequence_end_time = (s.sequence_start_time + 0.1).min(max_dur);
                            }
                            preview.playhead_secs = s.sequence_start_time;
                            preview.request_frame(&s.ffmpeg_path, preview.playhead_secs, false);
                        }
                        ui.label(RichText::new("→").color(TEXT_MUTED));
                        if ui
                            .add(
                                DragValue::new(&mut s.sequence_end_time)
                                    .speed(0.05)
                                    .range(0.0..=max_dur)
                                    .suffix(" s"),
                            )
                            .changed()
                        {
                            preview.playhead_secs = s.sequence_end_time;
                            preview.request_frame(&s.ffmpeg_path, preview.playhead_secs, false);
                        }
                    });
                }
                SequenceRangeMode::FrameRange => {
                    let fps = preview
                        .info
                        .as_ref()
                        .map(|i| if i.fps > 0.0 { i.fps } else { 24.0 })
                        .unwrap_or(24.0);
                    let max_f = preview
                        .info
                        .as_ref()
                        .map(|i| (i.duration * fps).round().max(1.0) as u32)
                        .unwrap_or(1_000_000);
                    form_row(ui, "Clip Frames", |ui, _w| {
                        if ui
                            .add(DragValue::new(&mut s.range_start_frame).range(1..=max_f))
                            .changed()
                        {
                            if s.range_end_frame < s.range_start_frame {
                                s.range_end_frame = s.range_start_frame;
                            }
                            preview.playhead_secs = (s.range_start_frame.saturating_sub(1)) as f64 / fps;
                            preview.request_frame(&s.ffmpeg_path, preview.playhead_secs, false);
                        }
                        ui.label(RichText::new("→").color(TEXT_MUTED));
                        if ui
                            .add(DragValue::new(&mut s.range_end_frame).range(1..=max_f))
                            .changed()
                        {
                            if s.range_end_frame < s.range_start_frame {
                                s.range_start_frame = s.range_end_frame;
                            }
                            preview.playhead_secs = (s.range_end_frame.saturating_sub(1)) as f64 / fps;
                            preview.request_frame(&s.ffmpeg_path, preview.playhead_secs, false);
                        }
                        ui.label(
                            RichText::new(format!("(1-based · max {max_f})"))
                                .size(10.5)
                                .color(TEXT_HINT),
                        );
                    });
                }
                SequenceRangeMode::FullClip => {}
            }
        },
    );

    // 3. Quality & Hardware (Video File mode)
    if is_video {
        section_card(ui, "Quality & Hardware", ACCENT_GREEN, |ui| {
            form_row(ui, "Quality Mode", |ui, w| {
                ComboBox::from_id_salt("vid_qmode")
                    .selected_text(&s.quality_mode)
                    .width(w)
                    .show_ui(ui, |ui| {
                        for m in ["CRF (Constant Quality)", "Bitrate", "Two-Pass"] {
                            ui.selectable_value(&mut s.quality_mode, m.into(), m);
                        }
                    });
            });

            if s.quality_mode.contains("CRF") {
                form_row(ui, "CRF Quality", |ui, w| {
                    ui.spacing_mut().slider_width = (w - 210.0).max(120.0);
                    ui.add(egui::Slider::new(&mut s.crf, 0..=51));
                    ui.label(RichText::new("(lower = higher quality)").size(10.5).color(TEXT_HINT));
                });
            } else {
                form_row(ui, "Target Bitrate", |ui, _w| {
                    ui.add(
                        DragValue::new(&mut s.bitrate_kbps)
                            .speed(50.0)
                            .range(100..=150_000)
                            .suffix(" kbps"),
                    );
                });
            }

            form_row(ui, "Encoder Preset", |ui, w| {
                ComboBox::from_id_salt("vid_preset")
                    .selected_text(&s.preset)
                    .width(w)
                    .show_ui(ui, |ui| {
                        for &p in PRESETS {
                            ui.selectable_value(&mut s.preset, p.into(), p);
                        }
                    });
            });

            form_row(ui, "HW Acceleration", |ui, w| {
                ComboBox::from_id_salt("vid_hw")
                    .selected_text(&s.hw_accel)
                    .width(w)
                    .show_ui(ui, |ui| {
                        for hw in hw_encoders {
                            ui.selectable_value(&mut s.hw_accel, hw.clone(), hw);
                        }
                    });
            });
        });

        // 4. Resolution & Frame Rate
        section_card(ui, "Resolution & Frame Rate", ACCENT_AMBER, |ui| {
            form_row(ui, "Resolution", |ui, w| {
                ComboBox::from_id_salt("vid_res")
                    .selected_text(&s.resolution)
                    .width(w)
                    .show_ui(ui, |ui| {
                        for &r in RESOLUTIONS {
                            ui.selectable_value(&mut s.resolution, r.into(), r);
                        }
                    });
            });

            if s.resolution == "Custom" {
                form_row(ui, "Custom Size", |ui, _w| {
                    ui.add(DragValue::new(&mut s.custom_width).range(2..=16384).suffix(" px"));
                    ui.label("×");
                    ui.add(DragValue::new(&mut s.custom_height).range(2..=16384).suffix(" px"));
                });
            }

            if s.resolution != "Original" {
                form_row(ui, "Scaling Mode", |ui, w| {
                    ComboBox::from_id_salt("vid_scale_mode")
                        .selected_text(s.scaling_mode.label())
                        .width(w)
                        .show_ui(ui, |ui| {
                            for &m in ScalingMode::ALL {
                                ui.selectable_value(&mut s.scaling_mode, m, m.label());
                            }
                        });
                });

                if matches!(s.scaling_mode, ScalingMode::Fit | ScalingMode::NoUpscale) {
                    form_row(ui, "Padding Color", |ui, _w| {
                        let swatch = parse_hex_color(&s.pad_color);
                        let (sr, _) = ui.allocate_exact_size(Vec2::new(22.0, 22.0), Sense::hover());
                        ui.painter().rect_filled(sr, CornerRadius::same(4), swatch);
                        ui.painter().rect_stroke(
                            sr,
                            CornerRadius::same(4),
                            Stroke::new(1.0, BORDER_SUBTLE),
                            egui::StrokeKind::Inside,
                        );
                        ui.add(
                            egui::TextEdit::singleline(&mut s.pad_color)
                                .hint_text("#000000")
                                .desired_width(100.0),
                        );
                    });
                }
            }

            form_row(ui, "Frame Rate", |ui, w| {
                ComboBox::from_id_salt("vid_fps")
                    .selected_text(&s.fps)
                    .width(w)
                    .show_ui(ui, |ui| {
                        for &f in FPS_OPTIONS {
                            ui.selectable_value(&mut s.fps, f.into(), f);
                        }
                    });
            });
        });
    }

    // 5. Audio Settings
    if !is_seq && (is_audio || !matches!(s.audio_codec.as_str(), "No Audio" | "Copy")) {
        section_card(ui, "Audio Settings", ACCENT_TEAL, |ui| {
            form_row(ui, "Bitrate", |ui, w| {
                let drag_w = 88.0;
                let combo_w = (w - drag_w - 8.0).max(110.0);
                ComboBox::from_id_salt("vid_abitrate")
                    .selected_text(format!("{} kbps", s.audio_bitrate_kbps))
                    .width(combo_w)
                    .show_ui(ui, |ui| {
                        for &b in AUDIO_BITRATES {
                            ui.selectable_value(&mut s.audio_bitrate_kbps, b, format!("{b} kbps"));
                        }
                    });
                ui.add_sized(
                    [drag_w, 24.0],
                    DragValue::new(&mut s.audio_bitrate_kbps)
                        .range(32..=1024)
                        .suffix(" kbps"),
                );
            });

            form_row(ui, "Sample Rate", |ui, w| {
                ComboBox::from_id_salt("vid_asr")
                    .selected_text(&s.audio_sample_rate)
                    .width(w)
                    .show_ui(ui, |ui| {
                        for &r in AUDIO_RATES {
                            ui.selectable_value(&mut s.audio_sample_rate, r.into(), r);
                        }
                    });
            });

            form_row(ui, "Channels", |ui, w| {
                ComboBox::from_id_salt("vid_ach")
                    .selected_text(&s.audio_channels)
                    .width(w)
                    .show_ui(ui, |ui| {
                        for &ch in AUDIO_CHANNELS {
                            ui.selectable_value(&mut s.audio_channels, ch.into(), ch);
                        }
                    });
            });

            form_row(ui, "Loudness", |ui, _w| {
                ui.checkbox(&mut s.audio_loudnorm, "Normalize audio loudness (EBU R128)");
            });
        });
    }

    // 6. Image Sequence Extraction
    if is_seq {
        section_card(ui, "Image Sequence", ACCENT_CYAN, |ui| {
            form_row(ui, "Format", |ui, w| {
                ComboBox::from_id_salt("vid_seq_fmt")
                    .selected_text(s.sequence_format.label())
                    .width(w)
                    .show_ui(ui, |ui| {
                        for &fmt in &[ImageFormat::Exr, ImageFormat::Png, ImageFormat::Jpeg] {
                            if ui.selectable_value(&mut s.sequence_format, fmt, fmt.label()).changed()
                            {
                                if fmt == ImageFormat::Exr {
                                    s.sequence_colorspace = "ACEScg".into();
                                    s.suffix = "_acescg".into();
                                } else {
                                    s.sequence_colorspace = "sRGB - Display".into();
                                    s.suffix = "_frames".into();
                                }
                            }
                        }
                    });
            });

            if s.sequence_format == ImageFormat::Exr {
                form_row(ui, "Output Colorspace", |ui, w| {
                    ComboBox::from_id_salt("vid_seq_cs")
                        .selected_text(&s.sequence_colorspace)
                        .width(w)
                        .show_ui(ui, |ui| {
                            for &cs in SEQ_COLORSPACES {
                                ui.selectable_value(&mut s.sequence_colorspace, cs.into(), cs);
                            }
                        });
                });

                form_row(ui, "EXR Compression", |ui, w| {
                    let cur = if s.sequence_exr_compression == ExrCompression::Dwaa {
                        "DWAA (Default)"
                    } else {
                        s.sequence_exr_compression.label()
                    };
                    ComboBox::from_id_salt("vid_seq_exr_comp")
                        .selected_text(cur)
                        .width(w)
                        .show_ui(ui, |ui| {
                            for &c in ExrCompression::ALL {
                                let lbl = if c == ExrCompression::Dwaa {
                                    "DWAA (Default)"
                                } else {
                                    c.label()
                                };
                                ui.selectable_value(&mut s.sequence_exr_compression, c, lbl);
                            }
                        });
                });

                if matches!(
                    s.sequence_exr_compression,
                    ExrCompression::Dwaa | ExrCompression::Dwab
                ) {
                    form_row(ui, "DWA Level", |ui, w| {
                        ui.spacing_mut().slider_width = (w - 200.0).max(120.0);
                        ui.add(
                            egui::Slider::new(&mut s.sequence_exr_dwa_level, 10.0..=200.0)
                                .fixed_decimals(0),
                        );
                        ui.label(
                            RichText::new("(45 = visually lossless)")
                                .size(10.5)
                                .color(TEXT_HINT),
                        );
                    });
                }
            }

            form_row(ui, "Output Start #", |ui, _w| {
                ui.add(DragValue::new(&mut s.sequence_start_frame).range(0..=1_000_000));
                if let Some(info) = &preview.info {
                    let fps = if info.fps > 0.0 { info.fps } else { 24.0 };
                    let total_f = (info.duration * fps).round().max(1.0) as u32;
                    let end_f = s.sequence_start_frame.saturating_add(total_f.saturating_sub(1));
                    ui.label(
                        RichText::new(format!("→ {end_f} (numbering)"))
                            .size(10.5)
                            .color(TEXT_MUTED),
                    );
                }
            });

            form_row(ui, "Frame Padding", |ui, w| {
                ComboBox::from_id_salt("vid_seq_pad")
                    .selected_text(format!(
                        "{} digits (%0{}d)",
                        s.sequence_frame_padding, s.sequence_frame_padding
                    ))
                    .width(w)
                    .show_ui(ui, |ui| {
                        for p in 4..=8 {
                            ui.selectable_value(
                                &mut s.sequence_frame_padding,
                                p,
                                format!("{p} digits (%0{p}d)"),
                            );
                        }
                    });
            });

            form_row(ui, "Name Template", |ui, w| {
                ui.add(
                    egui::TextEdit::singleline(&mut s.sequence_filename_template).desired_width(w),
                );
            });

            let example = preview_sequence_filename(
                &s.sequence_filename_template,
                example_basename,
                &s.suffix,
                s.sequence_frame_padding,
                s.sequence_format.ext(),
                s.sequence_start_frame,
            );
            ui.label(
                RichText::new(format!(
                    "Example: {example}   ·   Tokens: {{prefix}} {{basename}} {{suffix}} {{frame}} {{ext}}"
                ))
                .size(10.5)
                .color(TEXT_MUTED),
            );
        });

        section_card(ui, "Quick Presets", ACCENT_PURPLE, |ui| {
            ui.horizontal_wrapped(|ui| {
                if tonal_button(ui, "Video → EXR (ACEScg DWAA)", Vec2::new(192.0, 28.0)).clicked() {
                    s.output_mode = VideoOutputMode::ImageSequence;
                    s.sequence_format = ImageFormat::Exr;
                    s.sequence_exr_compression = ExrCompression::Dwaa;
                    s.sequence_colorspace = "ACEScg".into();
                    s.suffix = "_acescg".into();
                }
                if tonal_button(ui, "Video → PNG Sequence", Vec2::new(166.0, 28.0)).clicked() {
                    s.output_mode = VideoOutputMode::ImageSequence;
                    s.sequence_format = ImageFormat::Png;
                    s.sequence_colorspace = "sRGB - Display".into();
                    s.suffix = "_frames".into();
                }
            });
        });
    }

    // 7. Output Card
    section_card(ui, "Output", ACCENT_PINK, |ui| {
        form_row(ui, "Output Folder", |ui, w| {
            ui.add(
                egui::TextEdit::singleline(&mut s.output_dir)
                    .hint_text("Same folder as input")
                    .desired_width((w - 84.0).max(120.0)),
            );
            if tonal_button(ui, "Browse", Vec2::new(76.0, 26.0)).clicked() {
                if let Some(dir) = rfd::FileDialog::new().pick_folder() {
                    s.output_dir = dir.to_string_lossy().to_string();
                }
            }
        });

        form_row(ui, "Filename Suffix", |ui, w| {
            ui.add(
                egui::TextEdit::singleline(&mut s.suffix)
                    .hint_text("_converted")
                    .desired_width(w),
            );
        });
    });
}

fn draw_clip_range_scrubber(
    ui: &mut Ui,
    s: &mut VideoConversionSettings,
    preview: &mut VideoClipPreviewState,
) {
    let dur = preview
        .info
        .as_ref()
        .map(|i| i.duration.max(0.2))
        .unwrap_or(10.0);
    let h = 54.0;
    let (rect, resp) = ui.allocate_exact_size(Vec2::new(ui.available_width(), h), Sense::click_and_drag());
    let painter = ui.painter_at(rect);

    painter.rect_filled(rect, CornerRadius::same(8), BG_SURFACE_LOW);

    // Draw filmstrip tiles
    if !preview.thumb_textures.is_empty() {
        let n = preview.thumb_textures.len();
        let tile_w = rect.width() / n as f32;
        for (i, tex) in preview.thumb_textures.iter().enumerate() {
            let tile_rect = Rect::from_min_size(
                Pos2::new(rect.min.x + i as f32 * tile_w, rect.min.y),
                Vec2::new(tile_w + 0.5, rect.height()),
            );
            painter.image(
                tex.id(),
                tile_rect,
                Rect::from_min_max(Pos2::ZERO, Pos2::new(1.0, 1.0)),
                Color32::from_rgba_unmultiplied(255, 255, 255, 195),
            );
        }
    }

    // Audio waveform overlay along lower half
    if !preview.waveform.is_empty() {
        let n = preview.waveform.len();
        let bar_w = rect.width() / n as f32;
        let mid_y = rect.max.y - 14.0;
        for (i, &peak) in preview.waveform.iter().enumerate() {
            let x = rect.min.x + i as f32 * bar_w;
            let bh = (peak * 22.0).max(1.5);
            painter.line_segment(
                [Pos2::new(x, mid_y - bh * 0.5), Pos2::new(x, mid_y + bh * 0.5)],
                Stroke::new((bar_w * 0.75).max(1.0), Color32::from_rgba_unmultiplied(255, 255, 255, 110)),
            );
        }
    }

    let t_to_x = |t: f64| rect.min.x + ((t / dur).clamp(0.0, 1.0) as f32) * rect.width();
    let x_to_t = |x: f32| (((x - rect.min.x) / rect.width().max(1.0)).clamp(0.0, 1.0) as f64) * dur;

    let fps = preview
        .info
        .as_ref()
        .map(|i| if i.fps > 0.0 { i.fps } else { 24.0 })
        .unwrap_or(24.0);
    let (in_t, out_t) = match s.sequence_range_mode {
        SequenceRangeMode::FullClip => (0.0, dur),
        SequenceRangeMode::TimeRange => {
            let i = s.sequence_start_time.clamp(0.0, dur);
            let o = s.sequence_end_time.clamp((i + 0.05).min(dur), dur);
            (i, o)
        }
        SequenceRangeMode::FrameRange => {
            let sf = s.range_start_frame.max(1);
            let ef = s.range_end_frame.max(sf);
            let i = ((sf - 1) as f64 / fps).clamp(0.0, dur);
            let o = (ef as f64 / fps).clamp((i + 0.05).min(dur), dur);
            (i, o)
        }
    };
    let in_x = t_to_x(in_t);
    let out_x = t_to_x(out_t);

    // Dim outside [IN, OUT]
    if in_x > rect.min.x + 1.0 {
        painter.rect_filled(
            Rect::from_min_max(rect.min, Pos2::new(in_x, rect.max.y)),
            CornerRadius::ZERO,
            Color32::from_rgba_unmultiplied(0, 0, 0, 155),
        );
    }
    if out_x < rect.max.x - 1.0 {
        painter.rect_filled(
            Rect::from_min_max(Pos2::new(out_x, rect.min.y), rect.max),
            CornerRadius::ZERO,
            Color32::from_rgba_unmultiplied(0, 0, 0, 155),
        );
    }

    // Selected span top/bottom highlight
    let span_rect = Rect::from_min_max(Pos2::new(in_x, rect.min.y), Pos2::new(out_x, rect.max.y));
    painter.rect_stroke(
        span_rect,
        CornerRadius::same(4),
        Stroke::new(1.5, ACCENT_BLUE.gamma_multiply(0.7)),
        egui::StrokeKind::Inside,
    );

    // Blue IN handle & Green OUT handle
    painter.rect_filled(
        Rect::from_min_max(Pos2::new(in_x - 3.0, rect.min.y), Pos2::new(in_x + 4.0, rect.max.y)),
        CornerRadius::same(3),
        ACCENT_BLUE,
    );
    painter.rect_filled(
        Rect::from_min_max(Pos2::new(out_x - 4.0, rect.min.y), Pos2::new(out_x + 3.0, rect.max.y)),
        CornerRadius::same(3),
        ACCENT_GREEN,
    );

    // Amber playhead
    let ph_x = t_to_x(preview.playhead_secs);
    painter.line_segment(
        [Pos2::new(ph_x, rect.min.y), Pos2::new(ph_x, rect.max.y)],
        Stroke::new(2.0, ACCENT_PLAYHEAD),
    );
    painter.circle_filled(Pos2::new(ph_x, rect.min.y + 5.0), 4.0, ACCENT_PLAYHEAD);

    painter.rect_stroke(
        rect,
        CornerRadius::same(8),
        Stroke::new(1.0, BORDER_SUBTLE),
        egui::StrokeKind::Inside,
    );

    // Interactions
    if let Some(pos) = resp.interact_pointer_pos() {
        let t_now = x_to_t(pos.x);
        if resp.drag_started() || resp.clicked() {
            preview.drag_anchor_t = t_now;
            preview.drag_orig_in = in_t;
            preview.drag_orig_out = out_t;
            if (pos.x - in_x).abs() <= 10.0 {
                preview.drag = RangeDrag::InHandle;
            } else if (pos.x - out_x).abs() <= 10.0 {
                preview.drag = RangeDrag::OutHandle;
            } else if resp.clicked() {
                preview.drag = RangeDrag::Playhead;
                preview.playhead_secs = t_now;
                preview.request_frame(&s.ffmpeg_path, t_now, true);
            } else if pos.x > in_x + 10.0 && pos.x < out_x - 10.0 && pos.y > rect.min.y + 14.0 {
                preview.drag = RangeDrag::Span;
            } else {
                preview.drag = RangeDrag::Playhead;
            }
        }
        if resp.dragged() {
            match preview.drag {
                RangeDrag::InHandle => {
                    s.sequence_range_mode = SequenceRangeMode::TimeRange;
                    let new_in = t_now.clamp(0.0, (out_t - 0.1).max(0.0));
                    s.sequence_start_time = new_in;
                    s.sequence_end_time = out_t;
                    preview.playhead_secs = new_in;
                    preview.request_frame(&s.ffmpeg_path, new_in, false);
                }
                RangeDrag::OutHandle => {
                    s.sequence_range_mode = SequenceRangeMode::TimeRange;
                    let new_out = t_now.clamp((in_t + 0.1).min(dur), dur);
                    s.sequence_start_time = in_t;
                    s.sequence_end_time = new_out;
                    preview.playhead_secs = new_out;
                    preview.request_frame(&s.ffmpeg_path, new_out, false);
                }
                RangeDrag::Span => {
                    s.sequence_range_mode = SequenceRangeMode::TimeRange;
                    let dt = t_now - preview.drag_anchor_t;
                    let span = preview.drag_orig_out - preview.drag_orig_in;
                    let new_in = (preview.drag_orig_in + dt).clamp(0.0, (dur - span).max(0.0));
                    s.sequence_start_time = new_in;
                    s.sequence_end_time = (new_in + span).min(dur);
                    preview.playhead_secs = new_in;
                    preview.request_frame(&s.ffmpeg_path, new_in, false);
                }
                RangeDrag::Playhead => {
                    preview.playhead_secs = t_now;
                    preview.request_frame(&s.ffmpeg_path, t_now, false);
                }
                RangeDrag::None => {}
            }
        }
    }
    if resp.drag_stopped() {
        if preview.drag != RangeDrag::None {
            preview.request_frame(&s.ffmpeg_path, preview.playhead_secs, true);
        }
        preview.drag = RangeDrag::None;
    }

    // Hover hint
    resp.on_hover_text("Drag blue IN / green OUT handles to set clip range · click or drag top to scrub preview");
}

fn parse_hex_color(raw: &str) -> Color32 {
    let hex = raw.trim().trim_start_matches('#');
    if hex.len() == 6 {
        if let (Ok(r), Ok(g), Ok(b)) = (
            u8::from_str_radix(&hex[0..2], 16),
            u8::from_str_radix(&hex[2..4], 16),
            u8::from_str_radix(&hex[4..6], 16),
        ) {
            return Color32::from_rgb(r, g, b);
        }
    }
    Color32::BLACK
}
