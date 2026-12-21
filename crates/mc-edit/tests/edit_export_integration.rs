use std::path::Path;
use std::process::Command;
use std::sync::atomic::AtomicBool;

use mc_core::process_utils::configure_command;
use mc_core::settings::ImageFormat;
use mc_core::video_converter::probe_media;
use mc_edit::exporter::{export_joined_video, export_single_shot, EditExportOptions};
use mc_edit::timeline::{MediaSource, QuickEditState};
use mc_native::{
    read_exr_display_window, write_exr, ExrCompression, ExrWriteOptions, ACES_2_0_CG_URI,
};
use tempfile::tempdir;

fn make_test_mp4(path: &Path, duration_secs: f64, color: &str, freq_hz: u32) -> bool {
    let mut cmd = Command::new("ffmpeg");
    configure_command(&mut cmd);
    let status = cmd
        .args([
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            &format!("color=c={color}:s=160x90:r=24:d={duration_secs}"),
            "-f",
            "lavfi",
            "-i",
            &format!("sine=frequency={freq_hz}:sample_rate=48000:duration={duration_secs}"),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
        ])
        .arg(path)
        .status();
    matches!(status, Ok(s) if s.success())
}

#[test]
fn single_pass_join_and_dwaa_exr_shot_export() {
    let dir = tempdir().unwrap();
    let clip_a = dir.path().join("clip_a.mp4");
    let clip_b = dir.path().join("clip_b.mp4");

    if !make_test_mp4(&clip_a, 1.0, "red", 440) || !make_test_mp4(&clip_b, 1.0, "blue", 660) {
        eprintln!("Skipping FFmpeg integration test (ffmpeg unavailable)");
        return;
    }

    let info_a = probe_media("ffmpeg", "", &clip_a).unwrap();
    let info_b = probe_media("ffmpeg", "", &clip_b).unwrap();

    let mut state = QuickEditState::default();
    let id_a = state.add_clip(
        MediaSource::Video(clip_a.clone()),
        Some("sh0010".into()),
        info_a.duration,
        info_a.width,
        info_a.height,
        info_a.fps,
        info_a.has_audio,
    );
    let id_b = state.add_clip(
        MediaSource::Video(clip_b.clone()),
        Some("sh0020".into()),
        info_b.duration,
        info_b.width,
        info_b.height,
        info_b.fps,
        info_b.has_audio,
    );
    assert_eq!(state.clips.len(), 2);

    // Trim clip 0 to [0.0, 0.5] and clip 1 to [0.5, 1.0] => total ~1.0s joined video
    assert!(state.trim_clip_out(id_a, 0.5, true));
    assert!(state.trim_clip_in(id_b, 0.5, true));
    assert!((state.total_duration() - 1.0).abs() < 0.08);

    let cancel = AtomicBool::new(false);
    let joined_path = dir.path().join("joined_out.mp4");
    let opts = EditExportOptions {
        ffmpeg_path: "ffmpeg".into(),
        codec: "libx264".into(),
        crf: 23,
        preset: "ultrafast".into(),
        output_path: joined_path.clone(),
        lossless_cut_copy: false,
        shot_sequence_format: None,
        exr_compression: ExrCompression::Dwaa,
        first_frame_number: 1001,
        target_colorspace: "ACEScg".into(),
        ocio_spec: Some(ACES_2_0_CG_URI.into()),
    };

    let res = export_joined_video(&state, &opts, &cancel, |_, _| {});
    assert!(res.success, "Joined export failed: {:?}", res.error);
    assert!(joined_path.is_file());

    let info = probe_media("ffmpeg", "", &joined_path).unwrap();
    assert_eq!(info.width, 160);
    assert_eq!(info.height, 90);
    assert!(info.has_audio, "Joined export should preserve audio track");
    assert!(
        (info.duration - 1.0).abs() < 0.2,
        "Expected ~1.0s joined duration, got {}",
        info.duration
    );

    // Now export shot 0 as DWAA EXR sequence using native OpenEXR + OCIO
    let exr_out_dir = dir.path().join("shots_exr");
    let exr_opts = EditExportOptions {
        shot_sequence_format: Some(ImageFormat::Exr),
        exr_compression: ExrCompression::Dwaa,
        ..opts
    };
    let exr_res = export_single_shot(&state.clips[0], &exr_out_dir, &exr_opts, &cancel, |_, _| {});
    assert!(exr_res.success, "EXR shot export failed: {:?}", exr_res.error);

    let first_frame = exr_out_dir
        .join(&state.clips[0].name)
        .join(format!("{}.1001.exr", state.clips[0].name));
    assert!(
        first_frame.is_file(),
        "Expected first EXR frame at {}",
        first_frame.display()
    );

    let exr_img = read_exr_display_window(&first_frame).unwrap();
    assert_eq!(exr_img.width, 160);
    assert_eq!(exr_img.height, 90);
    assert_eq!(exr_img.channels, 3);
    assert_eq!(exr_img.header.colorspace.as_deref(), Some("ACEScg"));
    // Pure red sRGB -> ACEScg should have R significantly greater than G and B
    let r = exr_img.pixels[0];
    let g = exr_img.pixels[1];
    let b = exr_img.pixels[2];
    assert!(
        r > 0.3 && r > g * 3.0 && r > b * 3.0,
        "Unexpected ACEScg red pixel: ({r}, {g}, {b})"
    );
}

