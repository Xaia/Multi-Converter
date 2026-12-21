use std::path::PathBuf;

use serde::{Deserialize, Serialize};

use crate::shot_naming::resolve_shot_names;

pub const MIN_CLIP_DURATION: f64 = 0.04;

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub enum MediaSource {
    Video(PathBuf),
    ImageSequence {
        name: String,
        frames: Vec<PathBuf>,
        fps: f64,
    },
}

impl MediaSource {
    pub fn display_label(&self) -> String {
        match self {
            Self::Video(p) => p
                .file_name()
                .and_then(|s| s.to_str())
                .unwrap_or("clip")
                .to_string(),
            Self::ImageSequence { name, frames, .. } => {
                format!("{name} ({}f)", frames.len())
            }
        }
    }

    pub fn stem(&self) -> String {
        match self {
            Self::Video(p) => p
                .file_stem()
                .and_then(|s| s.to_str())
                .unwrap_or("clip")
                .to_string(),
            Self::ImageSequence { name, .. } => name.clone(),
        }
    }

    pub fn parent_dir(&self) -> Option<PathBuf> {
        match self {
            Self::Video(p) => p.parent().map(PathBuf::from),
            Self::ImageSequence { frames, .. } => {
                frames.first().and_then(|p| p.parent()).map(PathBuf::from)
            }
        }
    }

