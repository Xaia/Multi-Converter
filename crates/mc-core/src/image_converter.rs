use std::collections::{BTreeMap, HashMap};
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::thread;
use std::time::Instant;

use anyhow::{anyhow, Result};
use crossbeam_channel::bounded;
use mc_native::{CpuProcessor, OcioConfig};
use parking_lot::Mutex;
use rayon::prelude::*;

use crate::color_detection::detect_colorspace_with_hint;
use crate::image_io::{read_image_f32, resize_float_image, write_image_f32, WriteImageOptions};
use crate::process_utils::{configure_command, format_elapsed, resolve_file_collision};
use crate::sequence::expand_sequence_for_gaps;
use crate::settings::{
    ImageConversionSettings, ImageFormat, MetadataPolicy, ScalingMode,
};

#[derive(Debug, Clone)]
pub struct ConversionResult {
    pub success: bool,
    pub skipped: bool,
    pub cancelled: bool,
    pub output_path: Option<PathBuf>,
    pub error: Option<String>,
    pub elapsed_secs: f64,
    pub elapsed_str: String,
    pub gap_warnings: Vec<u64>,
}

impl ConversionResult {
    pub fn ok(output: PathBuf, elapsed: f64) -> Self {
        Self {
            success: true,
            skipped: false,
            cancelled: false,
            output_path: Some(output),
            error: None,
            elapsed_secs: elapsed,
            elapsed_str: format_elapsed(elapsed),
            gap_warnings: Vec::new(),
        }
    }

    pub fn skipped(output: PathBuf) -> Self {
        Self {
            success: true,
            skipped: true,
            cancelled: false,
            output_path: Some(output),
            error: None,
            elapsed_secs: 0.0,
            elapsed_str: "0ms".into(),
            gap_warnings: Vec::new(),
        }
    }

    pub fn cancelled(elapsed: f64) -> Self {
        Self {
            success: false,
            skipped: false,
            cancelled: true,
            output_path: None,
            error: Some("Cancelled by user".into()),
            elapsed_secs: elapsed,
            elapsed_str: format_elapsed(elapsed),
            gap_warnings: Vec::new(),
        }
    }

    pub fn err(msg: impl Into<String>, elapsed: f64) -> Self {
        Self {
            success: false,
            skipped: false,
            cancelled: false,
            output_path: None,
            error: Some(msg.into()),
            elapsed_secs: elapsed,
            elapsed_str: format_elapsed(elapsed),
            gap_warnings: Vec::new(),
        }
    }
}

pub fn load_ocio_for_settings(settings: &ImageConversionSettings) -> Result<OcioConfig> {
    if settings.use_custom_ocio && !settings.ocio_config_path.trim().is_empty() {
        return OcioConfig::from_spec(settings.ocio_config_path.trim()).map_err(|e| anyhow!("{e}"));
    }
    settings
        .ocio_profile
        .load_config(&settings.ocio_config_path)
        .map_err(|e| anyhow!("{e}"))
}

pub fn apply_colorspace_transform(
    ocio: Option<&OcioConfig>,
    pixels: &mut [f32],
    channels: u32,
    input_cs: &str,
    output_cs: &str,
) -> Result<()> {
    apply_colorspace_transform_with_view(ocio, pixels, channels, input_cs, output_cs, "")
}

pub fn apply_colorspace_transform_with_view(
    ocio: Option<&OcioConfig>,
    pixels: &mut [f32],
    channels: u32,
    input_cs: &str,
    output_cs: &str,
    view: &str,
) -> Result<()> {
    let clean_out = output_cs.replace(" (No Conversion)", "");
    if input_cs == clean_out || input_cs == "Raw" || clean_out.starts_with("Raw") {
        return Ok(());
    }
    let cfg = ocio.ok_or_else(|| {
        anyhow!("OpenColorIO and a valid config are required for color conversion")
    })?;
    let proc = cfg
        .processor_with_view(input_cs, &clean_out, view)
        .map_err(|e| anyhow!("{e}"))?;
    proc.apply_interleaved(pixels, channels)
        .map_err(|e| anyhow!("{e}"))
}

