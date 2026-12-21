use std::fs::{self, File};
use std::io::BufWriter;
use std::path::Path;

use anyhow::{anyhow, Context, Result};
use fast_image_resize::images::Image as FirImage;
use fast_image_resize::{FilterType, PixelType, ResizeAlg, ResizeOptions, Resizer};
use image::codecs::jpeg::JpegEncoder;
use image::{DynamicImage, ImageBuffer, Rgb, Rgba};
use mc_native::{read_exr_display_window, write_exr, ExrCompression, ExrWriteOptions};

use crate::color_detection::ImageHeaderHint;
use crate::settings::{BitDepth, ImageFormat, ResampleFilter};

#[derive(Debug, Clone)]
pub struct FloatImage {
    pub width: u32,
    pub height: u32,
    pub channels: u32, // 1, 3, or 4
    pub data: Vec<f32>,
    pub header_hint: ImageHeaderHint,
}

impl FloatImage {
    pub fn to_rgb_f32(&self) -> Vec<f32> {
        let n_px = (self.width as usize) * (self.height as usize);
        match self.channels {
            3 => self.data.clone(),
            4 => {
                let mut out = Vec::with_capacity(n_px * 3);
                for px in self.data.chunks_exact(4) {
                    out.extend_from_slice(&px[..3]);
                }
                out
            }
            1 => {
                let mut out = Vec::with_capacity(n_px * 3);
                for &v in &self.data {
                    out.push(v);
                    out.push(v);
                    out.push(v);
                }
                out
            }
            c => {
                let c = c as usize;
                let mut out = Vec::with_capacity(n_px * 3);
                for px in self.data.chunks_exact(c) {
                    out.push(px.first().copied().unwrap_or(0.0));
                    out.push(px.get(1).copied().unwrap_or(0.0));
                    out.push(px.get(2).copied().unwrap_or(0.0));
                }
                out
            }
        }
    }

    pub fn to_rgba_u8(&self) -> Vec<u8> {
        let n_px = (self.width as usize) * (self.height as usize);
        let mut out = Vec::with_capacity(n_px * 4);
        let to_u8 = |v: f32| -> u8 {
            let v = if v.is_finite() { v.clamp(0.0, 1.0) } else { 0.0 };
            (v * 255.0 + 0.5) as u8
        };
        match self.channels {
            4 => {
                for px in self.data.chunks_exact(4) {
                    out.push(to_u8(px[0]));
                    out.push(to_u8(px[1]));
                    out.push(to_u8(px[2]));
                    out.push(to_u8(px[3]));
                }
            }
            3 => {
                for px in self.data.chunks_exact(3) {
                    out.push(to_u8(px[0]));
                    out.push(to_u8(px[1]));
                    out.push(to_u8(px[2]));
                    out.push(255);
                }
            }
            1 => {
                for &v in &self.data {
                    let b = to_u8(v);
                    out.extend_from_slice(&[b, b, b, 255]);
                }
            }
            c => {
                let c = c as usize;
                for px in self.data.chunks_exact(c) {
                    out.push(to_u8(px.first().copied().unwrap_or(0.0)));
                    out.push(to_u8(px.get(1).copied().unwrap_or(0.0)));
                    out.push(to_u8(px.get(2).copied().unwrap_or(0.0)));
                    out.push(255);
                }
            }
        }
        out
    }

