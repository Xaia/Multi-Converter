use std::collections::{BTreeMap, HashMap, HashSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

use regex::Regex;

use crate::color_detection::detect_colorspace;
use crate::settings::{
    BitDepth, ColorDetectionSettings, ImageFormat, ImageOutputMode, SequenceGapPolicy,
    VideoOutputMode,
};

pub const IMAGE_EXTENSIONS: &[&str] = &["exr", "jpg", "jpeg", "png", "tif", "tiff"];
pub const VIDEO_EXTENSIONS: &[&str] = &["mp4", "mov", "avi", "mkv", "webm", "mxf", "m4v"];

pub fn is_image_path(path: &Path) -> bool {
    path.extension()
        .and_then(|e| e.to_str())
        .map(|e| IMAGE_EXTENSIONS.contains(&e.to_ascii_lowercase().as_str()))
        .unwrap_or(false)
}

pub fn is_video_path(path: &Path) -> bool {
    path.extension()
        .and_then(|e| e.to_str())
        .map(|e| VIDEO_EXTENSIONS.contains(&e.to_ascii_lowercase().as_str()))
        .unwrap_or(false)
}

fn trailing_digits_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"^(.*?)(\d+)$").unwrap())
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SequenceGroup {
    pub name: String,
    pub files: Vec<PathBuf>,
    pub first_frame: Option<String>,
    pub last_frame: Option<String>,
}

