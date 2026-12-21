use std::fs;
use std::path::{Path, PathBuf};

use crate::process_utils::check_tool_version;
use crate::sequence::{expand_sequence_for_gaps, group_image_sequences, is_video_path};
use crate::settings::{
    ImageConversionSettings, ImageOutputMode, SequenceGapPolicy, SequenceRangeMode,
    VideoConversionSettings,
};

#[derive(Debug, Clone, Default)]
pub struct PreflightReport {
    pub errors: Vec<String>,
    pub warnings: Vec<String>,
}

impl PreflightReport {
    pub fn has_errors(&self) -> bool {
        !self.errors.is_empty()
    }

    pub fn has_warnings(&self) -> bool {
        !self.warnings.is_empty()
    }
}

fn check_output_dir(output_dir: &str, report: &mut PreflightReport) {
    let trimmed = output_dir.trim();
    if trimmed.is_empty() {
        return;
    }
    let p = Path::new(trimmed);
    if let Err(e) = fs::create_dir_all(p) {
        report.errors.push(format!(
            "Cannot create output directory '{}': {e}",
            p.display()
        ));
        return;
    }
    // Verify writability via temporary probe file
    let probe = p.join(format!(".mc_write_probe_{}", std::process::id()));
    match fs::write(&probe, b"ok") {
        Ok(()) => {
            let _ = fs::remove_file(&probe);
        }
        Err(e) => report.errors.push(format!(
            "Output directory '{}' is not writable: {e}",
            p.display()
        )),
    }
}

pub fn run_preflight_video(
    files: &[PathBuf],
    settings: &VideoConversionSettings,
) -> PreflightReport {
    let mut report = PreflightReport::default();
    if files.is_empty() {
        report.errors.push("No input files selected.".into());
        return report;
    }
    let ff = if settings.ffmpeg_path.trim().is_empty() {
        "ffmpeg"
    } else {
        settings.ffmpeg_path.trim()
    };
    if let Err(e) = check_tool_version(ff) {
        report.errors.push(format!(
            "FFmpeg executable '{ff}' is unavailable: {e}. Configure it in Settings."
        ));
    }
    check_output_dir(&settings.output_dir, &mut report);

    match settings.sequence_range_mode {
        SequenceRangeMode::TimeRange => {
            if settings.sequence_end_time <= settings.sequence_start_time {
                report.errors.push(format!(
                    "Invalid clip time range: End ({:.2}s) must be greater than Start ({:.2}s).",
                    settings.sequence_end_time, settings.sequence_start_time
                ));
            }
        }
        SequenceRangeMode::FrameRange => {
            if settings.sequence_end_frame < settings.sequence_start_frame {
                report.errors.push(format!(
                    "Invalid frame range: End ({}) must be >= Start ({}).",
                    settings.sequence_end_frame, settings.sequence_start_frame
                ));
            }
        }
        SequenceRangeMode::FullClip => {}
    }

    let non_videos = files.iter().filter(|p| !is_video_path(p)).count();
    if non_videos > 0 {
        report.warnings.push(format!(
            "{non_videos} selected file(s) are not standard video formats and may fail in FFmpeg."
        ));
    }

    report
}

pub fn run_preflight_image(
    files: &[PathBuf],
    settings: &ImageConversionSettings,
    ocio_available: bool,
) -> PreflightReport {
    let mut report = PreflightReport::default();
    if files.is_empty() {
        report.errors.push("No input files selected.".into());
        return report;
    }
    check_output_dir(&settings.output_dir, &mut report);

    let clean_out = settings.output_colorspace.replace(" (No Conversion)", "");
    if !ocio_available && !clean_out.starts_with("Raw") && settings.input_colorspace != clean_out {
        report.errors.push(
            "OpenColorIO config is not loaded. Select a valid .ocio config in Settings or use Raw output."
                .into(),
        );
    }

    if settings.output_mode == ImageOutputMode::SequenceToMp4 {
        let ff = if settings.ffmpeg_path.trim().is_empty() {
            "ffmpeg"
        } else {
            settings.ffmpeg_path.trim()
        };
        if let Err(e) = check_tool_version(ff) {
            report.errors.push(format!(
                "FFmpeg executable '{ff}' is required for Sequence → MP4: {e}."
            ));
        }

        for grp in group_image_sequences(files) {
            match expand_sequence_for_gaps(&grp.files, settings.sequence_gap_policy) {
                Ok((_, missing)) if !missing.is_empty() => {
                    let msg = format!(
                        "Sequence '{}' has {} missing frame(s) (policy: {}).",
                        grp.name,
                        missing.len(),
                        settings.sequence_gap_policy.label()
                    );
                    if settings.sequence_gap_policy == SequenceGapPolicy::Fail {
                        report.errors.push(msg);
                    } else {
                        report.warnings.push(msg);
                    }
                }
                Err(e) => report.errors.push(format!("Sequence '{}': {e}", grp.name)),
                _ => {}
            }
        }
    }

    report
}
