use std::process::Command;
use std::sync::atomic::AtomicBool;
use std::sync::Arc;

use mc_core::image_converter::{convert_image_file, convert_sequence_to_video};
use mc_core::image_io::read_image_f32;
use mc_core::settings::{
    BitDepth, ImageConversionSettings, ImageFormat, VideoConversionSettings, VideoOutputMode,
};
use mc_core::video_converter::{convert_video_file, probe_media};
use mc_native::{write_exr_with_windows, ExrCompression, ExrWriteOptions, OcioConfig};
use tempfile::TempDir;

fn distinct_frame(width: usize, height: usize) -> Vec<f32> {
    let mut out = vec![0.0f32; width * height * 3];
    for y in 0..height {
        for x in 0..width {
            let idx = (y * width + x) * 3;
            out[idx] = 0.25 + 0.20 * ((y as f32) * 0.45 + (x as f32) * 0.03).sin();
            out[idx + 1] = 0.25 + 0.20 * ((y as f32) * 0.37 - (x as f32) * 0.04).cos();
            out[idx + 2] = 0.25 + 0.20 * ((y as f32) * 0.53 + (x as f32) * 0.05).sin();
        }
    }
    out
}

fn pad_edges(src: &[f32], w: usize, h: usize, top: usize, bottom: usize, left: usize, right: usize) -> Vec<f32> {
    let ow = w + left + right;
    let oh = h + top + bottom;
    let mut out = vec![0.0f32; ow * oh * 3];
    for y in 0..oh {
        let sy = y.saturating_sub(top).min(h - 1);
        for x in 0..ow {
            let sx = x.saturating_sub(left).min(w - 1);
            let di = (y * ow + x) * 3;
            let si = (sy * w + sx) * 3;
            out[di..di + 3].copy_from_slice(&src[si..si + 3]);
        }
    }
    out
}

fn min_edge_row_diff(pixels: &[f32], w: usize, h: usize, edge_rows: usize) -> (f32, f32) {
    let row_mae = |r0: usize, r1: usize| -> f32 {
        let mut sum = 0.0f32;
        for x in 0..w * 3 {
            sum += (pixels[r0 * w * 3 + x] - pixels[r1 * w * 3 + x]).abs();
        }
        sum / (w * 3) as f32
    };
    let top_min = (0..edge_rows)
        .map(|y| row_mae(y, y + 1))
        .fold(f32::INFINITY, f32::min);
    let bot_min = ((h - edge_rows - 1)..(h - 1))
        .map(|y| row_mae(y, y + 1))
        .fold(f32::INFINITY, f32::min);
    (top_min, bot_min)
}

#[test]
fn overscan_exr_to_jpg_and_back_to_dwaa_exr_has_no_stretched_edges() {
    let dir = TempDir::new().unwrap();
    let (w, h, ov) = (320usize, 180usize, 32usize);
    let visible = distinct_frame(w, h);
    let overscan = pad_edges(&visible, w, h, ov, ov, 0, 0);

    let src_exr = dir.path().join("shot_001.1001.exr");
    write_exr_with_windows(
        &src_exr,
        w as u32,
        (h + 2 * ov) as u32,
        3,
        0,
        -(ov as i32),
        0,
        0,
        w as i32,
        h as i32,
        &overscan,
        &ExrWriteOptions::default(),
    )
    .unwrap();

    let ocio = OcioConfig::bundled_default().unwrap();
    let cancel = AtomicBool::new(false);

    // EXR -> JPG
    let mut jpg_cfg = ImageConversionSettings::default();
    jpg_cfg.format = ImageFormat::Jpeg;
    jpg_cfg.bit_depth = BitDepth::U8;
    jpg_cfg.input_colorspace = "ACEScg".into();
    jpg_cfg.output_colorspace = "sRGB - Display".into();
    jpg_cfg.output_dir = dir.path().to_string_lossy().into();
    jpg_cfg.suffix = "_jpg".into();

    let jpg_res = convert_image_file(&src_exr, &jpg_cfg, Some(&ocio), &cancel, |_, _| {});
    assert!(jpg_res.success, "{:?}", jpg_res.error);
    let jpg_img = read_image_f32(jpg_res.output_path.as_ref().unwrap()).unwrap();
    assert_eq!((jpg_img.width, jpg_img.height), (w as u32, h as u32));
    let (top_min, bot_min) = min_edge_row_diff(&jpg_img.data, w, h, 24);
    assert!(top_min > 0.02, "top_min={top_min}");
    assert!(bot_min > 0.02, "bot_min={bot_min}");

    // JPG -> EXR (DWAA default!)
    let mut exr_cfg = ImageConversionSettings::default();
    assert_eq!(exr_cfg.exr_compression, ExrCompression::Dwaa);
    exr_cfg.format = ImageFormat::Exr;
    exr_cfg.bit_depth = BitDepth::F16;
    exr_cfg.input_colorspace = "sRGB - Display".into();
    exr_cfg.output_colorspace = "ACEScg".into();
    exr_cfg.output_dir = dir.path().to_string_lossy().into();
    exr_cfg.suffix = "_back".into();

    let back_res = convert_image_file(
        jpg_res.output_path.as_ref().unwrap(),
        &exr_cfg,
        Some(&ocio),
        &cancel,
        |_, _| {},
    );
    assert!(back_res.success, "{:?}", back_res.error);
    let back_path = back_res.output_path.unwrap();
    let back_hdr = mc_native::read_exr_header(&back_path).unwrap();
    assert_eq!(back_hdr.compression, "dwaa");
    assert_eq!((back_hdr.data_width, back_hdr.data_height), (w as i32, h as i32));
    assert_eq!((back_hdr.full_width, back_hdr.full_height), (w as i32, h as i32));
    let back_img = read_image_f32(&back_path).unwrap();
    let (t2, b2) = min_edge_row_diff(&back_img.data, w, h, 24);
    assert!(t2 > 0.02 && b2 > 0.02);
}