pub fn sequence_video_colorspace(settings: &ImageConversionSettings) -> String {
    let out = settings.output_colorspace.trim();
    if matches!(
        out,
        "" | "ACEScg"
            | "ACES2065-1"
            | "ACEScct"
            | "Linear Rec.709 (sRGB)"
            | "Raw"
            | "Raw (No Conversion)"
    ) {
        "sRGB - Display".to_string()
    } else {
        out.to_string()
    }
}

pub fn sequence_video_transfer(output_cs: &str) -> Result<&'static str> {
    match output_cs {
        "sRGB - Display"
        | "sRGB - Texture"
        | "sRGB Encoded Rec.709 (sRGB)"
        | "Gamma 2.2 Rec.709 - Display" => Ok("iec61966-2-1"),
        "Rec.1886 Rec.709 - Display" => Ok("bt709"),
        _ => Err(anyhow!(
            "MP4 output supports sRGB or Rec.1886 Rec.709; select one of those output spaces"
        )),
    }
}

fn colorspace_to_suffix(cs: &str) -> String {
    if cs.trim().is_empty() {
        return "converted".into();
    }
    let text = cs
        .replace("(No Conversion)", "")
        .replace(' ', "-")
        .replace('.', "")
        .replace("--", "-")
        .replace('/', "-");
    text.trim_matches('-').to_ascii_lowercase()
}

fn strip_colorspace_suffix(stem: &str, settings: &ImageConversionSettings) -> String {
    let mut tokens: Vec<String> = vec![
        "raw",
        "srgb",
        "srgb-texture",
        "srgb_texture",
        "srgb-display",
        "srgb_display",
        "lin",
        "linear",
        "lin-srgb",
        "lin_srgb",
        "rec709",
        "bt709",
        "acescg",
        "aces2065-1",
        "aces2065_1",
        "aces2065",
        "aces",
        "display",
        "rec1886",
        "rec1886-rec709",
        "rec1886_rec709",
    ]
    .into_iter()
    .map(String::from)
    .collect();

    for key in ["raw", "lin_srgb", "acescg", "srgb_texture"] {
        if let Some(val) = settings.color_detection.patterns.get(key) {
            let t = val.trim_start_matches('_').replace(' ', "-").to_ascii_lowercase();
            if !t.is_empty() {
                tokens.push(t);
            }
        }
    }
    for vals in settings.color_detection.custom_patterns.values() {
        for v in vals {
            let t = v.replace(' ', "-").to_ascii_lowercase();
            if !t.is_empty() {
                tokens.push(t);
            }
        }
    }
    tokens.sort_by(|a, b| b.len().cmp(&a.len()));
    tokens.dedup();

    // UTF-8 & dot-safe suffix stripping: find trailing separator ('_' or '-') and compare normalized suffix.
    let norm = |s: &str| s.replace(' ', "-").replace('.', "").to_ascii_lowercase();
    let mut cleaned = stem.to_string();
    loop {
        let mut matched_cut: Option<usize> = None;
        for (byte_idx, ch) in cleaned.char_indices().rev() {
            if byte_idx == 0 {
                break;
            }
            if ch == '_' || ch == '-' {
                let tail = &cleaned[byte_idx + ch.len_utf8()..];
                let norm_tail = norm(tail);
                if tokens.iter().any(|tok| norm_tail == *tok) {
                    matched_cut = Some(byte_idx);
                    break;
                }
            }
        }
        if let Some(cut) = matched_cut {
            cleaned.truncate(cut);
        } else {
            break;
        }
    }
    cleaned.trim_end_matches(['_', '-', ' ']).to_string()
}

pub fn normalize_pad_color(color: &str) -> String {
    let hex = color.trim().trim_start_matches('#');
    if hex.len() == 6 && hex.chars().all(|c| c.is_ascii_hexdigit()) {
        format!("0x{}", hex.to_ascii_lowercase())
    } else {
        "0x000000".to_string()
    }
}

