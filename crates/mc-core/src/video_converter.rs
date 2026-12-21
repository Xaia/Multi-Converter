use std::io::{BufRead, BufReader, Read};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::Instant;

use anyhow::{anyhow, Result};
use mc_native::{write_exr, CpuProcessor, ExrCompression, ExrWriteOptions, OcioConfig};
use rayon::prelude::*;
use serde::{Deserialize, Serialize};

use crate::image_converter::{normalize_pad_color, resolve_named_resolution, ConversionResult};
use crate::process_utils::{configure_command, format_elapsed, resolve_file_collision, resolve_ffprobe_path};
use crate::sequence::render_sequence_filename_pattern;
use crate::settings::{
    ImageFormat, MetadataPolicy, ScalingMode, SequenceRangeMode, VideoConversionSettings,
    VideoOutputMode,
};

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct MediaInfo {
    pub duration: f64,
    pub width: u32,
    pub height: u32,
    pub fps: f64,
    pub has_audio: bool,
    pub video_codec: String,
    pub audio_codec: String,
}

fn parse_rate(rate: &str) -> f64 {
    let trimmed = rate.trim();
    if trimmed.is_empty() {
        return 0.0;
    }
    if let Some((num, den)) = trimmed.split_once('/') {
        let n = num.parse::<f64>().unwrap_or(0.0);
        let d = den.parse::<f64>().unwrap_or(0.0);
        if d > 0.0 {
            n / d
        } else {
            0.0
        }
    } else {
        trimmed.parse::<f64>().unwrap_or(0.0)
    }
}

pub fn probe_media(ffmpeg_path: &str, explicit_ffprobe: &str, input_path: &Path) -> Result<MediaInfo> {
    let ffprobe = resolve_ffprobe_path(ffmpeg_path, explicit_ffprobe);
    let mut cmd = Command::new(&ffprobe);
    configure_command(&mut cmd);
    cmd.args([
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
    ])
    .arg(input_path)
    .stdin(Stdio::null())
    .stdout(Stdio::piped())
    .stderr(Stdio::piped());

    let output = cmd
        .output()
        .map_err(|e| anyhow!("Failed to run ffprobe ({ffprobe}): {e}"))?;
    if !output.status.success() {
        return Err(anyhow!("ffprobe failed for {}", input_path.display()));
    }

    let val: serde_json::Value = serde_json::from_slice(&output.stdout)?;
    let mut info = MediaInfo::default();
    if let Some(dur_str) = val
        .get("format")
        .and_then(|f| f.get("duration"))
        .and_then(|d| d.as_str())
    {
        info.duration = dur_str.parse::<f64>().unwrap_or(0.0);
    }

    if let Some(streams) = val.get("streams").and_then(|s| s.as_array()) {
        for s in streams {
            let kind = s.get("codec_type").and_then(|k| k.as_str()).unwrap_or("");
            if kind == "video" && info.width == 0 {
                info.width = s.get("width").and_then(|w| w.as_u64()).unwrap_or(0) as u32;
                info.height = s.get("height").and_then(|h| h.as_u64()).unwrap_or(0) as u32;
                info.video_codec = s
                    .get("codec_name")
                    .and_then(|c| c.as_str())
                    .unwrap_or("")
                    .to_string();
                let avg = s
                    .get("avg_frame_rate")
                    .and_then(|r| r.as_str())
                    .map(parse_rate)
                    .unwrap_or(0.0);
                let rf = s
                    .get("r_frame_rate")
                    .and_then(|r| r.as_str())
                    .map(parse_rate)
                    .unwrap_or(0.0);
                info.fps = if avg > 0.0 { avg } else if rf > 0.0 { rf } else { 24.0 };
                if info.duration <= 0.0 {
                    if let Some(sd) = s.get("duration").and_then(|d| d.as_str()) {
                        info.duration = sd.parse::<f64>().unwrap_or(0.0);
                    }
                }
            } else if kind == "audio" {
                info.has_audio = true;
                if info.audio_codec.is_empty() {
                    info.audio_codec = s
                        .get("codec_name")
                        .and_then(|c| c.as_str())
                        .unwrap_or("")
                        .to_string();
                }
            }
        }
    }
    if info.fps <= 0.0 {
        info.fps = 24.0;
    }
    Ok(info)
}

#[derive(Debug, Clone)]
pub struct ClipWindow {
    pub start_time: f64,
    pub duration: f64,
    pub frame_count: u32,
    pub start_number: u32,
    pub output_fps: f64,
}