/// Group input image files into ordered sequence batches, auto-expanding sibling
/// frames when a single numbered frame is selected (ignoring directories).
pub fn group_image_sequences(files: &[PathBuf]) -> Vec<SequenceGroup> {
    #[derive(Hash, PartialEq, Eq)]
    struct Key {
        folder: PathBuf,
        prefix: String,
        ext: String,
        padding: Option<usize>,
    }

    let mut groups: HashMap<Key, HashSet<PathBuf>> = HashMap::new();
    for path in files {
        if !is_image_path(path) {
            continue;
        }
        let folder = path.parent().unwrap_or_else(|| Path::new(".")).to_path_buf();
        let stem = path.file_stem().and_then(|s| s.to_str()).unwrap_or("");
        let ext = path
            .extension()
            .and_then(|e| e.to_str())
            .unwrap_or("")
            .to_ascii_lowercase();

        let key = if let Some(caps) = trailing_digits_re().captures(stem) {
            Key {
                folder,
                prefix: caps[1].to_string(),
                ext,
                padding: Some(caps[2].len()),
            }
        } else {
            Key {
                folder,
                prefix: stem.to_string(),
                ext,
                padding: None,
            }
        };
        groups.entry(key).or_default().insert(path.clone());
    }

    let mut result = Vec::new();
    for (key, mut paths) in groups {
        if let Some(pad) = key.padding {
            if paths.len() == 1 {
                if let Ok(entries) = fs::read_dir(&key.folder) {
                    let pattern = format!(
                        "^{}(\\d{{{}}})\\.{}$",
                        regex::escape(&key.prefix),
                        pad,
                        regex::escape(&key.ext)
                    );
                    if let Ok(re) = Regex::new(&format!("(?i){pattern}")) {
                        for entry in entries.flatten() {
                            let p = entry.path();
                            if p.is_file() {
                                if let Some(fname) = p.file_name().and_then(|n| n.to_str()) {
                                    if re.is_match(fname) {
                                        paths.insert(p);
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        let mut ordered: Vec<PathBuf> = paths.into_iter().collect();
        ordered.sort_by(|a, b| {
            let sa = a.file_stem().and_then(|s| s.to_str()).unwrap_or("");
            let sb = b.file_stem().and_then(|s| s.to_str()).unwrap_or("");
            let ka = parse_sort_key(sa);
            let kb = parse_sort_key(sb);
            ka.cmp(&kb)
        });
        if ordered.is_empty() {
            continue;
        }

        let first_frame = ordered
            .first()
            .and_then(|p| p.file_stem()?.to_str())
            .and_then(|s| trailing_digits_re().captures(s))
            .map(|c| c[2].to_string());
        let last_frame = ordered
            .last()
            .and_then(|p| p.file_stem()?.to_str())
            .and_then(|s| trailing_digits_re().captures(s))
            .map(|c| c[2].to_string());

        let seq_name = if key.padding.is_some() {
            let trimmed = key.prefix.trim_end_matches(['.', '_', '-']);
            if trimmed.is_empty() {
                ordered[0]
                    .file_stem()
                    .and_then(|s| s.to_str())
                    .unwrap_or("sequence")
                    .to_string()
            } else {
                trimmed.to_string()
            }
        } else {
            ordered[0]
                .file_stem()
                .and_then(|s| s.to_str())
                .unwrap_or("image")
                .to_string()
        };

        result.push(SequenceGroup {
            name: seq_name,
            files: ordered,
            first_frame,
            last_frame,
        });
    }

    result.sort_by(|a, b| {
        a.files[0]
            .to_string_lossy()
            .to_ascii_lowercase()
            .cmp(&b.files[0].to_string_lossy().to_ascii_lowercase())
    });
    result
}

fn parse_sort_key(stem: &str) -> (String, u64, String) {
    if let Some(caps) = trailing_digits_re().captures(stem) {
        let base = caps[1].to_ascii_lowercase();
        let num = caps[2].parse::<u64>().unwrap_or(0);
        (base, num, stem.to_ascii_lowercase())
    } else {
        (stem.to_ascii_lowercase(), 0, stem.to_ascii_lowercase())
    }
}

pub fn expand_sequence_for_gaps(
    sequence_files: &[PathBuf],
    gap_policy: SequenceGapPolicy,
) -> Result<(Vec<PathBuf>, Vec<u64>), String> {
    let mut frame_map: BTreeMap<u64, PathBuf> = BTreeMap::new();
    for frame in sequence_files {
        let stem = frame.file_stem().and_then(|s| s.to_str()).unwrap_or("");
        let Some(caps) = trailing_digits_re().captures(stem) else {
            return Ok((sequence_files.to_vec(), Vec::new()));
        };
        let Ok(num) = caps[2].parse::<u64>() else {
            return Ok((sequence_files.to_vec(), Vec::new()));
        };
        frame_map.insert(num, frame.clone());
    }

    if frame_map.len() < 2 {
        return Ok((sequence_files.to_vec(), Vec::new()));
    }

    let start = *frame_map.keys().next().unwrap();
    let end = *frame_map.keys().next_back().unwrap();
    let missing: Vec<u64> = (start..=end).filter(|n| !frame_map.contains_key(n)).collect();
    if missing.is_empty() {
        return Ok((frame_map.into_values().collect(), Vec::new()));
    }

    match gap_policy {
        SequenceGapPolicy::Fail => Err(format!(
            "Sequence has missing frames and gap policy is Fail ({} missing).",
            missing.len()
        )),
        SequenceGapPolicy::Continue => Ok((frame_map.into_values().collect(), missing)),
        SequenceGapPolicy::HoldLast => {
            let mut expanded = Vec::with_capacity((end - start + 1) as usize);
            let mut last: Option<PathBuf> = None;
            for n in start..=end {
                if let Some(p) = frame_map.get(&n) {
                    last = Some(p.clone());
                    expanded.push(p.clone());
                } else if let Some(ref lp) = last {
                    expanded.push(lp.clone());
                }
            }
            Ok((expanded, missing))
        }
    }
}

pub fn clamp_padding(value: usize) -> usize {
    value.clamp(1, 8)
}

pub fn render_sequence_filename_pattern(
    template: &str,
    basename: &str,
    suffix: &str,
    prefix: &str,
    padding: usize,
    ext: &str,
) -> Result<String, String> {
    let token = format!("%0{}d", clamp_padding(padding));
    let raw = if template.trim().is_empty() {
        "{prefix}.{frame}"
    } else {
        template.trim()
    };
    let mut text = raw
        .replace("{basename}", basename)
        .replace("{suffix}", suffix)
        .replace("{prefix}", prefix)
        .replace("{frame}", &token)
        .replace("{ext}", ext);

    if !text.contains(&token) {
        if text.ends_with('.') {
            text.push_str(&token);
        } else if let Some((base, maybe_ext)) = text.rsplit_once('.') {
            if maybe_ext.eq_ignore_ascii_case(ext) {
                text = format!("{base}.{token}.{ext}");
            } else {
                text = format!("{text}.{token}");
            }
        } else {
            text = format!("{text}.{token}");
        }
    }

    let suffix_ext = format!(".{ext}");
    if !text.to_ascii_lowercase().ends_with(&suffix_ext.to_ascii_lowercase()) {
        text.push_str(&suffix_ext);
    }

    if text.contains('/') || text.contains('\\') {
        return Err("Sequence filename template cannot contain path separators".into());
    }
    Ok(text)
}

pub fn preview_sequence_filename(
    template: &str,
    basename: &str,
    suffix: &str,
    padding: usize,
    ext: &str,
    example_frame: u32,
) -> String {
    let prefix = format!("{basename}{suffix}");
    let pattern = render_sequence_filename_pattern(template, basename, suffix, &prefix, padding, ext)
        .unwrap_or_else(|_| format!("{prefix}.%04d.{ext}"));
    let pad = clamp_padding(padding);
    let frame_str = format!("{example_frame:0pad$}");
    let re = Regex::new(r"%0\d+d").unwrap();
    re.replace(&pattern, frame_str.as_str()).to_string()
}

/// Smart auto-workflow suggestion matching Python's `test_sequence_import.py`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum AutoWorkflow {
    NoChange,
    VideoTab {
        output_mode: VideoOutputMode,
    },
    ImageTab {
        output_mode: ImageOutputMode,
        format: ImageFormat,
        bit_depth: BitDepth,
        input_colorspace: String,
        output_colorspace: String,
    },
}

pub fn suggest_workflow_on_import(
    all_files: &[PathBuf],
    added_files: &[PathBuf],
    active_tab_is_edit: bool,
    had_files_before: bool,
    overrides: &HashMap<String, String>,
    detection_settings: &ColorDetectionSettings,
) -> AutoWorkflow {
    if active_tab_is_edit || all_files.is_empty() || added_files.is_empty() {
        return AutoWorkflow::NoChange;
    }

    let all_images = all_files.iter().all(|p| is_image_path(p));
    let all_videos = all_files.iter().all(|p| is_video_path(p));
    if !all_images && !all_videos {
        // Mixed media: do not guess.
        return AutoWorkflow::NoChange;
    }

    if all_videos {
        if !had_files_before {
            return AutoWorkflow::VideoTab {
                output_mode: VideoOutputMode::VideoFile,
            };
        }
        return AutoWorkflow::NoChange;
    }

    // All images
    let groups = group_image_sequences(all_files);
    let added_set: HashSet<&PathBuf> = added_files.iter().collect();
    let multi_frame_seq = groups.iter().any(|g| {
        g.files.len() > 1
            && g.first_frame.is_some()
            && g.files.iter().any(|f| added_set.contains(f))
    });

    if multi_frame_seq {
        if !had_files_before {
            return AutoWorkflow::ImageTab {
                output_mode: ImageOutputMode::SequenceToMp4,
                format: ImageFormat::Jpeg,
                bit_depth: BitDepth::U8,
                input_colorspace: "Auto-detect".into(),
                output_colorspace: "sRGB - Display".into(),
            };
        }
        return AutoWorkflow::NoChange;
    }

    // Stills only: only auto-configure on initial import so manual user choices persist.
    if had_files_before {
        return AutoWorkflow::NoChange;
    }

    let first = &all_files[0];
    let det = detect_colorspace(first, overrides, detection_settings, false);
    let is_exr = first
        .extension()
        .and_then(|e| e.to_str())
        .map(|e| e.eq_ignore_ascii_case("exr"))
        .unwrap_or(false);

    if det.colorspace == "Raw" {
        if is_exr {
            return AutoWorkflow::ImageTab {
                output_mode: ImageOutputMode::ImageFiles,
                format: ImageFormat::Exr,
                bit_depth: BitDepth::F16,
                input_colorspace: "Auto-detect".into(),
                output_colorspace: "Raw (No Conversion)".into(),
            };
        }
        return AutoWorkflow::ImageTab {
            output_mode: ImageOutputMode::ImageFiles,
            format: ImageFormat::Png,
            bit_depth: BitDepth::U8,
            input_colorspace: "Auto-detect".into(),
            output_colorspace: "Raw (No Conversion)".into(),
        };
    }

    if is_exr {
        return AutoWorkflow::ImageTab {
            output_mode: ImageOutputMode::ImageFiles,
            format: ImageFormat::Jpeg,
            bit_depth: BitDepth::U8,
            input_colorspace: "Auto-detect".into(),
            output_colorspace: "sRGB - Display".into(),
        };
    }

    // Photo / 8-bit still -> PNG sRGB - Texture without double-applying ACES view transform
    AutoWorkflow::ImageTab {
        output_mode: ImageOutputMode::ImageFiles,
        format: ImageFormat::Png,
        bit_depth: BitDepth::U8,
        input_colorspace: "Auto-detect".into(),
        output_colorspace: "sRGB - Texture".into(),
    }
}