    pub fn cache_key(&self) -> String {
        match self {
            Self::Video(p) => p.to_string_lossy().to_string(),
            Self::ImageSequence { name, frames, .. } => {
                let first = frames
                    .first()
                    .map(|p| p.to_string_lossy().to_string())
                    .unwrap_or_default();
                format!("seq:{name}:{first}:{}", frames.len())
            }
        }
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ClipItem {
    pub id: u64,
    pub source: MediaSource,
    pub name: String,
    pub source_in: f64,
    pub source_out: f64,
    pub source_duration: f64,
    pub width: u32,
    pub height: u32,
    pub fps: f64,
    pub has_audio: bool,
    pub color_index: usize,
}

impl ClipItem {
    pub fn duration(&self) -> f64 {
        (self.source_out - self.source_in).max(MIN_CLIP_DURATION)
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AutoSplitMode {
    FramesPerShot(u32),
    SecondsPerShot(u32),
    FillEvenly,
}

#[derive(Debug, Clone)]
struct TimelineSnapshot {
    clips: Vec<ClipItem>,
    selected_id: Option<u64>,
    sequence_out: Option<f64>,
}

#[derive(Debug, Clone)]
pub struct QuickEditState {
    next_clip_id: u64,
    pub fps: f64,
    pub clips: Vec<ClipItem>,
    pub selected_id: Option<u64>,
    pub playhead: f64,
    pub sequence_out: Option<f64>,
    undo_stack: Vec<TimelineSnapshot>,
    redo_stack: Vec<TimelineSnapshot>,
}

impl Default for QuickEditState {
    fn default() -> Self {
        Self {
            next_clip_id: 1,
            fps: 24.0,
            clips: Vec::new(),
            selected_id: None,
            playhead: 0.0,
            sequence_out: None,
            undo_stack: Vec::new(),
            redo_stack: Vec::new(),
        }
    }
}

impl QuickEditState {
    pub fn push_undo(&mut self) {
        self.undo_stack.push(TimelineSnapshot {
            clips: self.clips.clone(),
            selected_id: self.selected_id,
            sequence_out: self.sequence_out,
        });
        if self.undo_stack.len() > 64 {
            self.undo_stack.remove(0);
        }
        self.redo_stack.clear();
    }

    pub fn can_undo(&self) -> bool {
        !self.undo_stack.is_empty()
    }

    pub fn can_redo(&self) -> bool {
        !self.redo_stack.is_empty()
    }

    pub fn undo(&mut self) -> bool {
        let Some(prev) = self.undo_stack.pop() else {
            return false;
        };
        self.redo_stack.push(TimelineSnapshot {
            clips: self.clips.clone(),
            selected_id: self.selected_id,
            sequence_out: self.sequence_out,
        });
        self.clips = prev.clips;
        self.selected_id = prev.selected_id;
        self.sequence_out = prev.sequence_out;
        self.clamp_bounds();
        true
    }

    pub fn redo(&mut self) -> bool {
        let Some(next) = self.redo_stack.pop() else {
            return false;
        };
        self.undo_stack.push(TimelineSnapshot {
            clips: self.clips.clone(),
            selected_id: self.selected_id,
            sequence_out: self.sequence_out,
        });
        self.clips = next.clips;
        self.selected_id = next.selected_id;
        self.sequence_out = next.sequence_out;
        self.clamp_bounds();
        true
    }

    pub fn total_duration(&self) -> f64 {
        self.clips.iter().map(|c| c.duration()).sum()
    }

    pub fn export_duration(&self) -> f64 {
        let total = self.total_duration();
        match self.sequence_out {
            Some(out) if out > 0.0 => out.min(total),
            _ => total,
        }
    }

    fn clamp_bounds(&mut self) {
        let total = self.total_duration();
        if total <= 0.0 {
            self.sequence_out = None;
            self.playhead = 0.0;
        } else {
            if let Some(out) = self.sequence_out {
                if out >= total - 0.005 {
                    self.sequence_out = None;
                } else {
                    self.sequence_out = Some(out.clamp(MIN_CLIP_DURATION, total));
                }
            }
            self.playhead = self.playhead.clamp(0.0, self.export_duration());
        }
        if let Some(sel) = self.selected_id {
            if !self.clips.iter().any(|c| c.id == sel) {
                self.selected_id = self.clips.first().map(|c| c.id);
            }
        }
    }

    #[allow(clippy::too_many_arguments)]
    pub fn add_clip(
        &mut self,
        source: MediaSource,
        name: Option<String>,
        duration: f64,
        width: u32,
        height: u32,
        fps: f64,
        has_audio: bool,
    ) -> u64 {
        self.push_undo();
        let id = self.next_clip_id;
        self.next_clip_id += 1;
        let dur = duration.max(MIN_CLIP_DURATION);
        let color_index = self.clips.len() % 6;
        let clip_name = name.unwrap_or_else(|| source.stem());
        if self.clips.is_empty() && fps > 0.0 {
            self.fps = fps;
        }
        self.clips.push(ClipItem {
            id,
            source,
            name: clip_name,
            source_in: 0.0,
            source_out: dur,
            source_duration: dur,
            width,
            height,
            fps: if fps > 0.0 { fps } else { self.fps },
            has_audio,
            color_index,
        });
        if self.selected_id.is_none() {
            self.selected_id = Some(id);
        }
        self.clamp_bounds();
        id
    }

    pub fn clear(&mut self) {
        if self.clips.is_empty() {
            return;
        }
        self.push_undo();
        self.clips.clear();
        self.selected_id = None;
        self.sequence_out = None;
        self.playhead = 0.0;
    }

    pub fn remove_clip(&mut self, id: u64) -> bool {
        let Some(pos) = self.clips.iter().position(|c| c.id == id) else {
            return false;
        };
        self.push_undo();
        self.clips.remove(pos);
        self.clamp_bounds();
        true
    }

    pub fn reorder_clip(&mut self, from: usize, to: usize) -> bool {
        if from >= self.clips.len() || to >= self.clips.len() || from == to {
            return false;
        }
        self.push_undo();
        let item = self.clips.remove(from);
        self.clips.insert(to, item);
        self.clamp_bounds();
        true
    }

    pub fn trim_clip_in(&mut self, id: u64, new_in: f64, record_undo: bool) -> bool {
        let Some(clip) = self.clips.iter().find(|c| c.id == id) else {
            return false;
        };
        let clamped = new_in.clamp(0.0, (clip.source_out - MIN_CLIP_DURATION).max(0.0));
        if (clamped - clip.source_in).abs() < 1e-4 {
            return false;
        }
        if record_undo {
            self.push_undo();
        }
        if let Some(c) = self.clips.iter_mut().find(|c| c.id == id) {
            c.source_in = clamped;
        }
        self.clamp_bounds();
        true
    }

    pub fn trim_clip_out(&mut self, id: u64, new_out: f64, record_undo: bool) -> bool {
        let Some(clip) = self.clips.iter().find(|c| c.id == id) else {
            return false;
        };
        let clamped = new_out.clamp(
            (clip.source_in + MIN_CLIP_DURATION).min(clip.source_duration),
            clip.source_duration,
        );
        if (clamped - clip.source_out).abs() < 1e-4 {
            return false;
        }
        if record_undo {
            self.push_undo();
        }
        if let Some(c) = self.clips.iter_mut().find(|c| c.id == id) {
            c.source_out = clamped;
        }
        self.clamp_bounds();
        true
    }

    pub fn set_sequence_out(&mut self, time: Option<f64>, record_undo: bool) {
        if record_undo {
            self.push_undo();
        }
        self.sequence_out = time;
        self.clamp_bounds();
    }

    /// Split whichever clip is under `self.playhead` into two trimmed clips.
    pub fn split_at_playhead(&mut self) -> Option<(u64, u64)> {
        let (idx, clip, local_src_t) = self.resolve_clip_at(self.playhead)?;
        let left_dur = local_src_t - clip.source_in;
        let right_dur = clip.source_out - local_src_t;
        if left_dur < MIN_CLIP_DURATION || right_dur < MIN_CLIP_DURATION {
            return None;
        }

        let left_id = clip.id;
        let mut right_clip = clip.clone();
        self.push_undo();

        let right_id = self.next_clip_id;
        self.next_clip_id += 1;
        right_clip.id = right_id;
        right_clip.source_in = local_src_t;
        right_clip.name = format!("{}_2", right_clip.name);
        right_clip.color_index = (right_clip.color_index + 1) % 6;

        self.clips[idx].source_out = local_src_t;
        self.clips.insert(idx + 1, right_clip);
        self.selected_id = Some(right_id);
        self.clamp_bounds();
        Some((left_id, right_id))
    }

    /// Split the selected (or first) clip into sequential named shots (`sh0010`, `sh0020`, ...).
    pub fn auto_split_into_shots(
        &mut self,
        first_name: &str,
        second_name: &str,
        count: usize,
        use_prefix: bool,
        mode: AutoSplitMode,
    ) -> usize {
        let target_idx = self
            .selected_id
            .and_then(|id| self.clips.iter().position(|c| c.id == id))
            .or_else(|| if self.clips.is_empty() { None } else { Some(0) });
        let Some(idx) = target_idx else {
            return 0;
        };

        let base = self.clips[idx].clone();
        let avail = base.duration();
        let names = resolve_shot_names(first_name, second_name, count.max(1), use_prefix);
        let shot_len = match mode {
            AutoSplitMode::FramesPerShot(f) => (f.max(1) as f64) / base.fps.max(1.0),
            AutoSplitMode::SecondsPerShot(s) => s.max(1) as f64,
            AutoSplitMode::FillEvenly => (avail / names.len() as f64).max(MIN_CLIP_DURATION),
        };

        let mut new_clips = Vec::new();
        let mut cursor = base.source_in;
        for (i, name) in names.into_iter().enumerate() {
            if cursor >= base.source_out - MIN_CLIP_DURATION {
                break;
            }
            let end = (cursor + shot_len).min(base.source_out);
            if end - cursor < MIN_CLIP_DURATION {
                break;
            }
            let id = self.next_clip_id;
            self.next_clip_id += 1;
            new_clips.push(ClipItem {
                id,
                source: base.source.clone(),
                name,
                source_in: cursor,
                source_out: end,
                source_duration: base.source_duration,
                width: base.width,
                height: base.height,
                fps: base.fps,
                has_audio: base.has_audio,
                color_index: (base.color_index + i) % 6,
            });
            cursor = end;
        }

        if new_clips.is_empty() {
            return 0;
        }

        let created = new_clips.len();
        self.push_undo();
        self.clips.splice(idx..=idx, new_clips);
        self.selected_id = Some(self.clips[idx].id);
        self.clamp_bounds();
        created
    }

    pub fn clip_start_time(&self, index: usize) -> f64 {
        self.clips[..index.min(self.clips.len())]
            .iter()
            .map(|c| c.duration())
            .sum()
    }

    /// Map a timeline timestamp to `(clip_index, &ClipItem, source_time_seconds)`.
    pub fn resolve_clip_at(&self, timeline_time: f64) -> Option<(usize, &ClipItem, f64)> {
        if self.clips.is_empty() {
            return None;
        }
        let t = timeline_time.clamp(0.0, self.total_duration());
        let mut acc = 0.0;
        for (i, clip) in self.clips.iter().enumerate() {
            let dur = clip.duration();
            if t < acc + dur || i + 1 == self.clips.len() {
                let offset = (t - acc).clamp(0.0, dur);
                return Some((i, clip, (clip.source_in + offset).min(clip.source_out)));
            }
            acc += dur;
        }
        None
    }

    pub fn selected_clip(&self) -> Option<&ClipItem> {
        self.selected_id
            .and_then(|id| self.clips.iter().find(|c| c.id == id))
    }

    pub fn selected_clip_mut(&mut self) -> Option<&mut ClipItem> {
        let id = self.selected_id?;
        self.clips.iter_mut().find(|c| c.id == id)
    }

    pub fn step_frames(&mut self, delta_frames: i32) {
        let dt = (delta_frames as f64) / self.fps.max(1.0);
        self.playhead = (self.playhead + dt).clamp(0.0, self.export_duration());
    }

    pub fn jump_prev_clip(&mut self) {
        let mut prev_start = 0.0;
        let mut acc = 0.0;
        for clip in &self.clips {
            if acc < self.playhead - 0.02 {
                prev_start = acc;
            }
            acc += clip.duration();
        }
        self.playhead = prev_start;
    }

    pub fn jump_next_clip(&mut self) {
        let mut acc = 0.0;
        for clip in &self.clips {
            if acc > self.playhead + 0.02 {
                self.playhead = acc.min(self.export_duration());
                return;
            }
            acc += clip.duration();
        }
        self.playhead = self.export_duration();
    }
}
