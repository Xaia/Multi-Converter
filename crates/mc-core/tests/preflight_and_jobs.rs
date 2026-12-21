use std::path::PathBuf;

use mc_core::preflight::{run_preflight_image, run_preflight_video};
use mc_core::settings::{
    ImageConversionSettings, ImageOutputMode, SequenceGapPolicy, SequenceRangeMode,
    VideoConversionSettings,
};
use tempfile::tempdir;

#[test]
fn preflight_catches_invalid_clip_ranges_and_missing_ocio() {
    let dir = tempdir().unwrap();
    let dummy_vid = dir.path().join("take.mp4");
    std::fs::write(&dummy_vid, b"not-empty").unwrap();

    let mut vs = VideoConversionSettings::default();
    vs.sequence_range_mode = SequenceRangeMode::TimeRange;
    vs.sequence_start_time = 5.0;
    vs.sequence_end_time = 2.0;
    let rep = run_preflight_video(&[dummy_vid.clone()], &vs);
    assert!(rep.has_errors(), "Invalid time range should be a blocking error");

    let mut iset = ImageConversionSettings::default();
    iset.output_colorspace = "ACEScg".into();
    let rep_img = run_preflight_image(&[dummy_vid], &iset, false);
    assert!(
        rep_img.has_errors(),
        "Missing OCIO for non-Raw output should be a blocking error"
    );

    // Sequence gap check under Fail vs Continue
    let f1 = dir.path().join("shot.1001.exr");
    let f3 = dir.path().join("shot.1003.exr");
    std::fs::write(&f1, b"x").unwrap();
    std::fs::write(&f3, b"x").unwrap();
    let seq_files: Vec<PathBuf> = vec![f1, f3];

    let mut seq_set = ImageConversionSettings::default();
    seq_set.output_mode = ImageOutputMode::SequenceToMp4;
    seq_set.sequence_gap_policy = SequenceGapPolicy::Fail;
    let fail_rep = run_preflight_image(&seq_files, &seq_set, true);
    assert!(fail_rep.has_errors(), "Gap under Fail policy should error");

    seq_set.sequence_gap_policy = SequenceGapPolicy::Continue;
    let warn_rep = run_preflight_image(&seq_files, &seq_set, true);
    assert!(warn_rep.has_warnings(), "Gap under Continue policy should warn");
}
