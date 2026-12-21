use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::Instant;

use anyhow::{anyhow, Result};
use mc_core::image_converter::{
    convert_image_file, convert_sequence_to_video, ConversionResult,
};
use mc_core::process_utils::format_elapsed;
use mc_core::settings::{
    BitDepth, CollisionPolicy, ImageConversionSettings, ImageFormat, ImageOutputMode, OcioProfile,
};
use mc_core::video_converter::{
    extract_video_to_native_exr_sequence, run_ffmpeg_with_progress, NativeExrExtractOptions,
};
use mc_native::{ExrCompression, OcioConfig};

use crate::timeline::{ClipItem, MediaSource, QuickEditState};

#[derive(Debug, Clone)]
pub struct EditExportOptions {
    pub ffmpeg_path: String,
    pub codec: String, // "libx264" | "libx265"
    pub crf: u8,
    pub preset: String,
    pub output_path: PathBuf,
    pub lossless_cut_copy: bool,
    pub shot_sequence_format: Option<ImageFormat>,
    pub exr_compression: ExrCompression,
    pub first_frame_number: u32,
    pub target_colorspace: String,
    pub ocio_spec: Option<String>,
}

impl Default for EditExportOptions {
    fn default() -> Self {
        Self {
            ffmpeg_path: "ffmpeg".into(),
            codec: "libx264".into(),
            crf: 18,
            preset: "medium".into(),
            output_path: PathBuf::new(),
            lossless_cut_copy: false,
            shot_sequence_format: None,
            exr_compression: ExrCompression::Dwaa,
            first_frame_number: 1001,
            target_colorspace: "ACEScg".into(),
            ocio_spec: None,
        }
    }
}

/// Sanitize a user-edited shot name so it is always a safe filename/directory component.
pub fn sanitize_shot_name(raw: &str) -> String {
    let cleaned: String = raw
        .trim()
        .chars()
        .map(|c| match c {
            '/' | '\\' | ':' | '*' | '?' | '"' | '<' | '>' | '|' => '_',
            c if c.is_control() => '_',
            other => other,
        })
        .collect();
    let trimmed = cleaned.trim_matches(['.', ' ']);
    if trimmed.is_empty() {
        "shot".to_string()
    } else {
        trimmed.to_string()
    }
}

fn load_export_ocio(opts: &EditExportOptions) -> Option<OcioConfig> {
    if let Some(spec) = &opts.ocio_spec {
        if !spec.trim().is_empty() {
            return OcioConfig::from_spec(spec.trim()).ok();
        }
    }
    OcioConfig::aces_2_0_cg()
        .or_else(|_| OcioConfig::bundled_default())
        .ok()
}

fn write_ffconcat_list(dir: &Path, idx: usize, frames: &[PathBuf], fps: f64) -> Result<PathBuf> {
    let list_path = dir.join(format!("seq_{idx}.ffconcat"));
    let frame_dur = 1.0_f64 / fps.max(1.0);
    let mut body = String::from("ffconcat version 1.0\n");
    for f in frames {
        let escaped = f.to_string_lossy().replace('\'', "'\\''");
        body.push_str(&format!("file '{escaped}'\nduration {frame_dur:.6}\n"));
    }
    if let Some(last) = frames.last() {
        let escaped = last.to_string_lossy().replace('\'', "'\\''");
        body.push_str(&format!("file '{escaped}'\n"));
    }
    fs::write(&list_path, body)?;
    Ok(list_path)
}

fn slice_sequence_frames<'a>(
    frames: &'a [PathBuf],
    fps: f64,
    src_in: f64,
    src_out: f64,
) -> &'a [PathBuf] {
    if frames.is_empty() {
        return &[];
    }
    let f = fps.max(1.0);
    let i0 = ((src_in.max(0.0) * f).floor() as usize).min(frames.len().saturating_sub(1));
    let i1 = ((src_out.max(src_in) * f).ceil() as usize).clamp(i0 + 1, frames.len());
    &frames[i0..i1]
}