pub fn resolve_clip_window(settings: &VideoConversionSettings, info: &MediaInfo) -> Result<ClipWindow> {
    let output_fps = if settings.fps != "Original" {
        settings.fps.parse::<f64>().ok().filter(|v| *v > 0.0).unwrap_or(info.fps)
    } else if info.fps > 0.0 {
        info.fps
    } else {
        24.0
    };

    let start_number = settings.sequence_start_frame.max(1);

    match settings.sequence_range_mode {
        SequenceRangeMode::TimeRange => {
            let start_t = settings.sequence_start_time.max(0.0);
            let mut end_t = settings.sequence_end_time;
            if end_t <= start_t {
                return Err(anyhow!("Clip time range is invalid (End Time must be > Start Time)."));
            }
            if info.duration > 0.0 {
                end_t = end_t.min(info.duration);
            }
            let duration = (end_t - start_t).max(0.0);
            let frame_count = (duration * output_fps).round().max(1.0) as u32;
            Ok(ClipWindow {
                start_time: start_t,
                duration,
                frame_count,
                start_number,
                output_fps,
            })
        }
        SequenceRangeMode::FrameRange => {
            let r_start = settings.range_start_frame.max(1);
            let r_end = settings.range_end_frame;
            if r_end < r_start {
                return Err(anyhow!("Clip frame range is invalid (End Frame must be >= Start Frame)."));
            }
            let mut frame_count = r_end - r_start + 1;
            let start_t = ((r_start - 1) as f64 / output_fps).max(0.0);
            let mut duration = frame_count as f64 / output_fps;
            if info.duration > 0.0 {
                if start_t >= info.duration {
                    return Err(anyhow!(
                        "Start frame {r_start} ({start_t:.2}s) exceeds clip duration ({:.2}s).",
                        info.duration
                    ));
                }
                duration = duration.min((info.duration - start_t).max(0.0));
                frame_count = (duration * output_fps).round().max(1.0) as u32;
            }
            Ok(ClipWindow {
                start_time: start_t,
                duration,
                frame_count,
                start_number,
                output_fps,
            })
        }
        SequenceRangeMode::FullClip => {
            let duration = info.duration.max(0.0);
            let frame_count = if duration > 0.0 {
                (duration * output_fps).round().max(1.0) as u32
            } else {
                0
            };
            Ok(ClipWindow {
                start_time: 0.0,
                duration,
                frame_count,
                start_number,
                output_fps,
            })
        }
    }
}

fn codec_id(label: &str, hw_accel: &str) -> &'static str {
    match hw_accel {
        "NVIDIA NVENC" => match label {
            "H.265 (libx265)" => return "hevc_nvenc",
            "H.264 (libx264)" => return "h264_nvenc",
            _ => {}
        },
        "AMD AMF" => match label {
            "H.265 (libx265)" => return "hevc_amf",
            "H.264 (libx264)" => return "h264_amf",
            _ => {}
        },
        "Intel QSV" => match label {
            "H.265 (libx265)" => return "hevc_qsv",
            "H.264 (libx264)" => return "h264_qsv",
            _ => {}
        },
        "VAAPI" => match label {
            "H.265 (libx265)" => return "hevc_vaapi",
            "H.264 (libx264)" => return "h264_vaapi",
            _ => {}
        },
        _ => {}
    }
    match label {
        "H.265 (libx265)" => "libx265",
        "VP9" => "libvpx-vp9",
        "AV1 (libaom)" => "libaom-av1",
        "AV1 (SVT-AV1)" => "libsvtav1",
        _ => "libx264",
    }
}

fn build_video_scale_filter(width: u32, height: u32, mode: ScalingMode, pad_color: &str) -> String {
    match mode {
        ScalingMode::Stretch => format!("scale={width}:{height}"),
        ScalingMode::FillCrop => format!(
            "scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
        ),
        ScalingMode::NoUpscale => format!(
            "scale=w='min({width}\\,iw)':h='min({height}\\,ih)':force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={pad_color}"
        ),
        ScalingMode::Fit => format!(
            "scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={pad_color}"
        ),
    }
}

pub fn parse_ffmpeg_time_secs(line: &str) -> Option<f64> {
    let idx = line.find("time=")?;
    let rest = &line[idx + 5..];
    let token = rest.split_whitespace().next()?;
    let mut parts = token.split(':');
    let h = parts.next()?.parse::<f64>().ok()?;
    let m = parts.next()?.parse::<f64>().ok()?;
    let s = parts.next()?.parse::<f64>().ok()?;
    Some(h * 3600.0 + m * 60.0 + s)
}

pub fn run_ffmpeg_with_progress(
    ffmpeg_bin: &str,
    args: &[String],
    duration: f64,
    cancel: &AtomicBool,
    mut on_progress: impl FnMut(f32, String),
) -> Result<f64> {
    let start = Instant::now();
    if cancel.load(Ordering::Relaxed) {
        return Err(anyhow!("Cancelled by user"));
    }

    let mut cmd = Command::new(ffmpeg_bin);
    configure_command(&mut cmd);
    cmd.arg("-stats")
        .args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::piped());

    let mut child = cmd
        .spawn()
        .map_err(|e| anyhow!("Failed to launch FFmpeg ({ffmpeg_bin}): {e}"))?;
    let stderr = child.stderr.take().expect("piped stderr");
    let mut reader = BufReader::new(stderr);
    let mut tail_lines: Vec<String> = Vec::new();
    let mut buf = Vec::new();

    // FFmpeg -stats uses \r for live updates; split on \r or \n.
    loop {
        if cancel.load(Ordering::Relaxed) {
            let _ = child.kill();
            let _ = child.wait();
            return Err(anyhow!("Cancelled by user"));
        }
        buf.clear();
        let n = reader.read_until(b'\r', &mut buf).unwrap_or(0);
        if n == 0 {
            break;
        }
        let chunk = String::from_utf8_lossy(&buf);
        for line in chunk.split(['\r', '\n']) {
            let trimmed = line.trim();
            if trimmed.is_empty() {
                continue;
            }
            tail_lines.push(trimmed.to_string());
            if tail_lines.len() > 24 {
                tail_lines.remove(0);
            }
            if duration > 0.0 {
                if let Some(t) = parse_ffmpeg_time_secs(trimmed) {
                    let pct = ((t / duration) * 100.0).clamp(0.0, 99.5) as f32;
                    let elapsed = start.elapsed().as_secs_f64().max(0.001);
                    let speed = t / elapsed;
                    let status = if speed > 0.0 && t > 0.0 {
                        let eta = ((duration - t) / speed).max(0.0);
                        format!(
                            "Converting: {pct:.1}% | ETA: {} | Elapsed: {}",
                            format_elapsed(eta),
                            format_elapsed(elapsed)
                        )
                    } else {
                        format!("Converting: {pct:.1}%")
                    };
                    on_progress(pct, status);
                }
            }
        }
    }

    let status = child.wait()?;
    let elapsed = start.elapsed().as_secs_f64();
    if status.success() {
        Ok(elapsed)
    } else {
        let err_tail = tail_lines
            .iter()
            .rev()
            .take(8)
            .cloned()
            .collect::<Vec<_>>()
            .into_iter()
            .rev()
            .collect::<Vec<_>>()
            .join("\n");
        Err(anyhow!(if err_tail.is_empty() {
            "FFmpeg exited with non-zero status".to_string()
        } else {
            err_tail
        }))
    }
}

