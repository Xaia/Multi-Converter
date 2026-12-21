use std::path::Path;

use serde::{Deserialize, Serialize};
use thiserror::Error;

use crate::ffi::ffi;

#[derive(Debug, Error)]
pub enum ExrError {
    #[error("OpenEXR error: {0}")]
    Native(String),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum ExrCompression {
    Dwaa,
    Dwab,
    Zip,
    Piz,
    Rle,
    None,
}

impl Default for ExrCompression {
    fn default() -> Self {
        // DWAA is the preferred default compression for EXR exports.
        Self::Dwaa
    }
}

impl ExrCompression {
    pub const ALL: &'static [Self] = &[
        Self::Dwaa,
        Self::Dwab,
        Self::Zip,
        Self::Piz,
        Self::Rle,
        Self::None,
    ];

    pub fn label(self) -> &'static str {
        match self {
            Self::Dwaa => "DWAA",
            Self::Dwab => "DWAB",
            Self::Zip => "ZIP",
            Self::Piz => "PIZ",
            Self::Rle => "RLE",
            Self::None => "None",
        }
    }

    pub fn from_label(s: &str) -> Self {
        match s.trim().to_ascii_uppercase().as_str() {
            "DWAA" => Self::Dwaa,
            "DWAB" => Self::Dwab,
            "ZIP" | "ZIPS" => Self::Zip,
            "PIZ" => Self::Piz,
            "RLE" => Self::Rle,
            "NONE" => Self::None,
            _ => Self::Dwaa,
        }
    }

    fn to_u8(self) -> u8 {
        match self {
            Self::Dwaa => 0,
            Self::Dwab => 1,
            Self::Zip => 2,
            Self::Piz => 3,
            Self::Rle => 4,
            Self::None => 5,
        }
    }
}

#[derive(Debug, Clone)]
pub struct ExrHeader {
    pub data_x: i32,
    pub data_y: i32,
    pub data_width: i32,
    pub data_height: i32,
    pub full_x: i32,
    pub full_y: i32,
    pub full_width: i32,
    pub full_height: i32,
    pub channels: u32,
    pub bit_depth_hint: u8,
    pub colorspace: Option<String>,
    pub compression: String,
    pub chromaticities: Option<[f32; 8]>,
    pub channel_names: Vec<String>,
}

#[derive(Debug, Clone)]
pub struct ExrImage {
    pub width: u32,
    pub height: u32,
    pub channels: u32,
    pub header: ExrHeader,
    pub pixels: Vec<f32>,
}

#[derive(Debug, Clone)]
pub struct ExrWriteOptions {
    pub compression: ExrCompression,
    pub half_float: bool,
    pub dwa_level: f32,
    pub tile_size: u32,
    pub generate_mipmaps: bool,
    pub colorspace: Option<String>,
}

impl Default for ExrWriteOptions {
    fn default() -> Self {
        Self {
            compression: ExrCompression::Dwaa,
            half_float: true,
            dwa_level: 45.0,
            tile_size: 0,
            generate_mipmaps: false,
            colorspace: Some("ACEScg".to_string()),
        }
    }
}

pub fn openexr_version() -> String {
    ffi::openexr_version()
}

pub fn read_exr_header(path: &Path) -> Result<ExrHeader, ExrError> {
    let p_str = path.to_string_lossy();
    let h = ffi::exr_read_header_info(&p_str)
        .map_err(|e| ExrError::Native(e.what().to_string()))?;
    Ok(ExrHeader {
        data_x: h.data_x,
        data_y: h.data_y,
        data_width: h.data_width,
        data_height: h.data_height,
        full_x: h.full_x,
        full_y: h.full_y,
        full_width: h.full_width,
        full_height: h.full_height,
        channels: h.channels,
        bit_depth_hint: h.bit_depth_hint,
        colorspace: if h.colorspace.is_empty() {
            None
        } else {
            Some(h.colorspace)
        },
        compression: h.compression,
        chromaticities: if h.has_chromaticities {
            Some(h.chromaticities)
        } else {
            None
        },
        channel_names: h.channel_names,
    })
}

/// Read an EXR file normalized strictly to its `displayWindow` (`full_width x full_height`).
/// Overscan pixels outside `displayWindow` are discarded; uncovered regions are black (0.0).
pub fn read_exr_display_window(path: &Path) -> Result<ExrImage, ExrError> {
    let p_str = path.to_string_lossy();
    let out = ffi::exr_read_display_window(&p_str)
        .map_err(|e| ExrError::Native(e.what().to_string()))?;
    let header = ExrHeader {
        data_x: out.data_x,
        data_y: out.data_y,
        data_width: out.data_width,
        data_height: out.data_height,
        full_x: out.full_x,
        full_y: out.full_y,
        full_width: out.full_width,
        full_height: out.full_height,
        channels: out.channels,
        bit_depth_hint: out.bit_depth_hint,
        colorspace: if out.colorspace.is_empty() {
            None
        } else {
            Some(out.colorspace)
        },
        compression: out.compression,
        chromaticities: if out.has_chromaticities {
            Some(out.chromaticities)
        } else {
            None
        },
        channel_names: out.channel_names,
    };
    Ok(ExrImage {
        width: out.width,
        height: out.height,
        channels: out.channels,
        header,
        pixels: out.pixels,
    })
}

pub fn write_exr(
    path: &Path,
    width: u32,
    height: u32,
    channels: u32,
    pixels: &[f32],
    options: &ExrWriteOptions,
) -> Result<(), ExrError> {
    let p_str = path.to_string_lossy();
    let params = ffi::ExrWriteParams {
        width,
        height,
        channels,
        compression: options.compression.to_u8(),
        half_float: options.half_float,
        dwa_level: options.dwa_level,
        tile_size: options.tile_size,
        generate_mipmaps: options.generate_mipmaps,
        colorspace: options.colorspace.clone().unwrap_or_default(),
    };
    ffi::exr_write(&p_str, &params, pixels)
        .map_err(|e| ExrError::Native(e.what().to_string()))
}

#[allow(clippy::too_many_arguments)]
pub fn write_exr_with_windows(
    path: &Path,
    width: u32,
    height: u32,
    channels: u32,
    data_x: i32,
    data_y: i32,
    full_x: i32,
    full_y: i32,
    full_width: i32,
    full_height: i32,
    pixels: &[f32],
    options: &ExrWriteOptions,
) -> Result<(), ExrError> {
    let p_str = path.to_string_lossy();
    let params = ffi::ExrWriteParams {
        width,
        height,
        channels,
        compression: options.compression.to_u8(),
        half_float: options.half_float,
        dwa_level: options.dwa_level,
        tile_size: options.tile_size,
        generate_mipmaps: options.generate_mipmaps,
        colorspace: options.colorspace.clone().unwrap_or_default(),
    };
    ffi::exr_write_with_windows(
        &p_str,
        &params,
        data_x,
        data_y,
        full_x,
        full_y,
        full_width,
        full_height,
        pixels,
    )
    .map_err(|e| ExrError::Native(e.what().to_string()))
}