fn sequence_has_exr(frames: &[PathBuf]) -> bool {
    frames.iter().any(|p| {
        p.extension()
            .and_then(|e| e.to_str())
            .map(|e| e.eq_ignore_ascii_case("exr"))
            .unwrap_or(false)
    })
}

/// Build the single-pass FFmpeg `filter_complex` command for joining clips on the strip
/// without intermediate double-encoded temp MP4 files for video inputs.
/// ImageSequence inputs are prepared via `ffconcat` (or native displayWindow/OCIO pipe for EXR)
/// inside `temp_dir` when provided.
pub fn build_single_pass_join_args(
    state: &QuickEditState,
    opts: &EditExportOptions,
) -> Result<(Vec<String>, f64)> {
    build_single_pass_join_args_with_temp(state, opts, None, &AtomicBool::new(false))
}

fn build_single_pass_join_args_with_temp(
    state: &QuickEditState,
    opts: &EditExportOptions,
    temp_dir: Option<&Path>,
    cancel: &AtomicBool,
) -> Result<(Vec<String>, f64)> {
    if state.clips.is_empty() {
        return Err(anyhow!("Timeline has no clips to export"));
    }

    let export_limit = state.export_duration();
    let target_w = state.clips[0].width.max(2) & !1;
    let target_h = state.clips[0].height.max(2) & !1;
    let target_fps = state.fps.max(1.0);

    struct Seg<'a> {
        clip: &'a ClipItem,
        src_in: f64,
        src_out: f64,
        /// Optional pre-prepared input (video path or ffconcat path) and whether trim is already applied.
        prepared_input: Option<(Vec<String>, bool)>,
    }

    let mut segs: Vec<Seg<'_>> = Vec::new();
    let mut acc: f64 = 0.0;
    for clip in &state.clips {
        if acc >= export_limit - 1e-4 {
            break;
        }
        if let MediaSource::ImageSequence { frames, .. } = &clip.source {
            if frames.is_empty() {
                continue;
            }
        }
        let dur = clip.duration();
        let take = dur.min(export_limit - acc);
        if take < 0.02 {
            break;
        }
        segs.push(Seg {
            clip,
            src_in: clip.source_in,
            src_out: clip.source_in + take,
            prepared_input: None,
        });
        acc += take;
    }
    if segs.is_empty() {
        return Err(anyhow!("Export duration is zero"));
    }

    // Prepare ImageSequence segments cleanly so FFmpeg receives every frame (not just frame 0)
    // and EXR sequences get strict displayWindow normalization + OCIO display transform.
    for (idx, seg) in segs.iter_mut().enumerate() {
        if let MediaSource::ImageSequence { frames, fps, .. } = &seg.clip.source {
            let sliced = slice_sequence_frames(frames, *fps, seg.src_in, seg.src_out);
            if sliced.is_empty() {
                continue;
            }
            if let Some(tdir) = temp_dir {
                if sequence_has_exr(sliced) {
                    let mut seq_set = ImageConversionSettings::default();
                    seq_set.output_mode = ImageOutputMode::SequenceToMp4;
                    seq_set.output_dir = tdir.to_string_lossy().to_string();
                    seq_set.sequence_video_fps = fps.max(1.0);
                    seq_set.sequence_video_codec = "H.264 (libx264)".into();
                    seq_set.sequence_video_preset = "ultrafast".into();
                    seq_set.sequence_video_crf = 12;
                    seq_set.output_colorspace = "sRGB - Display".into();
                    seq_set.collision_policy = CollisionPolicy::Overwrite;
                    seq_set.ffmpeg_path = opts.ffmpeg_path.clone();
                    if let Some(spec) = &opts.ocio_spec {
                        seq_set.ocio_profile = OcioProfile::Custom;
                        seq_set.ocio_config_path = spec.clone();
                    }
                    let ocio = load_export_ocio(opts);
                    let cancel_arc = Arc::new(AtomicBool::new(cancel.load(Ordering::Relaxed)));
                    let conv = convert_sequence_to_video(
                        &format!("exr_seg_{idx}"),
                        sliced,
                        &seq_set,
                        ocio.as_ref(),
                        cancel_arc,
                        |_, _| {},
                    );
                    if !conv.success {
                        return Err(anyhow!(
                            "Failed to prepare EXR sequence clip '{}': {}",
                            seg.clip.name,
                            conv.error.unwrap_or_else(|| "Unknown error".into())
                        ));
                    }
                    if let Some(seg_mp4) = conv.output_path {
                        seg.prepared_input = Some((
                            vec!["-i".into(), seg_mp4.to_string_lossy().to_string()],
                            true,
                        ));
                    }
                } else {
                    let list_path = write_ffconcat_list(tdir, idx, sliced, *fps)?;
                    seg.prepared_input = Some((
                        vec![
                            "-f".into(),
                            "concat".into(),
                            "-safe".into(),
                            "0".into(),
                            "-i".into(),
                            list_path.to_string_lossy().to_string(),
                        ],
                        true,
                    ));
                }
            }
        }
    }

    let any_audio = segs.iter().any(|s| s.clip.has_audio);
    let mut args = vec!["-y".to_string()];

    // Add inputs
    for seg in &segs {
        if let Some((ref prep_args, _)) = seg.prepared_input {
            args.extend(prep_args.iter().cloned());
            continue;
        }
        match &seg.clip.source {
            MediaSource::Video(p) => {
                args.push("-i".into());
                args.push(p.to_string_lossy().to_string());
            }
            MediaSource::ImageSequence { frames, fps, .. } => {
                if let Some(first) = frames.first() {
                    args.extend([
                        "-framerate".into(),
                        format!("{}", fps.max(1.0)),
                        "-i".into(),
                        first.to_string_lossy().to_string(),
                    ]);
                }
            }
        }
    }

    let mut fc_parts = Vec::new();
    let mut concat_inputs = String::new();

    for (i, seg) in segs.iter().enumerate() {
        let dur = (seg.src_out - seg.src_in).max(0.02);
        let already_trimmed = seg
            .prepared_input
            .as_ref()
            .map(|(_, trimmed)| *trimmed)
            .unwrap_or(false);
        if already_trimmed {
            fc_parts.push(format!(
                "[{i}:v]setpts=PTS-STARTPTS,fps={target_fps:.4},scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p[v{i}]"
            ));
        } else {
            fc_parts.push(format!(
                "[{i}:v]trim=start={:.6}:end={:.6},setpts=PTS-STARTPTS,fps={target_fps:.4},scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p[v{i}]",
                seg.src_in, seg.src_out
            ));
        }
        if any_audio {
            if seg.clip.has_audio {
                fc_parts.push(format!(
                    "[{i}:a]atrim=start={:.6}:end={:.6},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo[a{i}]",
                    seg.src_in, seg.src_out
                ));
            } else {
                fc_parts.push(format!(
                    "anullsrc=channel_layout=stereo:sample_rate=48000,atrim=duration={dur:.6},asetpts=PTS-STARTPTS[a{i}]"
                ));
            }
            concat_inputs.push_str(&format!("[v{i}][a{i}]"));
        } else {
            concat_inputs.push_str(&format!("[v{i}]"));
        }
    }

    let n = segs.len();
    if any_audio {
        fc_parts.push(format!("{concat_inputs}concat=n={n}:v=1:a=1[vout][aout]"));
    } else {
        fc_parts.push(format!("{concat_inputs}concat=n={n}:v=1:a=0[vout]"));
    }

    args.extend(["-filter_complex".into(), fc_parts.join(";")]);
    args.extend(["-map".into(), "[vout]".into()]);
    if any_audio {
        args.extend(["-map".into(), "[aout]".into()]);
    }

    let codec = if opts.codec.contains("265") {
        "libx265"
    } else {
        "libx264"
    };
    args.extend([
        "-c:v".into(),
        codec.into(),
        "-preset".into(),
        opts.preset.clone(),
        "-crf".into(),
        opts.crf.to_string(),
        "-pix_fmt".into(),
        "yuv420p".into(),
        "-movflags".into(),
        "+faststart".into(),
    ]);
    if codec == "libx265" {
        args.extend(["-tag:v".into(), "hvc1".into()]);
    }
    if any_audio {
        args.extend(["-c:a".into(), "aac".into(), "-b:a".into(), "192k".into()]);
    }
    args.push(opts.output_path.to_string_lossy().to_string());

    Ok((args, acc))
}

