use std::collections::{HashMap, HashSet};
use std::path::Path;
use std::sync::OnceLock;

use regex::Regex;

use crate::settings::ColorDetectionSettings;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DetectionResult {
    pub colorspace: String,
    pub reason: String,
}

#[derive(Debug, Clone, Default)]
pub struct ImageHeaderHint {
    pub colorspace_attr: Option<String>,
    pub chromaticities: Option<[f32; 8]>,
    pub bit_depth: Option<u8>,
}

const COLOR_TEXTURE_KEYWORDS: &[&str] = &[
    "albedo", "basecolor", "base_colour", "diffuse", "diff", "color", "colour", "col",
    "albd", "alb", "albedo_color", "base", "bc", "tex", "texture", "color_map",
    "colour_map", "basecolor_map", "base_colour_map", "emissive", "emission", "emit",
    "albedo_map",
];

const DATA_TEXTURE_KEYWORDS: &[&str] = &[
    "normal", "nrm", "nrml", "rough", "roughness", "rgh", "gloss", "glossiness",
    "metal", "metallic", "metalness", "spec", "specular", "ao", "ambientocclusion",
    "occlusion", "height", "disp", "displacement", "bump", "opacity", "alpha", "mask",
    "cavity", "curvature", "curv", "anisotropy", "aniso", "thickness", "transmission",
    "sss", "subsurface", "ior", "smoothness", "opacity_map", "height_map",
];

const COLORSPACE_HINTS: &[(&str, &str)] = &[
    ("acescg_linear", "ACEScg"),
    ("acescgtex", "ACEScg"),
    ("acescg", "ACEScg"),
    ("aces2065_1_linear", "ACES2065-1"),
    ("aces2065-1", "ACES2065-1"),
    ("aces2065_1", "ACES2065-1"),
    ("aces2065", "ACES2065-1"),
    ("srgb_texture", "sRGB - Texture"),
    ("srgbtexture", "sRGB - Texture"),
    ("srgb_tex", "sRGB - Texture"),
    ("srgbtex", "sRGB - Texture"),
    ("srgb", "sRGB - Texture"),
    ("linear_srgb", "Linear Rec.709 (sRGB)"),
    ("lin_srgb", "Linear Rec.709 (sRGB)"),
    ("linsrgb", "Linear Rec.709 (sRGB)"),
    ("linear", "Linear Rec.709 (sRGB)"),
    ("lin", "Linear Rec.709 (sRGB)"),
    ("rec709", "Linear Rec.709 (sRGB)"),
    ("bt709", "Linear Rec.709 (sRGB)"),
    ("raw", "Raw"),
];

const DISPLAY_HINTS: &[&str] = &[
    "display", "view", "monitor", "screen", "srgbdisplay", "rec709display", "bt709display",
];

fn raw_data_regex() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(concat!(
            r"_depth|_disp|_displacement|_zdisp|_normal|_nrm|_norm|_n(?:[^a-z]|$)|_mask",
            r"|_rough|_metal|_gloss|_spec|_ao|_cavity|_bump|_height|_opacity",
            r"|_roughness|_r(?:[^a-z]|$)|_roughnes|_specularity|_specs|_metalness|_metalnes",
            r"|spcr|bmp|bump|hight|disp|rough|spec|norm|normal"
        ))
        .unwrap()
    })
}

fn normalize_alnum(text: &str) -> String {
    text.chars()
        .filter(|c| c.is_ascii_alphanumeric())
        .map(|c| c.to_ascii_lowercase())
        .collect()
}

fn tokenize(text: &str) -> Vec<String> {
    let mut tokens = Vec::new();
    let mut cur = String::new();
    for ch in text.chars() {
        if ch.is_ascii_alphanumeric() {
            cur.push(ch.to_ascii_lowercase());
        } else if !cur.is_empty() {
            tokens.push(std::mem::take(&mut cur));
        }
    }
    if !cur.is_empty() {
        tokens.push(cur);
    }
    tokens
}

pub fn parse_custom_suffix_map(value: &str) -> Vec<(String, String)> {
    let mut out = Vec::new();
    for part in value.split(',') {
        let part = part.trim();
        let pair = part.split_once('=').or_else(|| part.split_once(':'));
        if let Some((suffix, cs)) = pair {
            let s = suffix.trim().to_ascii_lowercase();
            let c = cs.trim().to_string();
            if !s.is_empty() && !c.is_empty() {
                out.push((s, c));
            }
        }
    }
    out
}