pub fn resolve_named_resolution(name: &str, custom_w: u32, custom_h: u32) -> Option<(u32, u32)> {
    match name.trim() {
        "Original" | "" => None,
        "4K (3840x2160)" => Some((3840, 2160)),
        "1440p (2560x1440)" => Some((2560, 1440)),
        "1080p (1920x1080)" => Some((1920, 1080)),
        "720p (1280x720)" => Some((1280, 720)),
        "480p (854x480)" => Some((854, 480)),
        "Custom" if custom_w > 0 && custom_h > 0 => Some((custom_w, custom_h)),
        _ => None,
    }
}

pub fn build_sequence_video_scale_filter(
    width: u32,
    height: u32,
    settings: &ImageConversionSettings,
) -> String {
    let flags = settings.resample_filter.ffmpeg_flag();
    let pad_color = normalize_pad_color(&settings.sequence_video_pad_color);
    match settings.sequence_video_scaling_mode {
        ScalingMode::Stretch => format!("scale={width}:{height}:flags={flags}"),
        ScalingMode::FillCrop => format!(
            "scale={width}:{height}:flags={flags}:force_original_aspect_ratio=increase,crop={width}:{height}"
        ),
        ScalingMode::NoUpscale => format!(
            "scale=w='min({width}\\,iw)':h='min({height}\\,ih)':flags={flags}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={pad_color}"
        ),
        ScalingMode::Fit => format!(
            "scale={width}:{height}:flags={flags}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={pad_color}"
        ),
    }
}