pub fn export_joined_video(
    state: &QuickEditState,
    opts: &EditExportOptions,
    cancel: &AtomicBool,
    mut on_progress: impl FnMut(f32, String),
) -> ConversionResult {
    let start = Instant::now();
    if let Some(parent) = opts.output_path.parent() {
        if let Err(e) = fs::create_dir_all(parent) {
            return ConversionResult::err(format!("Could not create output folder: {e}"), 0.0);
        }
    }
    let has_seq = state
        .clips
        .iter()
        .any(|c| matches!(c.source, MediaSource::ImageSequence { .. }));
    let temp_dir = if has_seq {
        match tempfile::tempdir() {
            Ok(d) => Some(d),
            Err(e) => return ConversionResult::err(format!("Temp dir error: {e}"), 0.0),
        }
    } else {
        None
    };

    on_progress(0.0, "Preparing joined edit...".into());
    let (args, total_dur) = match build_single_pass_join_args_with_temp(
        state,
        opts,
        temp_dir.as_ref().map(|d| d.path()),
        cancel,
    ) {
        Ok(v) => v,
        Err(e) => return ConversionResult::err(format!("{e}"), start.elapsed().as_secs_f64()),
    };
    on_progress(5.0, "Exporting joined edit (single-pass)...".into());
    match run_ffmpeg_with_progress(&opts.ffmpeg_path, &args, total_dur, cancel, &mut on_progress) {
        Ok(elapsed) => {
            on_progress(100.0, format!("Complete! Time: {}", format_elapsed(elapsed)));
            ConversionResult::ok(opts.output_path.clone(), elapsed)
        }
        Err(_) if cancel.load(Ordering::Relaxed) => {
            let _ = fs::remove_file(&opts.output_path);
            ConversionResult::cancelled(start.elapsed().as_secs_f64())
        }
        Err(e) => ConversionResult::err(format!("{e}"), start.elapsed().as_secs_f64()),
    }
}