pub fn match_chromaticities(coords: [f32; 8]) -> Option<&'static str> {
    const KNOWN: &[(&str, [f32; 8])] = &[
        ("ACEScg", [0.713, 0.293, 0.165, 0.830, 0.128, 0.044, 0.32168, 0.33767]),
        ("ACES2065-1", [0.7347, 0.2653, 0.0, 1.0, 0.0001, -0.077, 0.32168, 0.33767]),
        ("Linear Rec.709 (sRGB)", [0.64, 0.33, 0.30, 0.60, 0.15, 0.06, 0.3127, 0.3290]),
    ];
    for &(cs, primaries) in KNOWN {
        if coords
            .iter()
            .zip(primaries.iter())
            .all(|(a, b)| (a - b).abs() <= 1e-4)
        {
            return Some(cs);
        }
    }
    None
}

pub fn probe_header_hint(path: &Path) -> ImageHeaderHint {
    let ext = path
        .extension()
        .and_then(|e| e.to_str())
        .map(|e| e.to_ascii_lowercase())
        .unwrap_or_default();

    if ext == "exr" {
        if let Ok(hdr) = mc_native::read_exr_header(path) {
            return ImageHeaderHint {
                colorspace_attr: hdr.colorspace,
                chromaticities: hdr.chromaticities,
                bit_depth: Some(hdr.bit_depth_hint),
            };
        }
        return ImageHeaderHint {
            bit_depth: Some(16),
            ..Default::default()
        };
    }

    if matches!(ext.as_str(), "png" | "jpg" | "jpeg" | "tif" | "tiff") {
        if let Ok(reader) = image::ImageReader::open(path) {
            if let Ok(dec) = reader.with_guessed_format() {
                if let Ok(color) = dec.into_decoder().map(|d| image::ImageDecoder::color_type(&d)) {
                    let bits = match color {
                        image::ColorType::L16 | image::ColorType::La16 | image::ColorType::Rgb16 | image::ColorType::Rgba16 => 16,
                        image::ColorType::Rgb32F | image::ColorType::Rgba32F => 32,
                        _ => 8,
                    };
                    return ImageHeaderHint {
                        bit_depth: Some(bits),
                        ..Default::default()
                    };
                }
            }
        }
    }

    ImageHeaderHint::default()
}