pub fn convert_video_file(
    input_path: &Path,
    settings: &VideoConversionSettings,
    cancel: &AtomicBool,
    mut on_progress: impl FnMut(f32, String),
) -> ConversionResult {
    let start = Instant::now();
    if cancel.load(Ordering::Relaxed) {
        return ConversionResult::cancelled(0.0);
    }

    let ffmpeg_bin = if settings.ffmpeg_path.trim().is_empty() {
        "ffmpeg"
    } else {
        settings.ffmpeg_path.trim()
    };

    let info = probe_media(ffmpeg_bin, &settings.ffprobe_path, input_path).unwrap_or_default();
    let clip = match resolve_clip_window(settings, &info) {
        Ok(c) => c,
        Err(e) => return ConversionResult::err(format!("{e}"), 0.0),
    };

    let output_dir = if settings.output_dir.trim().is_empty() {
        input_path
            .parent()
            .unwrap_or_else(|| Path::new("."))
            .to_path_buf()
    } else {
        PathBuf::from(settings.output_dir.trim())
    };
    if let Err(e) = std::fs::create_dir_all(&output_dir) {
        return ConversionResult::err(format!("Invalid output path: {e}"), 0.0);
    }

    let stem = input_path
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or("video");

    if settings.output_mode == VideoOutputMode::ImageSequence {
        return convert_video_to_sequence(
            input_path,
            &output_dir,
            stem,
            settings,
            &info,
            &clip,
            ffmpeg_bin,
            cancel,
            on_progress,
        );
    }

    let is_audio = settings.output_mode == VideoOutputMode::AudioOnlyMp3;
    let ext = if is_audio {
        "mp3"
    } else {
        match settings.container.as_str() {
            "WebM" => "webm",
            "MKV" => "mkv",
            "MOV" => "mov",
            "AVI" => "avi",
            _ => "mp4",
        }
    };
    let suffix = if settings.suffix.trim().is_empty() {
        if is_audio { "_audio" } else { "_converted" }
    } else {
        settings.suffix.trim()
    };
    let candidate = output_dir.join(format!("{stem}{suffix}.{ext}"));
    let (resolved, skip) = resolve_file_collision(&candidate, settings.collision_policy);
    if skip {
        return ConversionResult::skipped(candidate);
    }
    let Some(output_path) = resolved else {
        return ConversionResult::err("Failed to resolve output collision", 0.0);
    };

    let mut args = vec!["-y".to_string()];
    let selected_codec = if !is_audio {
        codec_id(&settings.codec, &settings.hw_accel)
    } else {
        ""
    };
    if selected_codec.contains("vaapi") {
        args.extend(["-vaapi_device".into(), "/dev/dri/renderD128".into()]);
    }
    if clip.start_time > 0.0 {
        args.push("-ss".into());
        args.push(format!("{:.6}", clip.start_time));
    }
    args.push("-i".into());
    args.push(input_path.to_string_lossy().to_string());
    if settings.sequence_range_mode != SequenceRangeMode::FullClip && clip.duration > 0.0 {
        args.push("-t".into());
        args.push(format!("{:.6}", clip.duration));
    }

    if is_audio {
        args.extend(["-vn".into(), "-c:a".into(), "libmp3lame".into()]);
        args.extend([
            "-b:a".into(),
            format!("{}k", settings.audio_bitrate_kbps.clamp(32, 1024)),
        ]);
        if settings.audio_sample_rate != "Original" {
            args.extend(["-ar".into(), settings.audio_sample_rate.clone()]);
        }
        if settings.audio_channels != "Original" {
            let digits: String = settings
                .audio_channels
                .split_whitespace()
                .next()
                .unwrap_or("")
                .chars()
                .filter(|c| c.is_ascii_digit())
                .collect();
            if !digits.is_empty() {
                args.extend(["-ac".into(), digits]);
            }
        }
        if settings.audio_loudnorm {
            args.extend(["-af".into(), "loudnorm=I=-16:TP=-1.5:LRA=11".into()]);
        }
    } else {
        let codec = codec_id(&settings.codec, &settings.hw_accel);
        let is_hw = codec.contains("nvenc")
            || codec.contains("amf")
            || codec.contains("qsv")
            || codec.contains("vaapi");
        args.extend(["-c:v".into(), codec.into()]);

        if codec.contains("nvenc") {
            if settings.quality_mode.contains("CRF") {
                args.extend(["-rc".into(), "vbr".into(), "-cq".into(), settings.crf.to_string()]);
            } else {
                args.extend(["-rc".into(), "cbr".into(), "-b:v".into(), format!("{}k", settings.bitrate_kbps)]);
            }
            let p = match settings.preset.as_str() {
                "ultrafast" => "p1",
                "superfast" => "p2",
                "veryfast" => "p3",
                "faster" => "p4",
                "slow" => "p6",
                "slower" | "veryslow" => "p7",
                _ => "p5",
            };
            args.extend(["-preset".into(), p.into(), "-tune".into(), "hq".into()]);
        } else if codec.contains("amf") {
            if settings.quality_mode.contains("CRF") {
                args.extend([
                    "-rc".into(), "vbr_latency".into(),
                    "-qp_i".into(), settings.crf.to_string(),
                    "-qp_p".into(), settings.crf.to_string(),
                ]);
            } else {
                args.extend(["-rc".into(), "cbr".into(), "-b:v".into(), format!("{}k", settings.bitrate_kbps)]);
            }
        } else if codec.contains("qsv") {
            if settings.quality_mode.contains("CRF") {
                args.extend(["-global_quality".into(), settings.crf.to_string()]);
            } else {
                args.extend(["-b:v".into(), format!("{}k", settings.bitrate_kbps)]);
            }
        } else if codec.contains("vaapi") {
            if settings.quality_mode.contains("CRF") {
                args.extend(["-qp".into(), settings.crf.to_string()]);
            } else {
                args.extend(["-b:v".into(), format!("{}k", settings.bitrate_kbps)]);
            }
        } else if settings.quality_mode.contains("CRF") {
            args.extend(["-crf".into(), settings.crf.to_string()]);
            if codec == "libvpx-vp9" {
                args.extend(["-b:v".into(), "0".into()]);
            }
        } else {
            args.extend(["-b:v".into(), format!("{}k", settings.bitrate_kbps)]);
        }

        if !is_hw {
            if matches!(codec, "libx264" | "libx265") {
                args.extend(["-preset".into(), settings.preset.clone(), "-threads".into(), "0".into()]);
            } else if codec == "libsvtav1" {
                let p = match settings.preset.as_str() {
                    "ultrafast" => "12",
                    "veryfast" => "10",
                    "fast" => "8",
                    "slow" => "4",
                    "veryslow" => "2",
                    _ => "6",
                };
                args.extend(["-preset".into(), p.into()]);
            } else if codec == "libvpx-vp9" {
                args.extend(["-row-mt".into(), "1".into(), "-threads".into(), "0".into()]);
            }
        }

        let mut vf_parts: Vec<String> = Vec::new();
        if let Some((w, h)) = resolve_named_resolution(
            &settings.resolution,
            settings.custom_width,
            settings.custom_height,
        ) {
            let pad_c = normalize_pad_color(&settings.pad_color);
            vf_parts.push(build_video_scale_filter(w, h, settings.scaling_mode, &pad_c));
        }
        if codec.contains("vaapi") {
            vf_parts.push("format=nv12,hwupload".to_string());
        }
        if !vf_parts.is_empty() {
            args.extend(["-vf".into(), vf_parts.join(",")]);
        }

        if settings.fps != "Original" {
            args.extend(["-r".into(), settings.fps.clone()]);
        }

        let audio_codec = match settings.audio_codec.as_str() {
            "AAC" => Some("aac"),
            "Opus" => Some("libopus"),
            "MP3" => Some("libmp3lame"),
            "Copy" => Some("copy"),
            _ => None,
        };
        if let Some(ac) = audio_codec {
            args.extend(["-c:a".into(), ac.into()]);
            if ac != "copy" {
                args.extend([
                    "-b:a".into(),
                    format!("{}k", settings.audio_bitrate_kbps.clamp(32, 1024)),
                ]);
                if settings.audio_sample_rate != "Original" {
                    args.extend(["-ar".into(), settings.audio_sample_rate.clone()]);
                }
                if settings.audio_channels != "Original" {
                    let digits: String = settings
                        .audio_channels
                        .split_whitespace()
                        .next()
                        .unwrap_or("")
                        .chars()
                        .filter(|c| c.is_ascii_digit())
                        .collect();
                    if !digits.is_empty() {
                        args.extend(["-ac".into(), digits]);
                    }
                }
                if settings.audio_loudnorm {
                    args.extend(["-af".into(), "loudnorm=I=-16:TP=-1.5:LRA=11".into()]);
                }
            }
        } else {
            args.push("-an".into());
        }
    }

    let use_two_pass = !is_audio
        && settings.quality_mode.eq_ignore_ascii_case("Two-Pass")
        && !args.iter().any(|a| {
            a.contains("nvenc") || a.contains("amf") || a.contains("qsv") || a.contains("vaapi")
        });

    if use_two_pass {
        let passlog_prefix = std::env::temp_dir().join(format!(
            "mc_2pass_{}_{}",
            std::process::id(),
            start.elapsed().as_nanos()
        ));
        let passlog_str = passlog_prefix.to_string_lossy().to_string();

        // Pass 1: video-only analysis to null sink
        let mut p1_args = Vec::with_capacity(args.len() + 6);
        let mut i = 0;
        while i < args.len() {
            if matches!(args[i].as_str(), "-c:a" | "-b:a" | "-ar" | "-ac" | "-af") {
                i += 2;
                continue;
            }
            if args[i] == "-an" {
                i += 1;
                continue;
            }
            p1_args.push(args[i].clone());
            i += 1;
        }
        let is_x265 = selected_codec == "libx265";
        if is_x265 {
            p1_args.extend([
                "-x265-params".into(),
                format!("pass=1:stats={passlog_str}.log"),
            ]);
        } else {
            p1_args.extend([
                "-pass".into(),
                "1".into(),
                "-passlogfile".into(),
                passlog_str.clone(),
            ]);
        }
        p1_args.extend([
            "-an".into(),
            "-f".into(),
            "null".into(),
            if cfg!(windows) { "NUL".into() } else { "/dev/null".into() },
        ]);

        on_progress(0.0, format!("Pass 1/2: {stem}"));
        let p1_res = run_ffmpeg_with_progress(
            ffmpeg_bin,
            &p1_args,
            clip.duration,
            cancel,
            |pct, msg| on_progress(pct * 0.5, format!("Pass 1/2 · {msg}")),
        );
        if let Err(e) = p1_res {
            cleanup_two_pass_logs(&passlog_prefix);
            if cancel.load(Ordering::Relaxed) {
                return ConversionResult::cancelled(start.elapsed().as_secs_f64());
            }
            return ConversionResult::err(format!("Pass 1 failed: {e}"), start.elapsed().as_secs_f64());
        }

        // Pass 2: final encode with audio & metadata
        if is_x265 {
            args.extend([
                "-x265-params".into(),
                format!("pass=2:stats={passlog_str}.log"),
            ]);
        } else {
            args.extend([
                "-pass".into(),
                "2".into(),
                "-passlogfile".into(),
                passlog_str,
            ]);
        }
        match settings.metadata_policy {
            MetadataPolicy::Strip => args.extend([
                "-map_metadata".into(),
                "-1".into(),
                "-map_chapters".into(),
                "-1".into(),
            ]),
            MetadataPolicy::Preserve => args.extend(["-map_metadata".into(), "0".into()]),
        }
        if ext == "mp4" {
            args.extend(["-movflags".into(), "+faststart".into()]);
        }
        args.push(output_path.to_string_lossy().to_string());

        on_progress(50.0, format!("Pass 2/2: {stem}"));
        let p2_res = run_ffmpeg_with_progress(
            ffmpeg_bin,
            &args,
            clip.duration,
            cancel,
            |pct, msg| on_progress(50.0 + pct * 0.5, format!("Pass 2/2 · {msg}")),
        );
        cleanup_two_pass_logs(&passlog_prefix);
        return match p2_res {
            Ok(_) => {
                let elapsed = start.elapsed().as_secs_f64();
                on_progress(100.0, format!("Complete! Time: {}", format_elapsed(elapsed)));
                ConversionResult::ok(output_path, elapsed)
            }
            Err(_) if cancel.load(Ordering::Relaxed) => {
                let _ = std::fs::remove_file(&output_path);
                ConversionResult::cancelled(start.elapsed().as_secs_f64())
            }
            Err(e) => ConversionResult::err(format!("Pass 2 failed: {e}"), start.elapsed().as_secs_f64()),
        };
    }

    match settings.metadata_policy {
        MetadataPolicy::Strip => args.extend(["-map_metadata".into(), "-1".into(), "-map_chapters".into(), "-1".into()]),
        MetadataPolicy::Preserve => args.extend(["-map_metadata".into(), "0".into()]),
    }

    if ext == "mp4" {
        args.extend(["-movflags".into(), "+faststart".into()]);
    }
    args.push(output_path.to_string_lossy().to_string());

    on_progress(0.0, format!("Starting conversion: {stem}"));
    match run_ffmpeg_with_progress(ffmpeg_bin, &args, clip.duration, cancel, &mut on_progress) {
        Ok(elapsed) => {
            on_progress(100.0, format!("Complete! Time: {}", format_elapsed(elapsed)));
            ConversionResult::ok(output_path, elapsed)
        }
        Err(_) if cancel.load(Ordering::Relaxed) => {
            let _ = std::fs::remove_file(&output_path);
            ConversionResult::cancelled(start.elapsed().as_secs_f64())
        }
        Err(e) => ConversionResult::err(format!("{e}"), start.elapsed().as_secs_f64()),
    }
}

