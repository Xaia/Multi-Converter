use std::collections::HashMap;
use std::path::Path;
use std::process::Command;
use std::sync::atomic::AtomicBool;
use std::sync::Arc;

use mc_core::color_detection::{detect_colorspace_with_hint, ImageHeaderHint};
use mc_core::image_converter::{apply_colorspace_transform, convert_sequence_to_video};
use mc_core::settings::{ColorDetectionSettings, ImageConversionSettings, MetadataPolicy, ScalingMode};
use mc_native::{write_exr, ExrCompression, ExrWriteOptions, OcioConfig};
use tempfile::TempDir;

#[test]
fn acescg_filename_wins_over_metadata_and_override_wins_over_all() {
    let hint = ImageHeaderHint {
        colorspace_attr: Some("ACES2065-1".into()),
        chromaticities: None,
        bit_depth: Some(16),
    };
    let det = detect_colorspace_with_hint(
        Path::new("reference_ACEScg.exr"),
        &HashMap::new(),
        &ColorDetectionSettings::default(),
        false,
        Some(&hint),
    );
    assert_eq!(det.colorspace, "ACEScg");

    let mut overrides = HashMap::new();
    overrides.insert("reference_acescg.exr".into(), "Raw".into());
    let det_ov = detect_colorspace_with_hint(
        Path::new("reference_acescg.exr"),
        &overrides,
        &ColorDetectionSettings::default(),
        false,
        Some(&hint),
    );
    assert_eq!(det_ov.colorspace, "Raw");
}

#[test]
fn ui_detection_uses_same_acescg_filename_rule() {
    let mut cfg = ColorDetectionSettings::default();
    cfg.custom_suffix_map_16 = "_display=Raw".into();
    let hint = ImageHeaderHint {
        bit_depth: Some(16),
        ..Default::default()
    };
    let det = detect_colorspace_with_hint(
        Path::new("reference_ACEScg_display.exr"),
        &HashMap::new(),
        &cfg,
        false,
        Some(&hint),
    );
    assert_eq!(det.colorspace, "ACEScg");
}

#[test]
fn chromaticities_are_matched_instead_of_assumed_ap0() {
    let cases = [
        ([0.713, 0.293, 0.165, 0.830, 0.128, 0.044, 0.32168, 0.33767], "ACEScg"),
        ([0.7347, 0.2653, 0.0, 1.0, 0.0001, -0.077, 0.32168, 0.33767], "ACES2065-1"),
        ([0.64, 0.33, 0.30, 0.60, 0.15, 0.06, 0.3127, 0.3290], "Linear Rec.709 (sRGB)"),
        ([0.68, 0.32, 0.265, 0.69, 0.15, 0.06, 0.3127, 0.3290], "Linear Rec.709 (sRGB)"),
    ];
    for (coords, expected) in cases {
        let hint = ImageHeaderHint {
            colorspace_attr: None,
            chromaticities: Some(coords),
            bit_depth: None,
        };
        let det = detect_colorspace_with_hint(
            Path::new("reference.exr"),
            &HashMap::new(),
            &ColorDetectionSettings::default(),
            false,
            Some(&hint),
        );
        assert_eq!(det.colorspace, expected, "coords={coords:?}");
    }
}

#[test]
fn missing_ocio_errors_loudly_and_raw_passes_through() {
    let mut px = [1.0f32, 1.0, 1.0];
    let err = apply_colorspace_transform(None, &mut px, 3, "ACEScg", "sRGB - Display").unwrap_err();
    assert!(err.to_string().contains("OpenColorIO"));

    apply_colorspace_transform(None, &mut px, 3, "Raw", "sRGB - Display").unwrap();
    assert_eq!(px, [1.0, 1.0, 1.0]);
}