/// Full colorspace detection matching Python's `ImageConverter.detect_colorspace` + `ColorSpaceDetector`.
pub fn detect_colorspace_with_hint(
    path: &Path,
    overrides: &HashMap<String, String>,
    settings: &ColorDetectionSettings,
    is_video: bool,
    hint: Option<&ImageHeaderHint>,
) -> DetectionResult {
    let path_str = path.to_string_lossy();
    if let Some(ov) = overrides.get(path_str.as_ref()) {
        return DetectionResult {
            colorspace: ov.clone(),
            reason: "override".into(),
        };
    }

    let stem = path.file_stem().and_then(|s| s.to_str()).unwrap_or("");
    let name = path.file_name().and_then(|s| s.to_str()).unwrap_or("");
    let stem_lower = stem.to_ascii_lowercase();

    // Explicit filename convention takes precedence over EXR header hints and custom suffix maps.
    if !is_video && stem_lower.contains("acescg") {
        return DetectionResult {
            colorspace: "ACEScg".into(),
            reason: "acescg filename".into(),
        };
    }

    if !is_video {
        if let Some(h) = hint {
            if let Some(cs) = h.colorspace_attr.as_ref().filter(|s| !s.trim().is_empty()) {
                return DetectionResult {
                    colorspace: cs.clone(),
                    reason: "exr oiio:ColorSpace".into(),
                };
            }
            if let Some(coords) = h.chromaticities {
                if let Some(cs) = match_chromaticities(coords) {
                    return DetectionResult {
                        colorspace: cs.into(),
                        reason: "exr chromaticities".into(),
                    };
                }
            }
        }
    }

    let bit_depth = if is_video {
        None
    } else {
        hint.and_then(|h| h.bit_depth).or_else(|| {
            let ext = path
                .extension()
                .and_then(|e| e.to_str())
                .map(|e| e.to_ascii_lowercase())
                .unwrap_or_default();
            match ext.as_str() {
                "jpg" | "jpeg" | "png" => Some(8),
                "exr" => Some(16),
                _ => None,
            }
        })
    };

    if let Some(depth) = bit_depth {
        let map_str = match depth {
            8 => &settings.custom_suffix_map_8,
            16 => &settings.custom_suffix_map_16,
            32 => &settings.custom_suffix_map_32,
            _ => "",
        };
        for (suffix, cs) in parse_custom_suffix_map(map_str) {
            if stem_lower.ends_with(&suffix) {
                return DetectionResult {
                    colorspace: cs,
                    reason: format!("custom suffix {depth}-bit"),
                };
            }
        }
    }

    // Name-based hints
    let normalized = normalize_alnum(name);
    for &(hint_key, cs) in COLORSPACE_HINTS {
        let norm_hint = normalize_alnum(hint_key);
        if normalized.contains(&norm_hint) {
            if DISPLAY_HINTS.iter().any(|d| normalized.contains(d)) {
                return DetectionResult {
                    colorspace: "sRGB - Display".into(),
                    reason: "display name hint".into(),
                };
            }
            return DetectionResult {
                colorspace: cs.into(),
                reason: "name hint".into(),
            };
        }
    }
    if normalized.contains("display")
        && (normalized.contains("srgb")
            || normalized.contains("rec709")
            || normalized.contains("bt709"))
    {
        return DetectionResult {
            colorspace: "sRGB - Display".into(),
            reason: "explicit display hint".into(),
        };
    }

    // User-defined substring patterns
    let pattern_check = |key: &str, default_pat: &str| -> bool {
        let mut pats: Vec<&str> = Vec::new();
        if let Some(p) = settings.patterns.get(key) {
            if !p.is_empty() {
                pats.push(p.as_str());
            }
        } else {
            pats.push(default_pat);
        }
        if let Some(extras) = settings.custom_patterns.get(key) {
            for e in extras {
                if !e.is_empty() {
                    pats.push(e.as_str());
                }
            }
        }
        pats.iter().any(|p| stem_lower.contains(&p.to_ascii_lowercase()))
    };

    if pattern_check("acescg", "_acescg") {
        return DetectionResult { colorspace: "ACEScg".into(), reason: "acescg substring".into() };
    }
    if pattern_check("raw", "_raw") {
        return DetectionResult { colorspace: "Raw".into(), reason: "raw substring".into() };
    }
    if pattern_check("srgb_texture", "_srgb_texture") {
        return DetectionResult { colorspace: "sRGB - Texture".into(), reason: "srgb texture substring".into() };
    }
    if pattern_check("lin_srgb", "_lin_srgb") {
        return DetectionResult { colorspace: "Linear Rec.709 (sRGB)".into(), reason: "lin_srgb substring".into() };
    }

    if is_video {
        return DetectionResult {
            colorspace: "sRGB - Display".into(),
            reason: "default video".into(),
        };
    }

    let tokens: HashSet<String> = tokenize(stem).into_iter().collect();
    let is_color = COLOR_TEXTURE_KEYWORDS.iter().any(|k| tokens.contains(*k));
    let is_data = DATA_TEXTURE_KEYWORDS.iter().any(|k| tokens.contains(*k));

    if is_color && !is_data {
        if bit_depth == Some(8) {
            return DetectionResult { colorspace: "sRGB - Texture".into(), reason: "color texture 8-bit".into() };
        }
        if matches!(bit_depth, Some(16) | Some(32)) {
            return DetectionResult { colorspace: "Linear Rec.709 (sRGB)".into(), reason: "color texture linear".into() };
        }
    }
    if is_data && !is_color {
        return DetectionResult { colorspace: "Raw".into(), reason: "data texture".into() };
    }

    if raw_data_regex().is_match(&stem_lower) {
        return DetectionResult { colorspace: "Raw".into(), reason: "raw data regex".into() };
    }

    if stem_lower.contains("aces2065") {
        return DetectionResult { colorspace: "ACES2065-1".into(), reason: "aces2065 suffix".into() };
    }

    let ext = path
        .extension()
        .and_then(|e| e.to_str())
        .map(|e| e.to_ascii_lowercase())
        .unwrap_or_default();
    match ext.as_str() {
        "jpg" | "jpeg" | "png" | "tif" | "tiff" => {
            if matches!(bit_depth, Some(16) | Some(32)) {
                DetectionResult { colorspace: "Linear Rec.709 (sRGB)".into(), reason: "linear image".into() }
            } else {
                DetectionResult { colorspace: "sRGB - Texture".into(), reason: "default texture".into() }
            }
        }
        "exr" => DetectionResult {
            colorspace: "Linear Rec.709 (sRGB)".into(),
            reason: "default exr".into(),
        },
        _ => DetectionResult {
            colorspace: "Unknown".into(),
            reason: "fallback".into(),
        },
    }
}

pub fn detect_colorspace(
    path: &Path,
    overrides: &HashMap<String, String>,
    settings: &ColorDetectionSettings,
    is_video: bool,
) -> DetectionResult {
    let hint = if is_video {
        None
    } else {
        Some(probe_header_hint(path))
    };
    detect_colorspace_with_hint(path, overrides, settings, is_video, hint.as_ref())
}

pub fn colorspace_badge_rgb(colorspace: &str) -> [u8; 3] {
    match colorspace {
        "ACEScg" => [74, 158, 255],
        "ACES2065-1" => [139, 92, 246],
        "sRGB - Texture" => [245, 158, 11],
        "Linear Rec.709 (sRGB)" => [16, 185, 129],
        "sRGB - Display" => [236, 72, 153],
        "Raw" | "Raw (No Conversion)" => [156, 163, 175],
        _ => [107, 114, 128],
    }
}
