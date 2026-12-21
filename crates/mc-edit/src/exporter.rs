use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Instant;

use anyhow::{anyhow, Result};
use mc_core::image_converter::ConversionResult;
use mc_core::process_utils::format_elapsed;
use mc_core::settings::ImageFormat;
use mc_core::video_converter::{
    extract_video_to_native_exr_sequence, run_ffmpeg_with_progress, NativeExrExtractOptions,
};
use mc_native::ExrCompression;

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
        }
    }
}

/// Build the single-pass FFmpeg `filter_complex` command for joining clips on the strip
/// without intermediate double-encoded temp MP4 files.
pub fn build_single_pass_join_args(
    state: &QuickEditState,
    opts: &EditExportOptions,
) -> Result<(Vec<String>, f64)> {
    if state.clips.is_empty() {
        return Err(anyhow!("Timeline has no clips to export"));
    }

    let export_limit = state.export_duration();
    let target_w = state.clips[0].width.max(2) & !1;
    let target_h = state.clips[0].height.max(2) & !1;
    let target_fps = state.fps.max(1.0);

    // Collect effective segments clipped to `sequence_out`.
    struct Seg<'a> {
        clip: &'a ClipItem,
        src_in: f64,
        src_out: f64,
    }
    let mut segs = Vec::new();
    let mut acc = 0.0;
    for clip in &state.clips {
        if acc >= export_limit - 1e-4 {
            break;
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
        });
        acc += take;
    }
    if segs.is_empty() {
        return Err(anyhow!("Export duration is zero"));
    }

    let any_audio = segs.iter().any(|s| s.clip.has_audio);
    let mut args = vec!["-y".to_string()];

    // Add inputs
    for seg in &segs {
        match &seg.clip.source {
            MediaSource::Video(p) => {
                args.push("-i".into());
                args.push(p.to_string_lossy().to_string());
            }
            MediaSource::ImageSequence { frames, fps, .. } => {
                // Feed image sequence via concat demuxer or single frame if 1 file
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
        fc_parts.push(format!(
            "[{i}:v]trim=start={:.6}:end={:.6},setpts=PTS-STARTPTS,fps={:.4},scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p[v{i}]",
            seg.src_in, seg.src_out, target_fps
        ));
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
    let (args, total_dur) = match build_single_pass_join_args(state, opts) {
        Ok(v) => v,
        Err(e) => return ConversionResult::err(format!("{e}"), 0.0),
    };
    on_progress(0.0, "Exporting joined edit (single-pass)...".into());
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

    let MediaSource::Video(ref src_path) = clip.source else {
        return ConversionResult::err(
            "Individual shot export currently expects video clips; use Image tab for image sequences.",
            0.0,
        );
    };

    let dur = clip.duration();
    if let Some(seq_fmt) = opts.shot_sequence_format {
        let shot_dir = output_dir.join(&clip.name);
        if let Err(e) = fs::create_dir_all(&shot_dir) {
            return ConversionResult::err(format!("Could not create shot folder: {e}"), 0.0);
        }
        let pattern = shot_dir.join(format!("{}.%04d.{}", clip.name, seq_fmt.ext()));
        if seq_fmt == ImageFormat::Exr {
            on_progress(
                0.0,
                format!(
                    "Exporting {} EXR sequence ({})...",
                    clip.name,
                    opts.exr_compression.label()
                ),
            );
            let exr_opts = NativeExrExtractOptions {
                ffmpeg_bin: &opts.ffmpeg_path,
                input_path: src_path,
                output_pattern: &pattern,
                start_time: clip.source_in,
                duration: dur,
                start_number: 1001,
                max_frames: 0,
                width: clip.width,
                height: clip.height,
                vf: None,
                passthrough_fps: true,
                compression: opts.exr_compression,
                target_colorspace: "ACEScg",
                ocio_config_path: None,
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
            "1001".into(),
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
        on_progress(0.0, format!("Exporting {} sequence...", clip.name));
        return match run_ffmpeg_with_progress(&opts.ffmpeg_path, &args, dur, cancel, &mut on_progress) {
            Ok(elapsed) => ConversionResult::ok(pattern, elapsed),
            Err(_) if cancel.load(Ordering::Relaxed) => {
                ConversionResult::cancelled(start.elapsed().as_secs_f64())
            }
            Err(e) => ConversionResult::err(format!("{e}"), start.elapsed().as_secs_f64()),
        };
    }

    let out_file = output_dir.join(format!("{}.mp4", clip.name));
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

    on_progress(0.0, format!("Cutting {}...", clip.name));
    match run_ffmpeg_with_progress(&opts.ffmpeg_path, &args, dur, cancel, &mut on_progress) {
        Ok(elapsed) => ConversionResult::ok(out_file, elapsed),
        Err(_) if cancel.load(Ordering::Relaxed) => {
            let _ = fs::remove_file(&out_file);
            ConversionResult::cancelled(start.elapsed().as_secs_f64())
        }
        Err(e) => ConversionResult::err(format!("{e}"), start.elapsed().as_secs_f64()),
    }
}