    pub fn to_rgb_u16_le_bytes(&self) -> Vec<u8> {
        let n_px = (self.width as usize) * (self.height as usize);
        let mut out = Vec::with_capacity(n_px * 6);
        let quant = |v: f32| -> [u8; 2] {
            let c = if v.is_finite() { v.clamp(0.0, 1.0) } else { 0.0 };
            ((c * 65535.0 + 0.5) as u16).to_le_bytes()
        };
        match self.channels {
            3 => {
                for px in self.data.chunks_exact(3) {
                    out.extend_from_slice(&quant(px[0]));
                    out.extend_from_slice(&quant(px[1]));
                    out.extend_from_slice(&quant(px[2]));
                }
            }
            4 => {
                for px in self.data.chunks_exact(4) {
                    out.extend_from_slice(&quant(px[0]));
                    out.extend_from_slice(&quant(px[1]));
                    out.extend_from_slice(&quant(px[2]));
                }
            }
            1 => {
                for &v in &self.data {
                    let b = quant(v);
                    out.extend_from_slice(&b);
                    out.extend_from_slice(&b);
                    out.extend_from_slice(&b);
                }
            }
            c => {
                let c = c as usize;
                for px in self.data.chunks_exact(c) {
                    out.extend_from_slice(&quant(px.first().copied().unwrap_or(0.0)));
                    out.extend_from_slice(&quant(px.get(1).copied().unwrap_or(0.0)));
                    out.extend_from_slice(&quant(px.get(2).copied().unwrap_or(0.0)));
                }
            }
        }
        out
    }
}

pub fn read_image_f32(path: &Path) -> Result<FloatImage> {
    let ext = path
        .extension()
        .and_then(|e| e.to_str())
        .map(|e| e.to_ascii_lowercase())
        .unwrap_or_default();

    if ext == "exr" {
        let exr = read_exr_display_window(path)
            .with_context(|| format!("Failed to read EXR: {}", path.display()))?;
        let hint = ImageHeaderHint {
            colorspace_attr: exr.header.colorspace,
            chromaticities: exr.header.chromaticities,
            bit_depth: Some(exr.header.bit_depth_hint),
        };
        return Ok(FloatImage {
            width: exr.width,
            height: exr.height,
            channels: exr.channels,
            data: exr.pixels,
            header_hint: hint,
        });
    }

    let dyn_img = image::open(path)
        .with_context(|| format!("Failed to read image: {}", path.display()))?;
    let bit_depth = match dyn_img {
        DynamicImage::ImageLuma16(_)
        | DynamicImage::ImageLumaA16(_)
        | DynamicImage::ImageRgb16(_)
        | DynamicImage::ImageRgba16(_) => 16,
        DynamicImage::ImageRgb32F(_) | DynamicImage::ImageRgba32F(_) => 32,
        _ => 8,
    };

    let has_alpha = dyn_img.color().has_alpha();
    let (width, height, channels, data) = if has_alpha {
        let rgba = dyn_img.into_rgba32f();
        let (w, h) = rgba.dimensions();
        (w, h, 4u32, rgba.into_raw())
    } else {
        let rgb = dyn_img.into_rgb32f();
        let (w, h) = rgb.dimensions();
        (w, h, 3u32, rgb.into_raw())
    };

    Ok(FloatImage {
        width,
        height,
        channels,
        data,
        header_hint: ImageHeaderHint {
            colorspace_attr: None,
            chromaticities: None,
            bit_depth: Some(bit_depth),
        },
    })
}