fn cleanup_two_pass_logs(prefix: &Path) {
    if let (Some(parent), Some(stem)) = (prefix.parent(), prefix.file_name().and_then(|s| s.to_str())) {
        if let Ok(entries) = std::fs::read_dir(parent) {
            for e in entries.flatten() {
                if let Some(name) = e.file_name().to_str() {
                    if name.starts_with(stem) {
                        let _ = std::fs::remove_file(e.path());
                    }
                }
            }
        }
    }
}

fn format_sequence_frame_path(pattern: &Path, frame_number: u64) -> PathBuf {
    let raw = pattern.to_string_lossy();
    if let Some(pos) = raw.find('%') {
        let rest = &raw[pos + 1..];
        if let Some(d_idx) = rest.find('d') {
            let width_str = &rest[..d_idx];
            let width: usize = width_str.trim_start_matches('0').parse().unwrap_or(4);
            let formatted = format!("{frame_number:0width$}");
            let mut out = String::with_capacity(raw.len() + 8);
            out.push_str(&raw[..pos]);
            out.push_str(&formatted);
            out.push_str(&rest[d_idx + 1..]);
            return PathBuf::from(out);
        }
    }
    pattern.to_path_buf()
}

pub struct NativeExrExtractOptions<'a> {
    pub ffmpeg_bin: &'a str,
    pub input_path: &'a Path,
    pub output_pattern: &'a Path,
    pub start_time: f64,
    pub duration: f64,
    pub output_fps: f64,
    pub start_number: u32,
    pub max_frames: u32,
    pub width: u32,
    pub height: u32,
    pub vf: Option<String>,
    pub passthrough_fps: bool,
    pub compression: ExrCompression,
    pub dwa_level: f32,
    pub target_colorspace: &'a str,
    pub ocio_spec: Option<&'a str>,
}