#[test]
fn mp4_matches_ocio_rgb_and_signals_bt709_limited_encoding() {
    if Command::new("ffmpeg").arg("-version").output().is_err() {
        return;
    }

    let dir = TempDir::new().unwrap();
    let colors: [[f32; 3]; 6] = [
        [0.0, 0.0, 0.0],
        [0.18, 0.18, 0.18],
        [0.3, 0.2, 0.1],
        [0.1, 0.3, 0.2],
        [0.05, 0.1, 0.4],
        [1.0, 1.0, 1.0],
    ];
    let patch = 64usize;
    let width = (colors.len() * patch) as u32;
    let height = patch as u32;
    let mut pixels = vec![0.0f32; (width as usize) * (height as usize) * 3];
    for y in 0..height as usize {
        for x in 0..width as usize {
            let c = colors[x / patch];
            let idx = (y * width as usize + x) * 3;
            pixels[idx..idx + 3].copy_from_slice(&c);
        }
    }

    let src_exr = dir.path().join("chart_acescg.exr");
    write_exr(
        &src_exr,
        width,
        height,
        3,
        &pixels,
        &ExrWriteOptions {
            compression: ExrCompression::Zip,
            half_float: false,
            dwa_level: 45.0,
            tile_size: 0,
            generate_mipmaps: false,
            colorspace: Some("ACEScg".into()),
        },
    )
    .unwrap();

    let ocio = OcioConfig::bundled_default().unwrap();
    let cancel = Arc::new(AtomicBool::new(false));

    // 1. Unsupported SDR MP4 display fails cleanly without creating an mp4
    let mut bad = ImageConversionSettings::default();
    bad.output_dir = dir.path().to_string_lossy().into();
    bad.output_colorspace = "Rec.2100-PQ - Display".into();
    let bad_res = convert_sequence_to_video(
        "chart_bad",
        &[src_exr.clone()],
        &bad,
        Some(&ocio),
        cancel.clone(),
        |_, _| {},
    );
    assert!(!bad_res.success);
    assert!(bad_res.error.unwrap().contains("MP4 output supports"));

    // 2. sRGB - Display & Rec.1886 Rec.709 - Display with libx264 & libx265 + scaling
    for (output_cs, expected_trc, codec) in [
        ("sRGB - Display", "iec61966-2-1", "H.264 (libx264)"),
        ("Rec.1886 Rec.709 - Display", "bt709", "H.264 (libx264)"),
        ("sRGB - Display", "iec61966-2-1", "H.265 (libx265)"),
    ] {
        let mut settings = ImageConversionSettings::default();
        settings.output_dir = dir.path().to_string_lossy().into();
        settings.output_colorspace = output_cs.into();
        settings.sequence_video_codec = codec.into();
        settings.sequence_video_crf = 0;
        settings.sequence_video_preset = "ultrafast".into();
        settings.metadata_policy = MetadataPolicy::Strip;
        settings.sequence_video_resolution = "Custom".into();
        settings.sequence_video_custom_width = 384;
        settings.sequence_video_custom_height = 64;
        settings.sequence_video_scaling_mode = ScalingMode::Fit;

        let res = convert_sequence_to_video(
            "chart",
            &[src_exr.clone()],
            &settings,
            Some(&ocio),
            cancel.clone(),
            |_, _| {},
        );
        assert!(res.success, "error={:?}", res.error);
        let mp4 = res.output_path.unwrap();

        let probe = Command::new("ffprobe")
            .args([
                "-v", "error", "-select_streams", "v:0", "-show_streams", "-of", "json",
            ])
            .arg(&mp4)
            .output()
            .unwrap();
        assert!(probe.status.success());
        let json: serde_json::Value = serde_json::from_slice(&probe.stdout).unwrap();
        let stream = &json["streams"][0];
        assert_eq!(stream["color_space"], "bt709");
        assert_eq!(stream["color_primaries"], "bt709");
        assert_eq!(stream["color_transfer"], expected_trc);
        assert_eq!(stream["color_range"], "tv");

        let w = stream["width"].as_u64().unwrap() as usize;
        let h = stream["height"].as_u64().unwrap() as usize;
        let decoded = Command::new("ffmpeg")
            .args(["-v", "error", "-i"])
            .arg(&mp4)
            .args(["-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"])
            .output()
            .unwrap();
        assert!(decoded.status.success());
        assert_eq!(decoded.stdout.len(), w * h * 3);

        let mut expected_flat: Vec<f32> = colors.iter().flatten().copied().collect();
        ocio.display_processor("ACEScg", output_cs, "ACES 1.0 - SDR Video")
            .unwrap()
            .apply_rgb_f32(&mut expected_flat)
            .unwrap();

        for i in 0..colors.len() {
            let x = ((i as f64 + 0.5) * (w as f64) / (colors.len() as f64)) as usize;
            let y = h / 2;
            let off = (y * w + x) * 3;
            for ch in 0..3 {
                let actual = decoded.stdout[off + ch] as f32;
                let expected = expected_flat[i * 3 + ch].clamp(0.0, 1.0) * 255.0;
                assert!(
                    (actual - expected).abs() <= 4.0,
                    "patch {i} ch {ch} ({output_cs}/{codec}): actual={actual} expected={expected}"
                );
            }
        }
    }
}
