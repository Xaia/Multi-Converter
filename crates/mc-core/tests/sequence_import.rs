use std::collections::HashMap;
use std::fs;
use std::path::PathBuf;

use image::{Rgb, RgbImage};
use mc_core::sequence::{group_image_sequences, suggest_workflow_on_import, AutoWorkflow};
use mc_core::settings::{
    BitDepth, ColorDetectionSettings, ImageFormat, ImageOutputMode, VideoOutputMode,
};
use mc_native::{write_exr, ExrWriteOptions};
use tempfile::TempDir;

fn make_jpg(path: &PathBuf) {
    let img = RgbImage::from_pixel(16, 16, Rgb([128, 128, 128]));
    img.save(path).unwrap();
}

fn make_exr(path: &PathBuf) {
    let px = vec![0.18f32; 16 * 16 * 3];
    let opts = ExrWriteOptions {
        colorspace: None,
        ..Default::default()
    };
    write_exr(path, 16, 16, 3, &px, &opts).unwrap();
}

#[test]
fn sequence_grouping_and_single_frame_expansion_ignore_directories() {
    let dir = TempDir::new().unwrap();
    let frames: Vec<PathBuf> = (1001..=1003)
        .map(|n| {
            let p = dir.path().join(format!("sh1010_layout_v004.{n}.jpg"));
            make_jpg(&p);
            p
        })
        .collect();
    // Create a fake directory with the next frame number; must be ignored.
    fs::create_dir(dir.path().join("sh1010_layout_v004.1004.jpg")).unwrap();

    let groups = group_image_sequences(&[frames[1].clone()]);
    assert_eq!(groups.len(), 1);
    assert_eq!(groups[0].name, "sh1010_layout_v004");
    assert_eq!(groups[0].files, frames);
}

#[test]
fn smart_workflow_auto_setup_matches_all_media_rules() {
    let dir = TempDir::new().unwrap();
    let ov = HashMap::new();
    let det = ColorDetectionSettings::default();

    // 1. Sequence -> SequenceToMp4
    let seq: Vec<PathBuf> = (1001..=1003)
        .map(|n| {
            let p = dir.path().join(format!("shot.{n}.jpg"));
            make_jpg(&p);
            p
        })
        .collect();
    assert_eq!(
        suggest_workflow_on_import(&seq, &seq, false, false, &ov, &det),
        AutoWorkflow::ImageTab {
            output_mode: ImageOutputMode::SequenceToMp4,
            format: ImageFormat::Jpeg,
            bit_depth: BitDepth::U8,
            input_colorspace: "Auto-detect".into(),
            output_colorspace: "sRGB - Display".into(),
        }
    );

    // 2. Single EXR -> JPEG ACES sRGB - Display
    let exr = dir.path().join("reference_acescg.exr");
    make_exr(&exr);
    assert_eq!(
        suggest_workflow_on_import(&[exr.clone()], &[exr.clone()], false, false, &ov, &det),
        AutoWorkflow::ImageTab {
            output_mode: ImageOutputMode::ImageFiles,
            format: ImageFormat::Jpeg,
            bit_depth: BitDepth::U8,
            input_colorspace: "Auto-detect".into(),
            output_colorspace: "sRGB - Display".into(),
        }
    );

    // 3. Photo still -> PNG sRGB - Texture
    let photo = dir.path().join("reference.jpg");
    make_jpg(&photo);
    assert_eq!(
        suggest_workflow_on_import(&[photo.clone()], &[photo.clone()], false, false, &ov, &det),
        AutoWorkflow::ImageTab {
            output_mode: ImageOutputMode::ImageFiles,
            format: ImageFormat::Png,
            bit_depth: BitDepth::U8,
            input_colorspace: "Auto-detect".into(),
            output_colorspace: "sRGB - Texture".into(),
        }
    );

    // 4. Data map PNG -> Raw (No Conversion)
    let rough = dir.path().join("material_roughness.png");
    make_jpg(&rough);
    assert_eq!(
        suggest_workflow_on_import(&[rough.clone()], &[rough.clone()], false, false, &ov, &det),
        AutoWorkflow::ImageTab {
            output_mode: ImageOutputMode::ImageFiles,
            format: ImageFormat::Png,
            bit_depth: BitDepth::U8,
            input_colorspace: "Auto-detect".into(),
            output_colorspace: "Raw (No Conversion)".into(),
        }
    );

    // 5. Data map EXR -> EXR 16-bit Half Float Raw
    let norm_exr = dir.path().join("material_normal.exr");
    make_exr(&norm_exr);
    assert_eq!(
        suggest_workflow_on_import(&[norm_exr.clone()], &[norm_exr.clone()], false, false, &ov, &det),
        AutoWorkflow::ImageTab {
            output_mode: ImageOutputMode::ImageFiles,
            format: ImageFormat::Exr,
            bit_depth: BitDepth::F16,
            input_colorspace: "Auto-detect".into(),
            output_colorspace: "Raw (No Conversion)".into(),
        }
    );

    // 6. Video -> VideoTab
    let vid = dir.path().join("clip.mp4");
    fs::write(&vid, b"").unwrap();
    assert_eq!(
        suggest_workflow_on_import(&[vid.clone()], &[vid.clone()], false, false, &ov, &det),
        AutoWorkflow::VideoTab {
            output_mode: VideoOutputMode::VideoFile,
        }
    );

    // 7. Mixed media, edit tab preserved, or subsequent drops preserve manual settings
    assert_eq!(
        suggest_workflow_on_import(&[photo.clone(), vid.clone()], &[vid], false, false, &ov, &det),
        AutoWorkflow::NoChange
    );
    assert_eq!(
        suggest_workflow_on_import(&[exr.clone()], &[exr], true, false, &ov, &det),
        AutoWorkflow::NoChange
    );
    assert_eq!(
        suggest_workflow_on_import(&[photo.clone()], &[photo], false, true, &ov, &det),
        AutoWorkflow::NoChange
    );
}