/// Export one individual trimmed clip / shot to MP4 (or image sequence if configured).
/// Supports both `MediaSource::Video` and `MediaSource::ImageSequence` clips.
pub fn export_single_shot(
    clip: &ClipItem,
    output_dir: &Path,
    opts: &EditExportOptions,
    cancel: &AtomicBool,
    mut on_progress: impl FnMut(f32, String),
) -> ConversionResult {
    let start = Instant::now();
    if let Err(e) = fs::create_dir_all(output_dir) {
        return ConversionResult::err(format!("Could not create output folder: {e}"), 0.0);
    }

    let safe_name = sanitize_shot_name(&clip.name);
    let start_num = opts.first_frame_number.max(1);

    if let MediaSource::ImageSequence { frames, fps, .. } = &clip.source {
        let sliced = slice_sequence_frames(frames, *fps, clip.source_in, clip.source_out);
        if sliced.is_empty() {
            return ConversionResult::err("Image sequence clip has no frames in range", 0.0);
        }
        let ocio = load_export_ocio(opts);
        if let Some(seq_fmt) = opts.shot_sequence_format {
            let shot_dir = output_dir.join(&safe_name);
            if let Err(e) = fs::create_dir_all(&shot_dir) {
                return ConversionResult::err(format!("Could not create shot folder: {e}"), 0.0);
            }
            let mut img_set = ImageConversionSettings::default();
            img_set.output_mode = ImageOutputMode::ImageFiles;
            img_set.format = seq_fmt;
            img_set.bit_depth = match seq_fmt {
                ImageFormat::Exr => BitDepth::F16,
                ImageFormat::Jpeg => BitDepth::U8,
                ImageFormat::Png | ImageFormat::Tiff => BitDepth::U16,
            };
            img_set.exr_compression = opts.exr_compression;
            img_set.output_colorspace = if seq_fmt == ImageFormat::Exr {
                opts.target_colorspace.clone()
            } else {
                "sRGB - Display".into()
            };
            img_set.output_dir = shot_dir.to_string_lossy().to_string();
            img_set.collision_policy = CollisionPolicy::Overwrite;
            if let Some(spec) = &opts.ocio_spec {
                img_set.ocio_profile = OcioProfile::Custom;
                img_set.ocio_config_path = spec.clone();
            }

            let total = sliced.len().max(1);
            for (i, frame_path) in sliced.iter().enumerate() {
                if cancel.load(Ordering::Relaxed) {
                    return ConversionResult::cancelled(start.elapsed().as_secs_f64());
                }
                let res = convert_image_file(frame_path, &img_set, ocio.as_ref(), cancel, |_, _| {});
                if !res.success {
                    return res;
                }
                if let Some(written) = res.output_path {
                    let target = shot_dir.join(format!(
                        "{safe_name}.{:04}.{}",
                        start_num.saturating_add(i as u32),
                        seq_fmt.ext()
                    ));
                    if written != target {
                        let _ = fs::remove_file(&target);
                        if let Err(e) = fs::rename(&written, &target) {
                            return ConversionResult::err(
                                format!("Could not rename exported frame: {e}"),
                                start.elapsed().as_secs_f64(),
                            );
                        }
                    }
                }
                on_progress(
                    ((i + 1) as f32 / total as f32) * 100.0,
                    format!("Exporting {safe_name}: {}/{total}", i + 1),
                );
            }
            return ConversionResult::ok(shot_dir, start.elapsed().as_secs_f64());
        } else {
            let mut seq_set = ImageConversionSettings::default();
            seq_set.output_mode = ImageOutputMode::SequenceToMp4;
            seq_set.output_dir = output_dir.to_string_lossy().to_string();
            seq_set.sequence_video_fps = fps.max(1.0);
            seq_set.sequence_video_codec = opts.codec.clone();
            seq_set.sequence_video_preset = opts.preset.clone();
            seq_set.sequence_video_crf = opts.crf;
            seq_set.output_colorspace = "sRGB - Display".into();
            seq_set.collision_policy = CollisionPolicy::Overwrite;
            seq_set.ffmpeg_path = opts.ffmpeg_path.clone();
            if let Some(spec) = &opts.ocio_spec {
                seq_set.ocio_profile = OcioProfile::Custom;
                seq_set.ocio_config_path = spec.clone();
            }
            let cancel_arc = Arc::new(AtomicBool::new(cancel.load(Ordering::Relaxed)));
            let mut res = convert_sequence_to_video(
                &safe_name,
                sliced,
                &seq_set,
                ocio.as_ref(),
                cancel_arc,
                on_progress,
            );
            if res.success {
                if let Some(written) = res.output_path.clone() {
                    let target = output_dir.join(format!("{safe_name}.mp4"));
                    if written != target {
                        let _ = fs::remove_file(&target);
                        if fs::rename(&written, &target).is_ok() {
                            res.output_path = Some(target);
                        }
                    }
                }
            }
            return res;
        }
    }

    let MediaSource::Video(ref src_path) = clip.source else {
        unreachable!();
    };

    let dur = clip.duration();
    if let Some(seq_fmt) = opts.shot_sequence_format {
        let shot_dir = output_dir.join(&safe_name);
        if let Err(e) = fs::create_dir_all(&shot_dir) {
            return ConversionResult::err(format!("Could not create shot folder: {e}"), 0.0);
        }
        let pattern = shot_dir.join(format!("{safe_name}.%04d.{}", seq_fmt.ext()));
        if seq_fmt == ImageFormat::Exr {
            on_progress(
                0.0,
                format!(
                    "Exporting {safe_name} EXR sequence ({})...",
                    opts.exr_compression.label()
                ),
            );
            let exr_opts = NativeExrExtractOptions {
                ffmpeg_bin: &opts.ffmpeg_path,
                input_path: src_path,
                output_pattern: &pattern,
                start_time: clip.source_in,
                duration: dur,
                output_fps: clip.fps,
                start_number: start_num,
                max_frames: 0,
                width: clip.width,
                height: clip.height,
                vf: None,
                passthrough_fps: true,
                compression: opts.exr_compression,
                dwa_level: 45.0,
                target_colorspace: &opts.target_colorspace,
                ocio_spec: opts.ocio_spec.as_deref(),
            };
            return match extract_video_to_native_exr_sequence(&exr_opts, cancel, &mut on_progress) {
                Ok((_, elapsed)) => ConversionResult::ok(pattern, elapsed),
                Err(_) if cancel.load(Ordering::Relaxed) => {
                    ConversionResult::cancelled(start.elapsed().as_secs_f64())
                }
                Err(e) => ConversionResult::err(format!("{e}"), start.elapsed().as_secs_f64()),
            };
        }

        let mut args = vec!["-y".to_string()];
        if clip.source_in > 0.0 {
            args.extend(["-ss".into(), format!("{:.6}", clip.source_in)]);
        }
        args.extend([
            "-i".into(),
            src_path.to_string_lossy().to_string(),
            "-t".into(),
            format!("{dur:.6}"),
            "-start_number".into(),
            start_num.to_string(),
            "-an".into(),
        ]);
        match seq_fmt {
            ImageFormat::Jpeg => {
                args.extend(["-c:v".into(), "mjpeg".into(), "-q:v".into(), "2".into()]);
            }
            ImageFormat::Png => {
                args.extend(["-c:v".into(), "png".into()]);
            }
            ImageFormat::Tiff => {
                args.extend(["-c:v".into(), "tiff".into()]);
            }
            ImageFormat::Exr => unreachable!(),
        }
        args.push(pattern.to_string_lossy().to_string());
        on_progress(0.0, format!("Exporting {safe_name} sequence..."));
        return match run_ffmpeg_with_progress(&opts.ffmpeg_path, &args, dur, cancel, &mut on_progress)
        {
            Ok(elapsed) => ConversionResult::ok(pattern, elapsed),
            Err(_) if cancel.load(Ordering::Relaxed) => {
                ConversionResult::cancelled(start.elapsed().as_secs_f64())
            }
            Err(e) => ConversionResult::err(format!("{e}"), start.elapsed().as_secs_f64()),
        };
    }

    let out_file = output_dir.join(format!("{safe_name}.mp4"));
    let mut args = vec!["-y".to_string()];
    if clip.source_in > 0.0 {
        args.extend(["-ss".into(), format!("{:.6}", clip.source_in)]);
    }
    args.extend([
        "-i".into(),
        src_path.to_string_lossy().to_string(),
        "-t".into(),
        format!("{dur:.6}"),
    ]);
    if opts.lossless_cut_copy {
        args.extend(["-c".into(), "copy".into()]);
    } else {
        let codec = if opts.codec.contains("265") {
            "libx265"
        } else {
            "libx264"
        };
        args.extend([
            "-c:v".into(),
            codec.into(),
            "-preset".into(),
            opts.preset.clone(),
            "-crf".into(),
            opts.crf.to_string(),
            "-pix_fmt".into(),
            "yuv420p".into(),
            "-movflags".into(),
            "+faststart".into(),
        ]);
        if clip.has_audio {
            args.extend(["-c:a".into(), "aac".into(), "-b:a".into(), "192k".into()]);
        } else {
            args.push("-an".into());
        }
    }
    args.push(out_file.to_string_lossy().to_string());

    on_progress(0.0, format!("Cutting {safe_name}..."));
    match run_ffmpeg_with_progress(&opts.ffmpeg_path, &args, dur, cancel, &mut on_progress) {
        Ok(elapsed) => ConversionResult::ok(out_file, elapsed),
        Err(_) if cancel.load(Ordering::Relaxed) => {
            let _ = fs::remove_file(&out_file);
            ConversionResult::cancelled(start.elapsed().as_secs_f64())
        }
        Err(e) => ConversionResult::err(format!("{e}"), start.elapsed().as_secs_f64()),
    }
}