/// Decode video frames via FFmpeg (`rawvideo rgb48le`) and encode EXR frames in parallel
/// using native OpenEXR (with true DWAA/DWAB/ZIP/PIZ/RLE/None support) and OpenColorIO.
pub fn extract_video_to_native_exr_sequence(
    opts: &NativeExrExtractOptions<'_>,
    cancel: &AtomicBool,
    mut on_progress: impl FnMut(f32, String),
) -> Result<(u64, f64)> {
    let start = Instant::now();
    if opts.width == 0 || opts.height == 0 {
        return Err(anyhow!("Could not determine video dimensions for EXR extraction"));
    }

    let clean_target = opts.target_colorspace.replace(" (No Conversion)", "");
    let need_ocio = !clean_target.is_empty()
        && !clean_target.starts_with("Raw")
        && clean_target != "sRGB - Texture"
        && clean_target != "sRGB Encoded Rec.709 (sRGB)";

    let processor: Option<Arc<CpuProcessor>> = if need_ocio {
        let cfg = match opts.ocio_spec {
            Some(spec) if !spec.trim().is_empty() => {
                OcioConfig::from_spec(spec.trim()).map_err(|e| anyhow!("{e}"))?
            }
            _ => OcioConfig::aces_2_0_cg()
                .or_else(|_| OcioConfig::bundled_default())
                .map_err(|e| anyhow!("{e}"))?,
        };
        let proc = cfg
            .processor("sRGB - Texture", &clean_target)
            .map_err(|e| anyhow!("{e}"))?;
        Some(Arc::new(proc))
    } else {
        None
    };

    let exr_opts = ExrWriteOptions {
        compression: opts.compression,
        half_float: true,
        dwa_level: if opts.dwa_level > 0.0 { opts.dwa_level } else { 45.0 },
        tile_size: 0,
        generate_mipmaps: false,
        colorspace: if clean_target.is_empty() || clean_target.starts_with("Raw") {
            None
        } else {
            Some(clean_target)
        },
    };

    let mut args = vec!["-y".to_string(), "-v".into(), "error".into()];
    if opts.start_time > 0.0 {
        args.extend(["-ss".into(), format!("{:.6}", opts.start_time)]);
    }
    args.extend(["-i".into(), opts.input_path.to_string_lossy().to_string()]);
    if opts.duration > 0.0 {
        args.extend(["-t".into(), format!("{:.6}", opts.duration)]);
    }
    if let Some(vf) = &opts.vf {
        if !vf.is_empty() {
            args.extend(["-vf".into(), vf.clone()]);
        }
    }
    if opts.passthrough_fps {
        args.extend(["-fps_mode".into(), "passthrough".into()]);
    }
    if opts.max_frames > 0 {
        args.extend(["-frames:v".into(), opts.max_frames.to_string()]);
    }
    args.extend([
        "-an".into(),
        "-f".into(),
        "rawvideo".into(),
        "-pix_fmt".into(),
        "rgb48le".into(),
        "pipe:1".into(),
    ]);

    let mut cmd = Command::new(opts.ffmpeg_bin);
    configure_command(&mut cmd);
    cmd.args(&args)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    let mut child = cmd
        .spawn()
        .map_err(|e| anyhow!("Failed to launch FFmpeg ({}): {e}", opts.ffmpeg_bin))?;
    let mut stdout = child.stdout.take().expect("piped stdout");
    let stderr = child.stderr.take().expect("piped stderr");
    let stderr_handle = std::thread::spawn(move || {
        let mut s = String::new();
        let _ = BufReader::new(stderr).read_to_string(&mut s);
        s
    });

    let frame_bytes = (opts.width as usize) * (opts.height as usize) * 3 * 2;
    let batch_size = rayon::current_num_threads().clamp(4, 16);
    let mut frames_written = 0u64;
    let est_total = if opts.max_frames > 0 {
        opts.max_frames as f32
    } else if opts.duration > 0.0 {
        let fps = if opts.output_fps > 0.0 { opts.output_fps } else { 24.0 };
        (opts.duration * fps).max(1.0) as f32
    } else {
        0.0
    };

    let flush_batch = |batch: Vec<(u64, Vec<u8>)>| -> Result<()> {
        batch.into_par_iter().try_for_each(|(frame_num, raw)| -> Result<()> {
            let mut pixels = Vec::with_capacity(raw.len() / 2);
            for chunk in raw.chunks_exact(2) {
                let u = u16::from_le_bytes([chunk[0], chunk[1]]);
                pixels.push(u as f32 / 65535.0);
            }
            if let Some(ref proc) = processor {
                proc.apply_interleaved(&mut pixels, 3)
                    .map_err(|e| anyhow!("{e}"))?;
            }
            let out_path = format_sequence_frame_path(opts.output_pattern, frame_num);
            write_exr(&out_path, opts.width, opts.height, 3, &pixels, &exr_opts)
                .map_err(|e| anyhow!("{e}"))?;
            Ok(())
        })
    };

    let mut batch: Vec<(u64, Vec<u8>)> = Vec::with_capacity(batch_size);
    let mut write_err: Option<anyhow::Error> = None;

    loop {
        if cancel.load(Ordering::Relaxed) {
            let _ = child.kill();
            let _ = child.wait();
            let _ = stderr_handle.join();
            return Err(anyhow!("Cancelled by user"));
        }

        let mut raw = vec![0u8; frame_bytes];
        let mut filled = 0usize;
        while filled < frame_bytes {
            match stdout.read(&mut raw[filled..]) {
                Ok(0) => break,
                Ok(n) => filled += n,
                Err(e) => {
                    write_err = Some(anyhow!("Error reading FFmpeg frame stream: {e}"));
                    break;
                }
            }
        }
        if write_err.is_some() || filled < frame_bytes {
            break;
        }

        let frame_num = opts.start_number as u64 + frames_written;
        frames_written += 1;
        batch.push((frame_num, raw));

        if batch.len() >= batch_size {
            let to_flush = std::mem::replace(&mut batch, Vec::with_capacity(batch_size));
            if let Err(e) = flush_batch(to_flush) {
                write_err = Some(e);
                let _ = child.kill();
                break;
            }
            let pct = if est_total > 0.0 {
                ((frames_written as f32 / est_total) * 100.0).min(99.0)
            } else {
                0.0
            };
            on_progress(
                pct,
                format!(
                    "Encoded {} EXR frames ({})",
                    frames_written,
                    opts.compression.label()
                ),
            );
        }
    }

    if write_err.is_none() && !batch.is_empty() {
        if let Err(e) = flush_batch(batch) {
            write_err = Some(e);
        }
    }

    let status = child.wait()?;
    let stderr_text = stderr_handle.join().unwrap_or_default();
    if let Some(e) = write_err {
        return Err(e);
    }
    if !status.success() {
        return Err(anyhow!(
            "FFmpeg decode failed: {}",
            stderr_text.trim()
        ));
    }
    if frames_written == 0 {
        return Err(anyhow!("No frames decoded from {}", opts.input_path.display()));
    }

    Ok((frames_written, start.elapsed().as_secs_f64()))
}