#[test]
fn image_sequence_joined_mp4_and_single_shot_export() {
    if Command::new("ffmpeg").arg("-version").output().is_err() {
        eprintln!("Skipping FFmpeg integration test (ffmpeg unavailable)");
        return;
    }

    let dir = tempdir().unwrap();
    let mut frames = Vec::new();
    let pixels = vec![0.25f32; 64 * 48 * 3];
    for idx in 1001..=1004 {
        let p = dir.path().join(format!("plate.{idx:04}.exr"));
        write_exr(
            &p,
            64,
            48,
            3,
            &pixels,
            &ExrWriteOptions {
                compression: ExrCompression::Dwaa,
                half_float: true,
                dwa_level: 45.0,
                tile_size: 0,
                generate_mipmaps: false,
                colorspace: Some("ACEScg".into()),
            },
        )
        .unwrap();
        frames.push(p);
    }

    let mut state = QuickEditState::default();
    state.fps = 24.0;
    state.add_clip(
        MediaSource::ImageSequence {
            name: "plate".into(),
            frames: frames.clone(),
            fps: 24.0,
        },
        Some("sh/0010:test".into()), // test shot name sanitization too!
        4.0 / 24.0,
        64,
        48,
        24.0,
        false,
    );

    let cancel = AtomicBool::new(false);
    let joined_path = dir.path().join("seq_joined.mp4");
    let opts = EditExportOptions {
        ffmpeg_path: "ffmpeg".into(),
        codec: "libx264".into(),
        crf: 23,
        preset: "ultrafast".into(),
        output_path: joined_path.clone(),
        lossless_cut_copy: false,
        shot_sequence_format: None,
        exr_compression: ExrCompression::Dwaa,
        first_frame_number: 1001,
        target_colorspace: "ACEScg".into(),
        ocio_spec: Some(ACES_2_0_CG_URI.into()),
    };

    let res = export_joined_video(&state, &opts, &cancel, |_, _| {});
    assert!(res.success, "ImageSequence joined export failed: {:?}", res.error);
    assert!(joined_path.is_file());

    let shot_dir = dir.path().join("shots_seq");
    let shot_mp4 = export_single_shot(&state.clips[0], &shot_dir, &opts, &cancel, |_, _| {});
    assert!(shot_mp4.success, "ImageSequence MP4 shot export failed: {:?}", shot_mp4.error);
    assert!(shot_dir.join("sh_0010_test.mp4").is_file());

    let exr_opts = EditExportOptions {
        shot_sequence_format: Some(ImageFormat::Exr),
        ..opts
    };
    let shot_exr = export_single_shot(&state.clips[0], &shot_dir, &exr_opts, &cancel, |_, _| {});
    assert!(shot_exr.success, "ImageSequence EXR shot export failed: {:?}", shot_exr.error);
    assert!(shot_dir
        .join("sh_0010_test")
        .join("sh_0010_test.1001.exr")
        .is_file());
}