pub fn convert_image_file(
    input_path: &Path,
    settings: &ImageConversionSettings,
    ocio: Option<&OcioConfig>,
    cancel: &AtomicBool,
    mut on_progress: impl FnMut(f32, String),
) -> ConversionResult {
    let start = Instant::now();
    if cancel.load(Ordering::Relaxed) {
        return ConversionResult::cancelled(0.0);
    }

    let fname = input_path
        .file_name()
        .and_then(|s| s.to_str())
        .unwrap_or("image");
    on_progress(0.0, format!("Reading: {fname}"));

    let mut img = match read_image_f32(input_path) {
        Ok(i) => i,
        Err(e) => return ConversionResult::err(format!("{e}"), start.elapsed().as_secs_f64()),
    };

    if cancel.load(Ordering::Relaxed) {
        return ConversionResult::cancelled(start.elapsed().as_secs_f64());
    }

    let input_cs = if settings.input_colorspace == "Auto-detect" {
        detect_colorspace_with_hint(
            input_path,
            &settings.colorspace_overrides,
            &settings.color_detection,
            false,
            Some(&img.header_hint),
        )
        .colorspace
    } else {
        settings.input_colorspace.clone()
    };

    let mut output_cs = settings.output_colorspace.clone();
    if matches!(settings.format, ImageFormat::Jpeg)
        && matches!(output_cs.as_str(), "ACEScg" | "ACES2065-1")
    {
        output_cs = "sRGB - Display".to_string();
    }

    let output_dir = if settings.output_dir.trim().is_empty() {
        input_path
            .parent()
            .unwrap_or_else(|| Path::new("."))
            .to_path_buf()
    } else {
        PathBuf::from(settings.output_dir.trim())
    };
    if let Err(e) = std::fs::create_dir_all(&output_dir) {
        return ConversionResult::err(
            format!("Invalid output path: {e}"),
            start.elapsed().as_secs_f64(),
        );
    }

    let user_suffix = settings.suffix.trim();
    let suffix = if user_suffix.is_empty() {
        format!("_{}", colorspace_to_suffix(&output_cs))
    } else if user_suffix.starts_with('_') {
        user_suffix.to_string()
    } else {
        format!("_{user_suffix}")
    };

    let stem = input_path
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or("image");
    let base_stem = strip_colorspace_suffix(stem, settings);
    let candidate = output_dir.join(format!("{base_stem}{suffix}.{}", settings.format.ext()));
    let (resolved, skip) = resolve_file_collision(&candidate, settings.collision_policy);
    if skip {
        return ConversionResult::skipped(candidate);
    }
    let Some(output_path) = resolved else {
        return ConversionResult::err("Failed to resolve output collision", start.elapsed().as_secs_f64());
    };

    on_progress(35.0, format!("Converting: {input_cs} → {output_cs}"));
    if let Err(e) = apply_colorspace_transform_with_view(
        ocio,
        &mut img.data,
        img.channels,
        &input_cs,
        &output_cs,
        &settings.ocio_view,
    ) {
        return ConversionResult::err(format!("{e}"), start.elapsed().as_secs_f64());
    }

    let scale_pct = settings.scale_percent.clamp(1, 800);
    if scale_pct != 100 {
        on_progress(60.0, format!("Resizing ({scale_pct}%)..."));
        let new_w = ((img.width as f64) * (scale_pct as f64 / 100.0)).round().max(1.0) as u32;
        let new_h = ((img.height as f64) * (scale_pct as f64 / 100.0)).round().max(1.0) as u32;
        match resize_float_image(&img, new_w, new_h, settings.resample_filter) {
            Ok(resized) => img = resized,
            Err(e) => return ConversionResult::err(format!("Resize failed: {e}"), start.elapsed().as_secs_f64()),
        }
    }

    if cancel.load(Ordering::Relaxed) {
        return ConversionResult::cancelled(start.elapsed().as_secs_f64());
    }

    on_progress(80.0, "Writing output...".into());
    let write_opts = WriteImageOptions {
        format: settings.format,
        bit_depth: settings.bit_depth,
        exr_compression: settings.exr_compression,
        exr_dwa_level: settings.exr_dwa_level,
        exr_tile_size: settings.exr_tile_size,
        exr_generate_mipmaps: settings.exr_generate_mipmaps,
        jpeg_quality: settings.jpeg_quality,
        output_colorspace: output_cs,
        png_hdr_tagging: settings.png_hdr_tagging,
        png_hdr_preset: settings.png_hdr_preset.clone(),
        png_strip_conflicts: settings.png_strip_conflicts,
    };

    if let Err(e) = write_image_f32(&output_path, &img, &write_opts) {
        return ConversionResult::err(format!("{e}"), start.elapsed().as_secs_f64());
    }

    let elapsed = start.elapsed().as_secs_f64();
    on_progress(100.0, format!("Complete! Time: {}", format_elapsed(elapsed)));
    ConversionResult::ok(output_path, elapsed)
}