pub fn resize_float_image(
    img: &FloatImage,
    new_width: u32,
    new_height: u32,
    filter: ResampleFilter,
) -> Result<FloatImage> {
    if new_width == img.width && new_height == img.height {
        return Ok(img.clone());
    }
    let new_w = new_width.max(1);
    let new_h = new_height.max(1);

    let alg = match filter {
        ResampleFilter::Lanczos => ResizeAlg::Convolution(FilterType::Lanczos3),
        ResampleFilter::Bicubic => ResizeAlg::Convolution(FilterType::CatmullRom),
        ResampleFilter::Mitchell => ResizeAlg::Convolution(FilterType::Mitchell),
        ResampleFilter::Nearest => ResizeAlg::Nearest,
    };

    // Pack into RGBA f32 for SIMD-accelerated fast_image_resize (supports F32x4).
    let n_src = (img.width as usize) * (img.height as usize);
    let mut src_rgba = vec![0.0f32; n_src * 4];
    match img.channels {
        4 => src_rgba.copy_from_slice(&img.data),
        3 => {
            for (i, px) in img.data.chunks_exact(3).enumerate() {
                src_rgba[i * 4] = px[0];
                src_rgba[i * 4 + 1] = px[1];
                src_rgba[i * 4 + 2] = px[2];
                src_rgba[i * 4 + 3] = 1.0;
            }
        }
        1 => {
            for (i, &v) in img.data.iter().enumerate() {
                src_rgba[i * 4] = v;
                src_rgba[i * 4 + 1] = v;
                src_rgba[i * 4 + 2] = v;
                src_rgba[i * 4 + 3] = 1.0;
            }
        }
        c => return Err(anyhow!("Unsupported channel count for resize: {c}")),
    }

    let src_bytes: Vec<u8> = bytemuck::cast_slice(&src_rgba).to_vec();
    let src_fir = FirImage::from_vec_u8(img.width, img.height, src_bytes, PixelType::F32x4)?;
    let mut dst_fir = FirImage::new(new_w, new_h, PixelType::F32x4);
    let mut resizer = Resizer::new();
    resizer.resize(&src_fir, &mut dst_fir, &ResizeOptions::new().resize_alg(alg))?;

    let dst_f32: &[f32] = bytemuck::cast_slice(dst_fir.buffer());
    let n_dst = (new_w as usize) * (new_h as usize);
    let data = match img.channels {
        4 => dst_f32.to_vec(),
        3 => {
            let mut out = Vec::with_capacity(n_dst * 3);
            for px in dst_f32.chunks_exact(4) {
                out.extend_from_slice(&px[..3]);
            }
            out
        }
        1 => {
            let mut out = Vec::with_capacity(n_dst);
            for px in dst_f32.chunks_exact(4) {
                out.push(px[0]);
            }
            out
        }
        _ => unreachable!(),
    };

    Ok(FloatImage {
        width: new_w,
        height: new_h,
        channels: img.channels,
        data,
        header_hint: img.header_hint.clone(),
    })
}

pub struct WriteImageOptions {
    pub format: ImageFormat,
    pub bit_depth: BitDepth,
    pub exr_compression: ExrCompression,
    pub exr_dwa_level: f32,
    pub exr_tile_size: u32,
    pub exr_generate_mipmaps: bool,
    pub jpeg_quality: u8,
    pub output_colorspace: String,
    pub png_hdr_tagging: bool,
    pub png_hdr_preset: String,
    pub png_strip_conflicts: bool,
}