#[allow(clippy::too_many_arguments)]
fn convert_video_to_sequence(
    input_path: &Path,
    output_dir: &Path,
    stem: &str,
    settings: &VideoConversionSettings,
    info: &MediaInfo,
    clip: &ClipWindow,
    ffmpeg_bin: &str,
    cancel: &AtomicBool,
    mut on_progress: impl FnMut(f32, String),
) -> ConversionResult {
    let start = Instant::now();
    let ext = settings.sequence_format.ext();
    let suffix = if settings.suffix.trim().is_empty() {
        if settings.sequence_format == ImageFormat::Exr {
            "_acescg"
        } else {
            "_frames"
        }
    } else {
        settings.suffix.trim()
    };
    let prefix = format!("{stem}{suffix}");
    let pattern_name = match render_sequence_filename_pattern(
        &settings.sequence_filename_template,
        stem,
        suffix,
        &prefix,
        settings.sequence_frame_padding,
        ext,
    ) {
        Ok(p) => p,
        Err(e) => return ConversionResult::err(e, 0.0),
    };
    let output_pattern = output_dir.join(&pattern_name);

    let mut filters = Vec::new();
    let (out_w, out_h) = if let Some((w, h)) = resolve_named_resolution(
        &settings.resolution,
        settings.custom_width,
        settings.custom_height,
    ) {
        let pad_c = normalize_pad_color(&settings.pad_color);
        filters.push(build_video_scale_filter(w, h, settings.scaling_mode, &pad_c));
        (w, h)
    } else {
        (info.width, info.height)
    };
    let use_native_timing = settings.fps == "Original";
    if !use_native_timing {
        filters.push(format!("fps={}", settings.fps));
    }

    // Native OpenEXR + OpenColorIO path for EXR sequences (supports DWAA/DWAB/ZIP/PIZ/RLE/None)
    if settings.sequence_format == ImageFormat::Exr {
        on_progress(
            0.0,
            format!(
                "Extracting EXR sequence ({}): {stem}",
                settings.sequence_exr_compression.label()
            ),
        );
        let max_frames = if clip.frame_count > 0
            && settings.sequence_range_mode != SequenceRangeMode::FullClip
        {
            clip.frame_count
        } else {
            0
        };
        let dur = if settings.sequence_range_mode != SequenceRangeMode::FullClip {
            clip.duration
        } else {
            0.0
        };
        let ocio_spec = settings
            .ocio_profile
            .effective_spec(&settings.ocio_config_path);
        let exr_extract_opts = NativeExrExtractOptions {
            ffmpeg_bin,
            input_path,
            output_pattern: &output_pattern,
            start_time: clip.start_time,
            duration: dur,
            output_fps: clip.output_fps,
            start_number: clip.start_number,
            max_frames,
            width: out_w,
            height: out_h,
            vf: if filters.is_empty() {
                None
            } else {
                Some(filters.join(","))
            },
            passthrough_fps: use_native_timing,
            compression: settings.sequence_exr_compression,
            dwa_level: settings.sequence_exr_dwa_level,
            target_colorspace: &settings.sequence_colorspace,
            ocio_spec: ocio_spec.as_deref(),
        };
        return match extract_video_to_native_exr_sequence(&exr_extract_opts, cancel, &mut on_progress)
        {
            Ok((count, elapsed)) => {
                on_progress(
                    100.0,
                    format!("Complete! {count} EXR frames in {}", format_elapsed(elapsed)),
                );
                ConversionResult::ok(output_pattern, elapsed)
            }
            Err(_) if cancel.load(Ordering::Relaxed) => {
                ConversionResult::cancelled(start.elapsed().as_secs_f64())
            }
            Err(e) => ConversionResult::err(format!("{e}"), start.elapsed().as_secs_f64()),
        };
    }

    let mut args = vec!["-y".to_string()];
    if clip.start_time > 0.0 {
        args.extend(["-ss".into(), format!("{:.6}", clip.start_time)]);
    }
    args.extend(["-i".into(), input_path.to_string_lossy().to_string()]);
    if clip.duration > 0.0 && settings.sequence_range_mode != SequenceRangeMode::FullClip {
        args.extend(["-t".into(), format!("{:.6}", clip.duration)]);
    }
    if !filters.is_empty() {
        args.extend(["-vf".into(), filters.join(",")]);
    }

    let codec = match settings.sequence_format {
        ImageFormat::Jpeg => "mjpeg",
        ImageFormat::Png => "png",
        ImageFormat::Exr => "exr",
        ImageFormat::Tiff => "tiff",
    };

    args.extend([
        "-start_number".into(),
        clip.start_number.to_string(),
        "-an".into(),
        "-c:v".into(),
        codec.into(),
    ]);
    if use_native_timing {
        args.extend(["-fps_mode".into(), "passthrough".into()]);
    }
    if clip.frame_count > 0 && settings.sequence_range_mode != SequenceRangeMode::FullClip {
        args.extend(["-frames:v".into(), clip.frame_count.to_string()]);
    }

    if settings.sequence_format == ImageFormat::Jpeg {
        args.extend(["-q:v".into(), "2".into()]);
    }

    args.push(output_pattern.to_string_lossy().to_string());

    on_progress(0.0, format!("Extracting sequence: {stem}"));
    match run_ffmpeg_with_progress(ffmpeg_bin, &args, clip.duration, cancel, &mut on_progress) {
        Ok(elapsed) => {
            on_progress(100.0, format!("Complete! Time: {}", format_elapsed(elapsed)));
            ConversionResult::ok(output_pattern, elapsed)
        }
        Err(_) if cancel.load(Ordering::Relaxed) => {
            ConversionResult::cancelled(start.elapsed().as_secs_f64())
        }
        Err(e) => ConversionResult::err(format!("{e}"), start.elapsed().as_secs_f64()),
    }
}