#[test]
fn cropped_data_window_exr_pads_display_window_with_black() {
    let dir = TempDir::new().unwrap();
    let (w, h, bar) = (320usize, 180usize, 24usize);
    let active = distinct_frame(w, h - 2 * bar);
    let src_exr = dir.path().join("cropped.exr");
    write_exr_with_windows(
        &src_exr,
        w as u32,
        (h - 2 * bar) as u32,
        3,
        0,
        bar as i32,
        0,
        0,
        w as i32,
        h as i32,
        &active,
        &ExrWriteOptions {
            compression: ExrCompression::Zip,
            ..Default::default()
        },
    )
    .unwrap();

    let ocio = OcioConfig::bundled_default().unwrap();
    let cancel = AtomicBool::new(false);
    let mut cfg = ImageConversionSettings::default();
    cfg.format = ImageFormat::Png;
    cfg.bit_depth = BitDepth::U8;
    cfg.input_colorspace = "ACEScg".into();
    cfg.output_colorspace = "sRGB - Display".into();
    cfg.output_dir = dir.path().to_string_lossy().into();
    cfg.suffix = "_png".into();

    let res = convert_image_file(&src_exr, &cfg, Some(&ocio), &cancel, |_, _| {});
    assert!(res.success, "{:?}", res.error);
    let img = read_image_f32(res.output_path.as_ref().unwrap()).unwrap();
    assert_eq!((img.width, img.height), (w as u32, h as u32));
    let top_max = img.data[..bar * w * 3]
        .iter()
        .copied()
        .fold(0.0f32, f32::max);
    let bot_max = img.data[(h - bar) * w * 3..]
        .iter()
        .copied()
        .fold(0.0f32, f32::max);
    assert!(top_max < 0.01, "top_max={top_max}");
    assert!(bot_max < 0.01, "bot_max={bot_max}");
}

#[test]
fn overscan_exr_sequence_to_mp4_and_back_to_exr() {
    if Command::new("ffmpeg").arg("-version").output().is_err() {
        return;
    }
    let dir = TempDir::new().unwrap();
    let (w, h, ov) = (320usize, 180usize, 32usize);
    let visible = distinct_frame(w, h);
    let overscan = pad_edges(&visible, w, h, ov, ov, 0, 0);

    let mut frames = Vec::new();
    for num in [1001, 1002] {
        let p = dir.path().join(format!("plate.{num}.exr"));
        write_exr_with_windows(
            &p,
            w as u32,
            (h + 2 * ov) as u32,
            3,
            0,
            -(ov as i32),
            0,
            0,
            w as i32,
            h as i32,
            &overscan,
            &ExrWriteOptions::default(),
        )
        .unwrap();
        frames.push(p);
    }

    let ocio = OcioConfig::bundled_default().unwrap();
    let cancel = Arc::new(AtomicBool::new(false));
    let mut cfg = ImageConversionSettings::default();
    cfg.output_dir = dir.path().to_string_lossy().into();
    cfg.input_colorspace = "ACEScg".into();
    cfg.output_colorspace = "sRGB - Display".into();
    cfg.sequence_video_crf = 16;

    let mp4_res = convert_sequence_to_video("plate", &frames, &cfg, Some(&ocio), cancel.clone(), |_, _| {});
    assert!(mp4_res.success, "{:?}", mp4_res.error);
    let mp4_path = mp4_res.output_path.unwrap();
    let info = probe_media("ffmpeg", "", &mp4_path).unwrap();
    assert_eq!((info.width, info.height), (w as u32, h as u32));

    let back_dir = dir.path().join("back_exr");
    let mut vcfg = VideoConversionSettings::default();
    vcfg.output_mode = VideoOutputMode::ImageSequence;
    vcfg.sequence_format = ImageFormat::Exr;
    vcfg.output_dir = back_dir.to_string_lossy().into();
    vcfg.suffix = "_back".into();

    let vres = convert_video_file(&mp4_path, &vcfg, &cancel, |_, _| {});
    assert!(vres.success, "{:?}", vres.error);
    let exr_back = std::fs::read_dir(&back_dir)
        .unwrap()
        .flatten()
        .map(|e| e.path())
        .find(|p| p.extension().and_then(|e| e.to_str()) == Some("exr"))
        .expect("at least one back EXR");
    let back_img = read_image_f32(&exr_back).unwrap();
    assert_eq!((back_img.width, back_img.height), (w as u32, h as u32));
    let (top_min, bot_min) = min_edge_row_diff(&back_img.data, w, h, 24);
    assert!(top_min > 0.02 && bot_min > 0.02);
}
