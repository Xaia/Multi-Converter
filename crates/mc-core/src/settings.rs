use std::collections::HashMap;
use std::fs;
use std::path::PathBuf;

use mc_native::{ExrCompression, OcioConfig, OcioError, ACES_2_0_CG_URI, ACES_2_0_STUDIO_URI};
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum OcioProfile {
    #[serde(rename = "ACES 2.0 CG")]
    Aces20Cg,
    #[serde(rename = "ACES 2.0 Studio")]
    Aces20Studio,
    #[serde(rename = "ACES 1.3 (Bundled)")]
    Aces13Bundled,
    #[serde(rename = "Custom")]
    Custom,
}

impl Default for OcioProfile {
    fn default() -> Self {
        Self::Aces20Cg
    }
}

impl OcioProfile {
    pub const ALL: &'static [Self] = &[
        Self::Aces20Cg,
        Self::Aces20Studio,
        Self::Aces13Bundled,
        Self::Custom,
    ];

    pub fn label(self) -> &'static str {
        match self {
            Self::Aces20Cg => "ACES 2.0 CG (Built-in)",
            Self::Aces20Studio => "ACES 2.0 Studio (Built-in)",
            Self::Aces13Bundled => "ACES 1.3 (Bundled)",
            Self::Custom => "Custom .ocio file…",
        }
    }

    pub fn short_badge(self) -> &'static str {
        match self {
            Self::Aces20Cg => "ACES 2.0 CG",
            Self::Aces20Studio => "ACES 2.0 Studio",
            Self::Aces13Bundled => "ACES 1.3",
            Self::Custom => "Custom OCIO",
        }
    }

    pub fn effective_spec(self, custom_path: &str) -> Option<String> {
        match self {
            Self::Aces20Cg => Some(ACES_2_0_CG_URI.to_string()),
            Self::Aces20Studio => Some(ACES_2_0_STUDIO_URI.to_string()),
            Self::Aces13Bundled => None,
            Self::Custom => {
                let p = custom_path.trim();
                if p.is_empty() {
                    None
                } else {
                    Some(p.to_string())
                }
            }
        }
    }

    pub fn load_config(self, custom_path: &str) -> Result<OcioConfig, OcioError> {
        match self {
            Self::Aces20Cg => OcioConfig::aces_2_0_cg(),
            Self::Aces20Studio => OcioConfig::aces_2_0_studio(),
            Self::Aces13Bundled => OcioConfig::bundled_default(),
            Self::Custom => {
                let p = custom_path.trim();
                if p.is_empty() {
                    Err(OcioError::ConfigNotFound(
                        "Custom OCIO selected but path is empty".into(),
                    ))
                } else {
                    OcioConfig::from_spec(p)
                }
            }
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum CollisionPolicy {
    #[serde(rename = "Increment Filename")]
    IncrementFilename,
    #[serde(rename = "Overwrite")]
    Overwrite,
    #[serde(rename = "Skip Existing")]
    SkipExisting,
}

impl Default for CollisionPolicy {
    fn default() -> Self {
        Self::IncrementFilename
    }
}

impl CollisionPolicy {
    pub const ALL: &'static [Self] = &[Self::IncrementFilename, Self::Overwrite, Self::SkipExisting];
    pub fn label(self) -> &'static str {
        match self {
            Self::IncrementFilename => "Increment Filename",
            Self::Overwrite => "Overwrite",
            Self::SkipExisting => "Skip Existing",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum SequenceGapPolicy {
    #[serde(rename = "Continue")]
    Continue,
    #[serde(rename = "Hold Last")]
    HoldLast,
    #[serde(rename = "Fail")]
    Fail,
}

impl Default for SequenceGapPolicy {
    fn default() -> Self {
        Self::Continue
    }
}

impl SequenceGapPolicy {
    pub const ALL: &'static [Self] = &[Self::Continue, Self::HoldLast, Self::Fail];
    pub fn label(self) -> &'static str {
        match self {
            Self::Continue => "Continue",
            Self::HoldLast => "Hold Last",
            Self::Fail => "Fail",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum MetadataPolicy {
    #[serde(rename = "Preserve")]
    Preserve,
    #[serde(rename = "Strip")]
    Strip,
}

impl Default for MetadataPolicy {
    fn default() -> Self {
        Self::Preserve
    }
}

impl MetadataPolicy {
    pub const ALL: &'static [Self] = &[Self::Preserve, Self::Strip];
    pub fn label(self) -> &'static str {
        match self {
            Self::Preserve => "Preserve",
            Self::Strip => "Strip",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum ScalingMode {
    Fit,
    FillCrop,
    Stretch,
    NoUpscale,
}

impl Default for ScalingMode {
    fn default() -> Self {
        Self::Fit
    }
}

impl ScalingMode {
    pub const ALL: &'static [Self] = &[Self::Fit, Self::FillCrop, Self::Stretch, Self::NoUpscale];
    pub fn label(self) -> &'static str {
        match self {
            Self::Fit => "Fit",
            Self::FillCrop => "Fill/Crop",
            Self::Stretch => "Stretch",
            Self::NoUpscale => "No Upscale",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum ResampleFilter {
    Lanczos,
    Bicubic,
    Mitchell,
    Nearest,
}

impl Default for ResampleFilter {
    fn default() -> Self {
        Self::Lanczos
    }
}

impl ResampleFilter {
    pub const ALL: &'static [Self] = &[Self::Lanczos, Self::Bicubic, Self::Mitchell, Self::Nearest];
    pub fn label(self) -> &'static str {
        match self {
            Self::Lanczos => "Lanczos",
            Self::Bicubic => "Bicubic",
            Self::Mitchell => "Mitchell",
            Self::Nearest => "Nearest",
        }
    }
    pub fn ffmpeg_flag(self) -> &'static str {
        match self {
            Self::Lanczos => "lanczos",
            Self::Bicubic => "bicubic",
            Self::Mitchell => "spline",
            Self::Nearest => "neighbor",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum ImageOutputMode {
    ImageFiles,
    SequenceToMp4,
}

impl Default for ImageOutputMode {
    fn default() -> Self {
        Self::ImageFiles
    }
}

impl ImageOutputMode {
    pub const ALL: &'static [Self] = &[Self::ImageFiles, Self::SequenceToMp4];
    pub fn label(self) -> &'static str {
        match self {
            Self::ImageFiles => "Image Files",
            Self::SequenceToMp4 => "Video (Sequence -> MP4)",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum ImageFormat {
    Exr,
    Jpeg,
    Png,
    Tiff,
}

impl Default for ImageFormat {
    fn default() -> Self {
        Self::Exr
    }
}

impl ImageFormat {
    pub const ALL: &'static [Self] = &[Self::Exr, Self::Jpeg, Self::Png, Self::Tiff];
    pub fn label(self) -> &'static str {
        match self {
            Self::Exr => "EXR",
            Self::Jpeg => "JPEG",
            Self::Png => "PNG",
            Self::Tiff => "TIFF",
        }
    }
    pub fn ext(self) -> &'static str {
        match self {
            Self::Exr => "exr",
            Self::Jpeg => "jpg",
            Self::Png => "png",
            Self::Tiff => "tif",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum BitDepth {
    U8,
    U16,
    F16,
    F32,
}

impl Default for BitDepth {
    fn default() -> Self {
        Self::F16
    }
}

impl BitDepth {
    pub fn for_format(fmt: ImageFormat) -> &'static [Self] {
        match fmt {
            ImageFormat::Exr => &[Self::F16, Self::F32],
            ImageFormat::Jpeg => &[Self::U8],
            ImageFormat::Png => &[Self::U8, Self::U16],
            ImageFormat::Tiff => &[Self::U8, Self::U16],
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            Self::U8 => "8-bit",
            Self::U16 => "16-bit Integer",
            Self::F16 => "16-bit Half Float",
            Self::F32 => "32-bit Float",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum VideoOutputMode {
    VideoFile,
    AudioOnlyMp3,
    ImageSequence,
}

impl Default for VideoOutputMode {
    fn default() -> Self {
        Self::VideoFile
    }
}

impl VideoOutputMode {
    pub const ALL: &'static [Self] = &[Self::VideoFile, Self::AudioOnlyMp3, Self::ImageSequence];
    pub fn label(self) -> &'static str {
        match self {
            Self::VideoFile => "Video File",
            Self::AudioOnlyMp3 => "Audio Only (MP3)",
            Self::ImageSequence => "Image Sequence",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum SequenceRangeMode {
    FullClip,
    TimeRange,
    FrameRange,
}

impl Default for SequenceRangeMode {
    fn default() -> Self {
        Self::FullClip
    }
}

impl SequenceRangeMode {
    pub const ALL: &'static [Self] = &[Self::FullClip, Self::TimeRange, Self::FrameRange];
    pub fn label(self) -> &'static str {
        match self {
            Self::FullClip => "Full Clip",
            Self::TimeRange => "Time Range (seconds)",
            Self::FrameRange => "Frame Range",
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct ImageConversionSettings {
    pub output_mode: ImageOutputMode,
    pub format: ImageFormat,
    pub bit_depth: BitDepth,
    pub exr_compression: ExrCompression,
    pub exr_dwa_level: f32,
    pub exr_tile_size: u32, // 0 = Scanline
    pub exr_generate_mipmaps: bool,
    pub input_colorspace: String,
    pub output_colorspace: String,
    pub ocio_profile: OcioProfile,
    pub ocio_view: String,
    pub use_custom_ocio: bool,
    pub ocio_config_path: String,
    pub jpeg_quality: u8,
    pub scale_percent: u32,
    pub resample_filter: ResampleFilter,
    // Sequence -> MP4 options
    pub sequence_video_fps: f64,
    pub sequence_video_codec: String,
    pub sequence_video_preset: String,
    pub sequence_video_crf: u8,
    pub sequence_video_resolution: String,
    pub sequence_video_custom_width: u32,
    pub sequence_video_custom_height: u32,
    pub sequence_video_scaling_mode: ScalingMode,
    pub sequence_video_pad_color: String,
    // PNG HDR tagging
    pub png_hdr_tagging: bool,
    pub png_hdr_preset: String,
    pub png_strip_conflicts: bool,
    // Output & policies
    pub output_dir: String,
    pub suffix: String,
    pub collision_policy: CollisionPolicy,
    pub sequence_gap_policy: SequenceGapPolicy,
    pub metadata_policy: MetadataPolicy,
    pub ffmpeg_path: String,
    pub colorspace_overrides: HashMap<String, String>,
    pub color_detection: ColorDetectionSettings,
}

impl Default for ImageConversionSettings {
    fn default() -> Self {
        Self {
            output_mode: ImageOutputMode::ImageFiles,
            format: ImageFormat::Exr,
            bit_depth: BitDepth::F16,
            exr_compression: ExrCompression::Dwaa, // Preferred default!
            exr_dwa_level: 45.0,
            exr_tile_size: 0,
            exr_generate_mipmaps: false,
            input_colorspace: "Auto-detect".to_string(),
            output_colorspace: "ACEScg".to_string(),
            ocio_profile: OcioProfile::Aces20Cg,
            ocio_view: String::new(),
            use_custom_ocio: false,
            ocio_config_path: String::new(),
            jpeg_quality: 95,
            scale_percent: 100,
            resample_filter: ResampleFilter::Lanczos,
            sequence_video_fps: 24.0,
            sequence_video_codec: "H.264 (libx264)".to_string(),
            sequence_video_preset: "medium".to_string(),
            sequence_video_crf: 18,
            sequence_video_resolution: "Original".to_string(),
            sequence_video_custom_width: 1920,
            sequence_video_custom_height: 1080,
            sequence_video_scaling_mode: ScalingMode::Fit,
            sequence_video_pad_color: "#000000".to_string(),
            png_hdr_tagging: false,
            png_hdr_preset: "BT.2100 PQ (BT.2020 primaries, full range)".to_string(),
            png_strip_conflicts: true,
            output_dir: String::new(),
            suffix: String::new(),
            collision_policy: CollisionPolicy::IncrementFilename,
            sequence_gap_policy: SequenceGapPolicy::Continue,
            metadata_policy: MetadataPolicy::Preserve,
            ffmpeg_path: "ffmpeg".to_string(),
            colorspace_overrides: HashMap::new(),
            color_detection: ColorDetectionSettings::default(),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct VideoConversionSettings {
    pub output_mode: VideoOutputMode,
    pub container: String,
    pub codec: String,
    pub audio_codec: String,
    pub audio_bitrate_kbps: u32,
    pub audio_sample_rate: String,
    pub audio_channels: String,
    pub audio_loudnorm: bool,
    pub quality_mode: String,
    pub crf: u8,
    pub bitrate_kbps: u32,
    pub preset: String,
    pub resolution: String,
    pub custom_width: u32,
    pub custom_height: u32,
    pub scaling_mode: ScalingMode,
    pub pad_color: String,
    pub fps: String,
    pub hw_accel: String,
    // Clip & sequence extraction
    pub sequence_format: ImageFormat,
    pub sequence_exr_compression: ExrCompression,
    pub sequence_exr_dwa_level: f32,
    pub sequence_colorspace: String,
    pub ocio_profile: OcioProfile,
    pub ocio_config_path: String,
    pub sequence_range_mode: SequenceRangeMode,
    pub sequence_start_frame: u32,
    pub sequence_end_frame: u32,
    pub range_start_frame: u32,
    pub range_end_frame: u32,
    pub sequence_start_time: f64,
    pub sequence_end_time: f64,
    pub sequence_frame_padding: usize,
    pub sequence_filename_template: String,
    // Output & policies
    pub output_dir: String,
    pub suffix: String,
    pub collision_policy: CollisionPolicy,
    pub metadata_policy: MetadataPolicy,
    pub ffmpeg_path: String,
    pub ffprobe_path: String,
}

impl Default for VideoConversionSettings {
    fn default() -> Self {
        Self {
            output_mode: VideoOutputMode::VideoFile,
            container: "MP4".to_string(),
            codec: "H.264 (libx264)".to_string(),
            audio_codec: "AAC".to_string(),
            audio_bitrate_kbps: 192,
            audio_sample_rate: "Original".to_string(),
            audio_channels: "Original".to_string(),
            audio_loudnorm: false,
            quality_mode: "CRF (Constant Quality)".to_string(),
            crf: 23,
            bitrate_kbps: 5000,
            preset: "medium".to_string(),
            resolution: "Original".to_string(),
            custom_width: 1920,
            custom_height: 1080,
            scaling_mode: ScalingMode::Fit,
            pad_color: "#000000".to_string(),
            fps: "Original".to_string(),
            hw_accel: "None (CPU)".to_string(),
            sequence_format: ImageFormat::Exr,
            sequence_exr_compression: ExrCompression::Dwaa,
            sequence_exr_dwa_level: 45.0,
            sequence_colorspace: "ACEScg".to_string(),
            ocio_profile: OcioProfile::Aces20Cg,
            ocio_config_path: String::new(),
            sequence_range_mode: SequenceRangeMode::FullClip,
            sequence_start_frame: 1001,
            sequence_end_frame: 1001,
            range_start_frame: 1,
            range_end_frame: 100,
            sequence_start_time: 0.0,
            sequence_end_time: 10.0,
            sequence_frame_padding: 4,
            sequence_filename_template: "{prefix}.{frame}".to_string(),
            output_dir: String::new(),
            suffix: "_converted".to_string(),
            collision_policy: CollisionPolicy::IncrementFilename,
            metadata_policy: MetadataPolicy::Preserve,
            ffmpeg_path: "ffmpeg".to_string(),
            ffprobe_path: String::new(),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct ColorDetectionSettings {
    pub custom_suffix_map_8: String,
    pub custom_suffix_map_16: String,
    pub custom_suffix_map_32: String,
    pub patterns: HashMap<String, String>,
    pub custom_patterns: HashMap<String, Vec<String>>,
}

impl Default for ColorDetectionSettings {
    fn default() -> Self {
        let mut patterns = HashMap::new();
        patterns.insert("raw".into(), "_raw".into());
        patterns.insert("lin_srgb".into(), "_lin_srgb".into());
        patterns.insert("acescg".into(), "_acescg".into());
        patterns.insert("srgb_texture".into(), "_srgb_texture".into());
        Self {
            custom_suffix_map_8: String::new(),
            custom_suffix_map_16: String::new(),
            custom_suffix_map_32: String::new(),
            patterns,
            custom_patterns: HashMap::new(),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct ToolPaths {
    pub ffmpeg_path: String,
    pub ffprobe_path: String,
    pub ocio_profile: OcioProfile,
    pub ocio_config_path: String,
    pub use_custom_ocio: bool,
}

impl Default for ToolPaths {
    fn default() -> Self {
        Self {
            ffmpeg_path: String::new(),
            ffprobe_path: String::new(),
            ocio_profile: OcioProfile::Aces20Cg,
            ocio_config_path: String::new(),
            use_custom_ocio: false,
        }
    }
}

impl ToolPaths {
    pub fn resolved_ocio_profile(&self) -> OcioProfile {
        if self.use_custom_ocio && self.ocio_profile != OcioProfile::Custom {
            OcioProfile::Custom
        } else {
            self.ocio_profile
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct ConversionPolicySettings {
    pub collision_policy: CollisionPolicy,
    pub sequence_gap_policy: SequenceGapPolicy,
    pub metadata_policy: MetadataPolicy,
    pub strict_preflight: bool,
    pub auto_expand_sequence: bool,
    pub max_workers: usize,
    pub show_diagnostics_menu: bool,
}

impl Default for ConversionPolicySettings {
    fn default() -> Self {
        Self {
            collision_policy: CollisionPolicy::IncrementFilename,
            sequence_gap_policy: SequenceGapPolicy::Continue,
            metadata_policy: MetadataPolicy::Preserve,
            strict_preflight: true,
            auto_expand_sequence: true,
            max_workers: 2,
            show_diagnostics_menu: true,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct AppSettings {
    pub color_detection: ColorDetectionSettings,
    pub tool_paths: ToolPaths,
    pub conversion: ConversionPolicySettings,
}

impl Default for AppSettings {
    fn default() -> Self {
        Self {
            color_detection: ColorDetectionSettings::default(),
            tool_paths: ToolPaths::default(),
            conversion: ConversionPolicySettings::default(),
        }
    }
}

impl AppSettings {
    pub fn config_dir() -> PathBuf {
        let home = dirs::home_dir().unwrap_or_else(|| PathBuf::from("."));
        home.join(".config").join("multi-converter")
    }

    pub fn settings_file() -> PathBuf {
        Self::config_dir().join("settings.json")
    }

    pub fn presets_dir() -> PathBuf {
        Self::config_dir().join("presets")
    }

    pub fn log_file() -> PathBuf {
        Self::config_dir().join("logs").join("app.log")
    }

    pub fn load() -> Self {
        let path = Self::settings_file();
        if let Ok(text) = fs::read_to_string(&path) {
            if let Ok(parsed) = serde_json::from_str::<AppSettings>(&text) {
                return parsed;
            }
        }
        Self::default()
    }

    pub fn save(&self) -> anyhow::Result<()> {
        let path = Self::settings_file();
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent)?;
        }
        fs::write(path, serde_json::to_string_pretty(self)?)?;
        Ok(())
    }

    pub fn effective_ffmpeg(&self) -> String {
        let p = self.tool_paths.ffmpeg_path.trim();
        if p.is_empty() {
            "ffmpeg".to_string()
        } else {
            p.to_string()
        }
    }

    pub fn effective_ffprobe(&self) -> String {
        crate::process_utils::resolve_ffprobe_path(
            &self.effective_ffmpeg(),
            &self.tool_paths.ffprobe_path,
        )
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UserPreset {
    pub name: String,
    #[serde(rename = "type")]
    pub kind: String, // "video" | "image"
    pub settings: serde_json::Value,
}

pub fn load_user_presets() -> Vec<UserPreset> {
    let dir = AppSettings::presets_dir();
    let Ok(entries) = fs::read_dir(&dir) else {
        return Vec::new();
    };
    let mut out = Vec::new();
    for entry in entries.flatten() {
        let path = entry.path();
        if path.extension().and_then(|e| e.to_str()) == Some("json") {
            if let Ok(text) = fs::read_to_string(&path) {
                if let Ok(preset) = serde_json::from_str::<UserPreset>(&text) {
                    out.push(preset);
                }
            }
        }
    }
    out.sort_by(|a, b| a.name.to_lowercase().cmp(&b.name.to_lowercase()));
    out
}

pub fn save_user_preset(preset: &UserPreset) -> anyhow::Result<PathBuf> {
    let dir = AppSettings::presets_dir();
    fs::create_dir_all(&dir)?;
    let slug: String = preset
        .name
        .to_lowercase()
        .chars()
        .map(|c| if c.is_ascii_alphanumeric() { c } else { '_' })
        .collect();
    let path = dir.join(format!("{}_{}.json", preset.kind, slug));
    fs::write(&path, serde_json::to_string_pretty(preset)?)?;
    Ok(path)
}

pub fn delete_user_preset(preset: &UserPreset) -> anyhow::Result<()> {
    let dir = AppSettings::presets_dir();
    let slug: String = preset
        .name
        .to_lowercase()
        .chars()
        .map(|c| if c.is_ascii_alphanumeric() { c } else { '_' })
        .collect();
    let path = dir.join(format!("{}_{}.json", preset.kind, slug));
    if path.is_file() {
        fs::remove_file(path)?;
    }
    Ok(())
}