pub fn detect_available_hw_encoders(ffmpeg_bin: &str) -> Vec<String> {
    let mut available = vec!["None (CPU)".to_string()];
    let mut cmd = Command::new(ffmpeg_bin);
    configure_command(&mut cmd);
    cmd.arg("-encoders")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    let Ok(out) = cmd.output() else {
        return available;
    };
    let text = String::from_utf8_lossy(&out.stdout);
    for (enc, label) in [
        ("h264_nvenc", "NVIDIA NVENC"),
        ("h264_amf", "AMD AMF"),
        ("h264_qsv", "Intel QSV"),
        ("h264_vaapi", "VAAPI"),
    ] {
        if text.contains(enc) {
            available.push(label.to_string());
        }
    }
    available
}

/// Grab a single RGBA8 preview frame from a video at `time_secs`, scaled to fit `max_w x max_h`.
pub fn grab_video_frame_rgba(
    ffmpeg_bin: &str,
    input_path: &Path,
    time_secs: f64,
    out_w: u32,
    out_h: u32,
) -> Result<(u32, u32, Vec<u8>)> {
    let w = (out_w.max(16)) & !1;
    let h = (out_h.max(16)) & !1;
    let vf = format!(
        "scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black"
    );
    let mut cmd = Command::new(ffmpeg_bin);
    configure_command(&mut cmd);
    cmd.args([
        "-v",
        "error",
        "-ss",
        &format!("{:.3}", time_secs.max(0.0)),
        "-i",
    ])
    .arg(input_path)
    .args([
        "-frames:v",
        "1",
        "-vf",
        &vf,
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgba",
        "pipe:1",
    ])
    .stdin(Stdio::null())
    .stdout(Stdio::piped())
    .stderr(Stdio::null());

    let out = cmd.output()?;
    let expected = (w as usize) * (h as usize) * 4;
    if !out.status.success() || out.stdout.len() < expected {
        return Err(anyhow!("Could not grab preview frame"));
    }
    Ok((w, h, out.stdout[..expected].to_vec()))
}