pub fn write_image_f32(path: &Path, img: &FloatImage, opts: &WriteImageOptions) -> Result<()> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)?;
    }

    match opts.format {
        ImageFormat::Exr => {
            let half_float = !matches!(opts.bit_depth, BitDepth::F32);
            let cs = opts.output_colorspace.replace(" (No Conversion)", "");
            let exr_opts = ExrWriteOptions {
                compression: opts.exr_compression,
                half_float,
                dwa_level: opts.exr_dwa_level,
                tile_size: opts.exr_tile_size,
                generate_mipmaps: opts.exr_generate_mipmaps,
                colorspace: if cs.is_empty() || cs.starts_with("Raw") {
                    None
                } else {
                    Some(cs)
                },
            };
            write_exr(path, img.width, img.height, img.channels, &img.data, &exr_opts)
                .map_err(|e| anyhow!("{e}"))?;
        }
        ImageFormat::Jpeg => {
            let rgb_f32 = img.to_rgb_f32();
            let rgb_u8: Vec<u8> = rgb_f32
                .iter()
                .map(|&v| {
                    let c = if v.is_finite() { v.clamp(0.0, 1.0) } else { 0.0 };
                    (c * 255.0 + 0.5) as u8
                })
                .collect();
            let file = File::create(path)?;
            let mut writer = BufWriter::new(file);
            let mut enc = JpegEncoder::new_with_quality(&mut writer, opts.jpeg_quality.clamp(1, 100));
            enc.encode(&rgb_u8, img.width, img.height, image::ExtendedColorType::Rgb8)?;
        }
        ImageFormat::Png => {
            let is_16 = matches!(opts.bit_depth, BitDepth::U16);
            if is_16 {
                let file = File::create(path)?;
                let mut encoder = png::Encoder::new(BufWriter::new(file), img.width, img.height);
                encoder.set_depth(png::BitDepth::Sixteen);
                if img.channels == 4 {
                    encoder.set_color(png::ColorType::Rgba);
                    let mut raw = Vec::with_capacity(img.data.len() * 2);
                    for &v in &img.data {
                        let c = if v.is_finite() { v.clamp(0.0, 1.0) } else { 0.0 };
                        raw.extend_from_slice(&((c * 65535.0 + 0.5) as u16).to_be_bytes());
                    }
                    let mut writer = encoder.write_header()?;
                    writer.write_image_data(&raw)?;
                } else {
                    encoder.set_color(png::ColorType::Rgb);
                    let rgb_f32 = img.to_rgb_f32();
                    let mut raw = Vec::with_capacity(rgb_f32.len() * 2);
                    for &v in &rgb_f32 {
                        let c = if v.is_finite() { v.clamp(0.0, 1.0) } else { 0.0 };
                        raw.extend_from_slice(&((c * 65535.0 + 0.5) as u16).to_be_bytes());
                    }
                    let mut writer = encoder.write_header()?;
                    writer.write_image_data(&raw)?;
                }
            } else if img.channels == 4 {
                let buf: ImageBuffer<Rgba<u8>, Vec<u8>> =
                    ImageBuffer::from_raw(img.width, img.height, img.to_rgba_u8())
                        .ok_or_else(|| anyhow!("Invalid RGBA buffer size"))?;
                buf.save(path)?;
            } else {
                let rgb_f32 = img.to_rgb_f32();
                let rgb_u8: Vec<u8> = rgb_f32
                    .iter()
                    .map(|&v| {
                        let c = if v.is_finite() { v.clamp(0.0, 1.0) } else { 0.0 };
                        (c * 255.0 + 0.5) as u8
                    })
                    .collect();
                let buf: ImageBuffer<Rgb<u8>, Vec<u8>> =
                    ImageBuffer::from_raw(img.width, img.height, rgb_u8)
                        .ok_or_else(|| anyhow!("Invalid RGB buffer size"))?;
                buf.save(path)?;
            }

            if opts.png_hdr_tagging {
                tag_png_hdr_cicp(path, &opts.png_hdr_preset, opts.png_strip_conflicts)?;
            }
        }
        ImageFormat::Tiff => {
            let is_16 = matches!(opts.bit_depth, BitDepth::U16 | BitDepth::F16 | BitDepth::F32);
            if is_16 {
                if img.channels == 4 {
                    let raw: Vec<u16> = img
                        .data
                        .iter()
                        .map(|&v| {
                            let c = if v.is_finite() { v.clamp(0.0, 1.0) } else { 0.0 };
                            (c * 65535.0 + 0.5) as u16
                        })
                        .collect();
                    let buf: ImageBuffer<Rgba<u16>, Vec<u16>> =
                        ImageBuffer::from_raw(img.width, img.height, raw)
                            .ok_or_else(|| anyhow!("Invalid RGBA16 buffer"))?;
                    buf.save(path)?;
                } else {
                    let rgb_f32 = img.to_rgb_f32();
                    let raw: Vec<u16> = rgb_f32
                        .iter()
                        .map(|&v| {
                            let c = if v.is_finite() { v.clamp(0.0, 1.0) } else { 0.0 };
                            (c * 65535.0 + 0.5) as u16
                        })
                        .collect();
                    let buf: ImageBuffer<Rgb<u16>, Vec<u16>> =
                        ImageBuffer::from_raw(img.width, img.height, raw)
                            .ok_or_else(|| anyhow!("Invalid RGB16 buffer"))?;
                    buf.save(path)?;
                }
            } else if img.channels == 4 {
                let buf: ImageBuffer<Rgba<u8>, Vec<u8>> =
                    ImageBuffer::from_raw(img.width, img.height, img.to_rgba_u8())
                        .ok_or_else(|| anyhow!("Invalid RGBA8 buffer"))?;
                buf.save(path)?;
            } else {
                let rgb_f32 = img.to_rgb_f32();
                let raw: Vec<u8> = rgb_f32
                    .iter()
                    .map(|&v| {
                        let c = if v.is_finite() { v.clamp(0.0, 1.0) } else { 0.0 };
                        (c * 255.0 + 0.5) as u8
                    })
                    .collect();
                let buf: ImageBuffer<Rgb<u8>, Vec<u8>> =
                    ImageBuffer::from_raw(img.width, img.height, raw)
                        .ok_or_else(|| anyhow!("Invalid RGB8 buffer"))?;
                buf.save(path)?;
            }
        }
    }

    Ok(())
}

