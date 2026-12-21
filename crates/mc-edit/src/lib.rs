pub mod exporter;
pub mod playback;
pub mod shot_naming;
pub mod timeline;

#[cfg(test)]
mod tests {
    use std::path::PathBuf;

    use crate::exporter::{build_single_pass_join_args, EditExportOptions};
    use crate::shot_naming::{preview_shot_names, resolve_shot_names};
    use crate::timeline::{AutoSplitMode, MediaSource, QuickEditState};

    #[test]
    fn sequential_shot_naming_matches_studio_pattern() {
        let names = resolve_shot_names("sh0010", "sh0020", 5, true);
        assert_eq!(names, vec!["sh0010", "sh0020", "sh0030", "sh0040", "sh0050"]);
        assert_eq!(
            preview_shot_names("sh0010", "sh0020", 10, true, 3),
            "sh0010, sh0020, sh0030 … sh0100"
        );
    }

    #[test]
    fn quick_edit_trim_split_reorder_and_undo_redo() {
        let mut st = QuickEditState::default();
        let a = st.add_clip(
            MediaSource::Video(PathBuf::from("take_a.mp4")),
            Some("take_a".into()),
            10.0,
            1920,
            1080,
            24.0,
            true,
        );
        let b = st.add_clip(
            MediaSource::Video(PathBuf::from("take_b.mp4")),
            Some("take_b".into()),
            6.0,
            1920,
            1080,
            24.0,
            false,
        );
        assert!((st.total_duration() - 16.0).abs() < 1e-6);

        // Trim both left & right handles of clip A
        assert!(st.trim_clip_in(a, 2.0, true));
        assert!(st.trim_clip_out(a, 8.0, true));
        assert!((st.clips[0].duration() - 6.0).abs() < 1e-6);

        // Split clip A at timeline t=3.0 (source_t=5.0)
        st.playhead = 3.0;
        let (_left, right) = st.split_at_playhead().unwrap();
        assert_eq!(st.clips.len(), 3);
        assert!((st.clips[0].duration() - 3.0).abs() < 1e-6);
        assert!((st.clips[1].duration() - 3.0).abs() < 1e-6);
        assert_eq!(st.clips[1].id, right);

        // Reorder and undo back
        assert!(st.reorder_clip(2, 0));
        assert_eq!(st.clips[0].id, b);
        assert!(st.undo());
        assert_eq!(st.clips[2].id, b);
        assert!(st.redo());
        assert_eq!(st.clips[0].id, b);

        // Build single-pass filter_complex (mixed audio + silent clip -> anullsrc)
        let mut opts = EditExportOptions::default();
        opts.output_path = PathBuf::from("out.mp4");
        let (args, dur) = build_single_pass_join_args(&st, &opts).unwrap();
        assert!((dur - 12.0).abs() < 1e-3);
        let fc_idx = args.iter().position(|x| x == "-filter_complex").unwrap();
        let fc = &args[fc_idx + 1];
        assert!(fc.contains("anullsrc"));
        assert!(fc.contains("concat=n=3:v=1:a=1"));
    }

    #[test]
    fn auto_split_into_shots_replaces_take_with_named_shots() {
        let mut st = QuickEditState::default();
        st.add_clip(
            MediaSource::Video(PathBuf::from("master.mp4")),
            Some("master".into()),
            10.0,
            1920,
            1080,
            24.0,
            true,
        );
        let created = st.auto_split_into_shots(
            "sh0010",
            "sh0020",
            4,
            true,
            AutoSplitMode::FillEvenly,
        );
        assert_eq!(created, 4);
        assert_eq!(st.clips.len(), 4);
        assert_eq!(st.clips[0].name, "sh0010");
        assert_eq!(st.clips[3].name, "sh0040");
        assert!((st.clips[0].duration() - 2.5).abs() < 1e-4);
    }
}