/// Extract evenly spaced filmstrip thumbnails (`thumb_w x thumb_h` RGBA8) and normalized audio peaks.
pub fn extract_video_filmstrip_and_waveform(
    ffmpeg_bin: &str,
    input_path: &Path,
    duration: f64,
    thumb_count: usize,
    thumb_w: u32,
    thumb_h: u32,
    waveform_bins: usize,
) -> (Vec<Vec<u8>>, Vec<f32>) {
    let dur = duration.max(0.1);
    let count = thumb_count.clamp(2, 24);
    let fps_expr = (count as f64 / dur).max(0.05);
    let vf = format!(
        "fps={fps_expr:.4},scale={thumb_w}:{thumb_h}:force_original_aspect_ratio=increase,crop={thumb_w}:{thumb_h}"
    );
    let mut thumbs = Vec::new();
    let mut cmd = Command::new(ffmpeg_bin);
    configure_command(&mut cmd);
    cmd.args(["-v", "error", "-i"])
        .arg(input_path)
        .args([
            "-vf",
            &vf,
            "-frames:v",
            &count.to_string(),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgba",
            "pipe:1",
        ])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    if let Ok(out) = cmd.output() {
        let frame_len = (thumb_w as usize) * (thumb_h as usize) * 4;
        if frame_len > 0 {
            for chunk in out.stdout.chunks_exact(frame_len).take(count) {
                thumbs.push(chunk.to_vec());
            }
        }
    }

    let mut peaks = Vec::new();
    let mut acmd = Command::new(ffmpeg_bin);
    configure_command(&mut acmd);
    acmd.args(["-v", "error", "-i"])
        .arg(input_path)
        .args([
            "-vn",
            "-ac",
            "1",
            "-ar",
            "8000",
            "-f",
            "f32le",
            "pipe:1",
        ])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    if let Ok(out) = acmd.output() {
        let samples: Vec<f32> = out
            .stdout
            .chunks_exact(4)
            .map(|b| f32::from_le_bytes([b[0], b[1], b[2], b[3]]).abs())
            .collect();
        if !samples.is_empty() && waveform_bins > 0 {
            let bins = waveform_bins.min(samples.len());
            let step = (samples.len() as f64 / bins as f64).max(1.0);
            peaks.reserve(bins);
            for b in 0..bins {
                let s0 = (b as f64 * step) as usize;
                let s1 = (((b + 1) as f64 * step) as usize).min(samples.len());
                let max_v = samples[s0..s1].iter().copied().fold(0.0f32, f32::max);
                peaks.push(max_v.clamp(0.0, 1.0));
            }
        }
    }
    (thumbs, peaks)
}