const PNG_SIG: &[u8; 8] = b"\x89PNG\r\n\x1a\n";

pub fn tag_png_hdr_cicp(path: &Path, preset_name: &str, strip_conflicts: bool) -> Result<()> {
    let (cp, tc, mc, full) = match preset_name {
        "BT.2100 PQ (BT.2020 primaries, full range)" => (9u8, 16u8, 0u8, true),
        "BT.2100 HLG (BT.2020 primaries, full range)" => (9u8, 18u8, 0u8, true),
        "sRGB (BT.709 primaries, full range)" => (1u8, 13u8, 0u8, true),
        other => return Err(anyhow!("Unknown PNG HDR preset: {other}")),
    };

    let bytes = fs::read(path)?;
    if bytes.len() < 8 || &bytes[..8] != PNG_SIG {
        return Err(anyhow!("Not a PNG file: {}", path.display()));
    }

    let mut chunks: Vec<([u8; 4], Vec<u8>)> = Vec::new();
    let mut pos = 8usize;
    while pos + 8 <= bytes.len() {
        let len = u32::from_be_bytes(bytes[pos..pos + 4].try_into().unwrap()) as usize;
        pos += 4;
        let ctype: [u8; 4] = bytes[pos..pos + 4].try_into().unwrap();
        pos += 4;
        if pos + len + 4 > bytes.len() {
            return Err(anyhow!("Truncated PNG chunk"));
        }
        let cdata = bytes[pos..pos + len].to_vec();
        pos += len + 4; // skip CRC
        chunks.push((ctype, cdata));
        if &ctype == b"IEND" {
            break;
        }
    }

    let cicp_data = vec![cp, tc, mc, u8::from(full)];
    let mut out_chunks: Vec<([u8; 4], Vec<u8>)> = Vec::with_capacity(chunks.len() + 1);
    let mut inserted = false;
    for (ctype, cdata) in chunks {
        if &ctype == b"cICP" {
            continue;
        }
        if strip_conflicts && matches!(&ctype, b"sRGB" | b"gAMA" | b"cHRM" | b"iCCP") {
            continue;
        }
        let is_ihdr = &ctype == b"IHDR";
        out_chunks.push((ctype, cdata));
        if is_ihdr && !inserted {
            out_chunks.push((*b"cICP", cicp_data.clone()));
            inserted = true;
        }
    }
    if !inserted {
        out_chunks.insert(0, (*b"cICP", cicp_data));
    }

    let mut out = Vec::with_capacity(bytes.len() + 16);
    out.extend_from_slice(PNG_SIG);
    for (ctype, cdata) in out_chunks {
        out.extend_from_slice(&(cdata.len() as u32).to_be_bytes());
        out.extend_from_slice(&ctype);
        out.extend_from_slice(&cdata);
        let mut hasher = crc32fast::Hasher::new();
        hasher.update(&ctype);
        hasher.update(&cdata);
        out.extend_from_slice(&hasher.finalize().to_be_bytes());
    }

    fs::write(path, out)?;
    Ok(())
}