/// High-speed parallel Sequence -> MP4 converter.
/// Decodes & color-transforms frames in parallel across CPU cores with Rayon and
/// pipes 16-bit RGB (`rgb48le`) directly into FFmpeg stdin (zero temp PNG files!).
pub fn convert_sequence_to_video(
    sequence_name: &str,
    sequence_files: &[PathBuf],
    settings: &ImageConversionSettings,
    ocio: Option<&OcioConfig>,
    cancel: Arc<AtomicBool>,
    mut on_progress: impl FnMut(f32, String),
) -> ConversionResult {
    let start = Instant::now();
    if cancel.load(Ordering::Relaxed) {
        return ConversionResult::cancelled(0.0);
    }

    let output_cs = sequence_video_colorspace(settings);
    let transfer = match sequence_video_transfer(&output_cs) {
        Ok(t) => t,
        Err(e) => return ConversionResult::err(format!("{e}"), start.elapsed().as_secs_f64()),
    };

    let existing: Vec<PathBuf> = sequence_files
        .iter()
        .filter(|p| p.is_file())
        .cloned()
        .collect();
    if existing.is_empty() {
        return ConversionResult::err("No valid sequence files found", 0.0);
    }

    let (frames, missing_frames) =
        match expand_sequence_for_gaps(&existing, settings.sequence_gap_policy) {
            Ok(v) => v,
            Err(e) => return ConversionResult::err(e, 0.0),
        };

    let output_dir = if settings.output_dir.trim().is_empty() {
        frames[0]
            .parent()
            .unwrap_or_else(|| Path::new("."))
            .to_path_buf()
    } else {
        PathBuf::from(settings.output_dir.trim())
    };
    if let Err(e) = std::fs::create_dir_all(&output_dir) {
        return ConversionResult::err(format!("Invalid output path: {e}"), 0.0);
    }

    let suffix_raw = settings.suffix.trim();
    let suffix = if suffix_raw.is_empty() {
        "_video".to_string()
    } else if suffix_raw.starts_with('_') {
        suffix_raw.to_string()
    } else {
        format!("_{suffix_raw}")
    };
    let candidate = output_dir.join(format!("{sequence_name}{suffix}.mp4"));
    let (resolved, skip) = resolve_file_collision(&candidate, settings.collision_policy);
    if skip {
        return ConversionResult::skipped(candidate);
    }
    let Some(output_path) = resolved else {
        return ConversionResult::err("Failed to resolve output collision", 0.0);
    };

    // Probe first frame to establish exact displayWindow dimensions for raw pipe.
    let first_img = match read_image_f32(&frames[0]) {
        Ok(i) => i,
        Err(e) => return ConversionResult::err(format!("Failed reading first frame: {e}"), 0.0),
    };
    let (src_w, src_h) = (first_img.width, first_img.height);

    // Pre-validate OCIO transform if needed so we fail fast before spawning FFmpeg.
    let first_in_cs = if settings.input_colorspace == "Auto-detect" {
        detect_colorspace_with_hint(
            &frames[0],
            &settings.colorspace_overrides,
            &settings.color_detection,
            false,
            Some(&first_img.header_hint),
        )
        .colorspace
    } else {
        settings.input_colorspace.clone()
    };
    if first_in_cs != output_cs && first_in_cs != "Raw" && !output_cs.starts_with("Raw") {
        let Some(cfg) = ocio else {
            return ConversionResult::err(
                "OpenColorIO and a valid config are required for color conversion",
                0.0,
            );
        };
        if let Err(e) = cfg.processor(&first_in_cs, &output_cs) {
            return ConversionResult::err(format!("{e}"), 0.0);
        }
    }

    let fps = if settings.sequence_video_fps > 0.0 {
        settings.sequence_video_fps
    } else {
        24.0
    };
    let codec = if settings.sequence_video_codec.contains("265") {
        "libx265"
    } else {
        "libx264"
    };
    let ffmpeg_bin = if settings.ffmpeg_path.trim().is_empty() {
        "ffmpeg"
    } else {
        settings.ffmpeg_path.trim()
    };

    // Build ASWF-accurate filter chain keeping resize/pad in 16-bit RGB before explicit BT.709 YCbCr.
    let mut filters = vec!["format=gbrp16le".to_string()];
    let scale_pct = settings.scale_percent.clamp(1, 800);
    let target_res = resolve_named_resolution(
        &settings.sequence_video_resolution,
        settings.sequence_video_custom_width,
        settings.sequence_video_custom_height,
    );
    if scale_pct != 100 {
        let factor = scale_pct as f64 / 100.0;
        filters.push(format!(
            "scale=trunc(iw*{factor:.4}/2)*2:trunc(ih*{factor:.4}/2)*2:flags={}",
            settings.resample_filter.ffmpeg_flag()
        ));
    } else if let Some((w, h)) = target_res {
        filters.push(build_sequence_video_scale_filter(w, h, settings));
    } else {
        filters.push("pad=ceil(iw/2)*2:ceil(ih/2)*2".to_string());
    }
    filters.push("format=gbrp16le".to_string());
    filters.push(
        "scale=in_range=full:out_range=tv:in_color_matrix=bt709:out_color_matrix=bt709".to_string(),
    );
    filters.push("format=yuv420p".to_string());
    filters.push(format!(
        "setparams=range=limited:color_primaries=bt709:color_trc={transfer}:colorspace=bt709"
    ));

    let mut cmd = Command::new(ffmpeg_bin);
    configure_command(&mut cmd);
    cmd.args([
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb48le",
        "-s",
        &format!("{src_w}x{src_h}"),
        "-framerate",
        &format!("{fps}"),
        "-i",
        "pipe:0",
        "-an",
        "-c:v",
        codec,
        "-preset",
        &settings.sequence_video_preset,
        "-crf",
        &settings.sequence_video_crf.to_string(),
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
    ]);
    if codec == "libx265" {
        cmd.args(["-tag:v", "hvc1"]);
    }
    cmd.args([
        "-vf",
        &filters.join(","),
        "-color_range",
        "tv",
        "-colorspace",
        "bt709",
        "-color_primaries",
        "bt709",
        "-color_trc",
        transfer,
    ]);
    match settings.metadata_policy {
        MetadataPolicy::Strip => {
            cmd.args(["-map_metadata", "-1", "-map_chapters", "-1"]);
        }
        MetadataPolicy::Preserve => {
            cmd.args(["-map_metadata", "0"]);
        }
    }
    cmd.arg(&output_path)
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::piped());

    let mut child = match cmd.spawn() {
        Ok(c) => c,
        Err(e) => return ConversionResult::err(format!("Failed to start FFmpeg: {e}"), 0.0),
    };

    let mut stdin = child.stdin.take().expect("piped stdin");
    let stderr = child.stderr.take().expect("piped stderr");

    // Drain FFmpeg stderr on a helper thread so the pipe never deadlocks.
    let stderr_handle = thread::spawn(move || {
        let reader = BufReader::new(stderr);
        let mut lines = Vec::new();
        for line in reader.lines().map_while(Result::ok) {
            lines.push(line);
            if lines.len() > 40 {
                lines.remove(0);
            }
        }
        lines
    });

    // Bounded parallel decode+OCIO stage -> ordered writer into FFmpeg stdin.
    let total = frames.len();
    let lookahead = (rayon::current_num_threads() * 2).clamp(4, 24);
    let (tx, rx) = bounded::<(usize, Result<Vec<u8>>)>(lookahead);

    let frames_arc = Arc::new(frames);
    let settings_arc = Arc::new(settings.clone());
    let ocio_owned = ocio.cloned();
    let out_cs_owned = output_cs.clone();
    let cancel_prod = cancel.clone();
    let proc_cache: Arc<Mutex<HashMap<String, Arc<CpuProcessor>>>> =
        Arc::new(Mutex::new(HashMap::new()));

    let producer = thread::spawn(move || {
        // Process in batches of `lookahead` so frames arrive near-in-order with bounded RAM.
        for chunk_start in (0..frames_arc.len()).step_by(lookahead) {
            if cancel_prod.load(Ordering::Relaxed) {
                break;
            }
            let chunk_end = (chunk_start + lookahead).min(frames_arc.len());
            let batch: Vec<(usize, Result<Vec<u8>>)> = (chunk_start..chunk_end)
                .into_par_iter()
                .map(|idx| {
                    if cancel_prod.load(Ordering::Relaxed) {
                        return (idx, Err(anyhow!("Cancelled by user")));
                    }
                    let path = &frames_arc[idx];
                    let res = (|| -> Result<Vec<u8>> {
                        let mut img = read_image_f32(path)?;
                        if img.width != src_w || img.height != src_h {
                            img = resize_float_image(
                                &img,
                                src_w,
                                src_h,
                                settings_arc.resample_filter,
                            )?;
                        }
                        let in_cs = if settings_arc.input_colorspace == "Auto-detect" {
                            detect_colorspace_with_hint(
                                path,
                                &settings_arc.colorspace_overrides,
                                &settings_arc.color_detection,
                                false,
                                Some(&img.header_hint),
                            )
                            .colorspace
                        } else {
                            settings_arc.input_colorspace.clone()
                        };
                        let clean_out = out_cs_owned.replace(" (No Conversion)", "");
                        if in_cs != clean_out && in_cs != "Raw" && !clean_out.starts_with("Raw") {
                            let cache_key = format!(
                                "{in_cs}=>{clean_out}|{}",
                                settings_arc.ocio_view.trim()
                            );
                            let proc_arc = {
                                let guard = proc_cache.lock();
                                guard.get(&cache_key).cloned()
                            };
                            let proc_arc = match proc_arc {
                                Some(p) => p,
                                None => {
                                    let cfg = ocio_owned.as_ref().ok_or_else(|| {
                                        anyhow!("OpenColorIO and a valid config are required for color conversion")
                                    })?;
                                    let p = Arc::new(
                                        cfg.processor_with_view(
                                            &in_cs,
                                            &clean_out,
                                            &settings_arc.ocio_view,
                                        )
                                        .map_err(|e| anyhow!("{e}"))?,
                                    );
                                    proc_cache.lock().insert(cache_key, p.clone());
                                    p
                                }
                            };
                            proc_arc
                                .apply_interleaved(&mut img.data, img.channels)
                                .map_err(|e| anyhow!("{e}"))?;
                        }
                        Ok(img.to_rgb_u16_le_bytes())
                    })();
                    (idx, res)
                })
                .collect();

            for item in batch {
                if tx.send(item).is_err() {
                    return;
                }
            }
        }
    });

    let mut pending: BTreeMap<usize, Vec<u8>> = BTreeMap::new();
    let mut next_idx = 0usize;
    let mut pipe_err: Option<String> = None;

    for (idx, frame_res) in rx {
        if cancel.load(Ordering::Relaxed) {
            pipe_err = Some("Cancelled by user".into());
            break;
        }
        match frame_res {
            Ok(bytes) => {
                pending.insert(idx, bytes);
                while let Some(buf) = pending.remove(&next_idx) {
                    if let Err(e) = stdin.write_all(&buf) {
                        pipe_err = Some(format!("FFmpeg pipe write error: {e}"));
                        break;
                    }
                    next_idx += 1;
                    let pct = ((next_idx as f32) / (total as f32) * 95.0).min(95.0);
                    on_progress(pct, format!("Encoding frame {next_idx}/{total}"));
                }
                if pipe_err.is_some() {
                    break;
                }
            }
            Err(e) => {
                pipe_err = Some(format!("{e}"));
                break;
            }
        }
    }

    drop(stdin);
    let _ = producer.join();

    if cancel.load(Ordering::Relaxed) {
        let _ = child.kill();
        let _ = child.wait();
        let _ = stderr_handle.join();
        let _ = std::fs::remove_file(&output_path);
        return ConversionResult::cancelled(start.elapsed().as_secs_f64());
    }

    on_progress(97.0, "Finalizing MP4...".into());
    let status = child.wait();
    let stderr_lines = stderr_handle.join().unwrap_or_default();

    if let Some(err) = pipe_err {
        let _ = std::fs::remove_file(&output_path);
        return ConversionResult::err(err, start.elapsed().as_secs_f64());
    }

    match status {
        Ok(s) if s.success() => {
            let elapsed = start.elapsed().as_secs_f64();
            on_progress(100.0, format!("Complete! Time: {}", format_elapsed(elapsed)));
            let mut res = ConversionResult::ok(output_path, elapsed);
            res.gap_warnings = missing_frames;
            res
        }
        Ok(_) => {
            let msg = stderr_lines
                .iter()
                .rev()
                .take(8)
                .cloned()
                .collect::<Vec<_>>()
                .into_iter()
                .rev()
                .collect::<Vec<_>>()
                .join("\n");
            let _ = std::fs::remove_file(&output_path);
            ConversionResult::err(
                if msg.is_empty() {
                    "FFmpeg failed to encode video".into()
                } else {
                    msg
                },
                start.elapsed().as_secs_f64(),
            )
        }
        Err(e) => ConversionResult::err(format!("FFmpeg wait error: {e}"), start.elapsed().as_secs_f64()),
    }
}
