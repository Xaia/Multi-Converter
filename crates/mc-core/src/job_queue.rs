use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::Arc;
use std::thread;

use chrono::Utc;
use crossbeam_channel::{unbounded, Sender};
use parking_lot::RwLock;
use serde::Serialize;

use crate::image_converter::{
    convert_image_file, convert_sequence_to_video, load_ocio_for_settings, ConversionResult,
};
use crate::settings::{ImageConversionSettings, VideoConversionSettings};
use crate::video_converter::convert_video_file;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
pub enum JobStatus {
    Pending,
    Running,
    Completed,
    Skipped,
    Failed,
    Cancelled,
}

#[derive(Clone)]
pub enum JobPayload {
    Video {
        input_path: PathBuf,
        settings: VideoConversionSettings,
    },
    Image {
        input_path: PathBuf,
        settings: ImageConversionSettings,
    },
    SequenceToMp4 {
        sequence_name: String,
        files: Vec<PathBuf>,
        settings: ImageConversionSettings,
    },
    Custom {
        label: String,
        runner: Arc<dyn Fn(&AtomicBool, &mut dyn FnMut(f32, String)) -> ConversionResult + Send + Sync>,
    },
}

impl JobPayload {
    pub fn display_name(&self) -> String {
        match self {
            Self::Video { input_path, .. } | Self::Image { input_path, .. } => input_path
                .file_name()
                .and_then(|s| s.to_str())
                .unwrap_or("file")
                .to_string(),
            Self::SequenceToMp4 {
                sequence_name,
                files,
                ..
            } => format!("{sequence_name} ({} frames)", files.len()),
            Self::Custom { label, .. } => label.clone(),
        }
    }

    pub fn input_label(&self) -> String {
        match self {
            Self::Video { input_path, .. } | Self::Image { input_path, .. } => {
                input_path.to_string_lossy().to_string()
            }
            Self::SequenceToMp4 { files, .. } => files
                .first()
                .map(|p| p.to_string_lossy().to_string())
                .unwrap_or_default(),
            Self::Custom { label, .. } => label.clone(),
        }
    }
}

#[derive(Debug, Clone, Copy, Default, Serialize)]
pub struct JobSummaryCounts {
    pub total: usize,
    pub pending: usize,
    pub running: usize,
    pub completed: usize,
    pub failed: usize,
    pub skipped: usize,
    pub cancelled: usize,
}

#[derive(Debug, Clone, Serialize)]
pub struct JobSnapshot {
    pub id: u64,
    pub display_name: String,
    pub input_path: String,
    pub status: JobStatus,
    pub progress: f32,
    pub message: String,
    pub output_path: Option<String>,
    pub error: Option<String>,
    pub elapsed_str: String,
    pub started_at: Option<String>,
    pub finished_at: Option<String>,
}

struct JobEntry {
    snapshot: JobSnapshot,
    payload: JobPayload,
    cancel: Arc<AtomicBool>,
}

pub struct JobQueue {
    next_id: AtomicU64,
    entries: Arc<RwLock<HashMap<u64, JobEntry>>>,
    order: Arc<RwLock<Vec<u64>>>,
    tx: Sender<u64>,
}

impl JobQueue {
    pub fn new(workers: usize) -> Self {
        let entries: Arc<RwLock<HashMap<u64, JobEntry>>> = Arc::new(RwLock::new(HashMap::new()));
        let order: Arc<RwLock<Vec<u64>>> = Arc::new(RwLock::new(Vec::new()));
        let (tx, rx) = unbounded::<u64>();

        let worker_count = workers.max(1);
        for _ in 0..worker_count {
            let rx = rx.clone();
            let entries = entries.clone();
            thread::spawn(move || {
                while let Ok(job_id) = rx.recv() {
                    let (payload, cancel) = {
                        let mut map = entries.write();
                        let Some(entry) = map.get_mut(&job_id) else {
                            continue;
                        };
                        if entry.cancel.load(Ordering::Relaxed) {
                            entry.snapshot.status = JobStatus::Cancelled;
                            entry.snapshot.message = "Cancelled by user".into();
                            continue;
                        }
                        entry.snapshot.status = JobStatus::Running;
                        entry.snapshot.message = "Starting...".into();
                        entry.snapshot.started_at = Some(Utc::now().to_rfc3339());
                        (entry.payload.clone(), entry.cancel.clone())
                    };

                    let entries_cb = entries.clone();
                    let mut progress_cb = move |pct: f32, msg: String| {
                        let mut map = entries_cb.write();
                        if let Some(entry) = map.get_mut(&job_id) {
                            entry.snapshot.progress = pct.clamp(0.0, 100.0);
                            entry.snapshot.message = msg;
                        }
                    };

                    let result = match payload {
                        JobPayload::Video {
                            input_path,
                            settings,
                        } => convert_video_file(&input_path, &settings, &cancel, &mut progress_cb),
                        JobPayload::Image {
                            input_path,
                            settings,
                        } => {
                            let clean_out =
                                settings.output_colorspace.replace(" (No Conversion)", "");
                            let needs_ocio = !clean_out.starts_with("Raw")
                                && settings.input_colorspace != clean_out;
                            match load_ocio_for_settings(&settings) {
                                Ok(cfg) => convert_image_file(
                                    &input_path,
                                    &settings,
                                    Some(&cfg),
                                    &cancel,
                                    &mut progress_cb,
                                ),
                                Err(e) if needs_ocio => {
                                    ConversionResult::err(format!("OCIO config error: {e}"), 0.0)
                                }
                                Err(_) => convert_image_file(
                                    &input_path,
                                    &settings,
                                    None,
                                    &cancel,
                                    &mut progress_cb,
                                ),
                            }
                        }
                        JobPayload::SequenceToMp4 {
                            sequence_name,
                            files,
                            settings,
                        } => match load_ocio_for_settings(&settings) {
                            Ok(cfg) => convert_sequence_to_video(
                                &sequence_name,
                                &files,
                                &settings,
                                Some(&cfg),
                                cancel.clone(),
                                &mut progress_cb,
                            ),
                            Err(e) => ConversionResult::err(format!("OCIO config error: {e}"), 0.0),
                        },
                        JobPayload::Custom { runner, .. } => runner(&cancel, &mut progress_cb),
                    };

                    let mut map = entries.write();
                    if let Some(entry) = map.get_mut(&job_id) {
                        entry.snapshot.elapsed_str = result.elapsed_str.clone();
                        entry.snapshot.finished_at = Some(Utc::now().to_rfc3339());
                        entry.snapshot.output_path =
                            result.output_path.map(|p| p.to_string_lossy().to_string());
                        if result.cancelled {
                            entry.snapshot.status = JobStatus::Cancelled;
                            entry.snapshot.error = result.error;
                            entry.snapshot.message = "Cancelled by user".into();
                        } else if result.success && result.skipped {
                            entry.snapshot.status = JobStatus::Skipped;
                            entry.snapshot.progress = 100.0;
                            entry.snapshot.message = "Skipped existing".into();
                        } else if result.success {
                            entry.snapshot.status = JobStatus::Completed;
                            entry.snapshot.progress = 100.0;
                            entry.snapshot.message = format!("Done ({})", result.elapsed_str);
                        } else {
                            entry.snapshot.status = JobStatus::Failed;
                            entry.snapshot.error = result.error.clone();
                            entry.snapshot.message =
                                result.error.unwrap_or_else(|| "Unknown error".into());
                        }
                    }
                }
            });
        }

        Self {
            next_id: AtomicU64::new(1),
            entries,
            order,
            tx,
        }
    }

    pub fn enqueue(&self, payload: JobPayload) -> u64 {
        let id = self.next_id.fetch_add(1, Ordering::Relaxed);
        let snap = JobSnapshot {
            id,
            display_name: payload.display_name(),
            input_path: payload.input_label(),
            status: JobStatus::Pending,
            progress: 0.0,
            message: "Pending".into(),
            output_path: None,
            error: None,
            elapsed_str: String::new(),
            started_at: None,
            finished_at: None,
        };
        let entry = JobEntry {
            snapshot: snap,
            payload,
            cancel: Arc::new(AtomicBool::new(false)),
        };
        self.entries.write().insert(id, entry);
        self.order.write().push(id);
        let _ = self.tx.send(id);
        id
    }

    pub fn cancel_job(&self, id: u64) {
        if let Some(entry) = self.entries.write().get_mut(&id) {
            entry.cancel.store(true, Ordering::Relaxed);
            if entry.snapshot.status == JobStatus::Pending {
                entry.snapshot.status = JobStatus::Cancelled;
                entry.snapshot.message = "Cancelled by user".into();
            }
        }
    }

    pub fn cancel_all(&self) {
        let mut map = self.entries.write();
        for entry in map.values_mut() {
            if matches!(entry.snapshot.status, JobStatus::Pending | JobStatus::Running) {
                entry.cancel.store(true, Ordering::Relaxed);
                if entry.snapshot.status == JobStatus::Pending {
                    entry.snapshot.status = JobStatus::Cancelled;
                    entry.snapshot.message = "Cancelled by user".into();
                }
            }
        }
    }

    pub fn retry_job(&self, id: u64) -> Option<u64> {
        let payload = {
            let map = self.entries.read();
            map.get(&id).map(|e| e.payload.clone())
        }?;
        Some(self.enqueue(payload))
    }

    pub fn retry_failed(&self) -> usize {
        let failed_payloads: Vec<JobPayload> = {
            let map = self.entries.read();
            let ord = self.order.read();
            ord.iter()
                .filter_map(|id| map.get(id))
                .filter(|e| matches!(e.snapshot.status, JobStatus::Failed | JobStatus::Cancelled))
                .map(|e| e.payload.clone())
                .collect()
        };
        let count = failed_payloads.len();
        for p in failed_payloads {
            self.enqueue(p);
        }
        count
    }

    pub fn clear_finished(&self) {
        let mut map = self.entries.write();
        let mut ord = self.order.write();
        ord.retain(|id| {
            let keep = map
                .get(id)
                .map(|e| matches!(e.snapshot.status, JobStatus::Pending | JobStatus::Running))
                .unwrap_or(false);
            if !keep {
                map.remove(id);
            }
            keep
        });
    }

    pub fn snapshots(&self) -> Vec<JobSnapshot> {
        let map = self.entries.read();
        let ord = self.order.read();
        ord.iter()
            .filter_map(|id| map.get(id).map(|e| e.snapshot.clone()))
            .collect()
    }

    pub fn is_busy(&self) -> bool {
        self.entries
            .read()
            .values()
            .any(|e| matches!(e.snapshot.status, JobStatus::Pending | JobStatus::Running))
    }

    pub fn overall_progress(&self) -> f32 {
        let snaps = self.snapshots();
        if snaps.is_empty() {
            return 0.0;
        }
        snaps.iter().map(|s| s.progress).sum::<f32>() / snaps.len() as f32
    }

    pub fn summary_counts(&self) -> JobSummaryCounts {
        let map = self.entries.read();
        let mut c = JobSummaryCounts {
            total: map.len(),
            ..Default::default()
        };
        for e in map.values() {
            match e.snapshot.status {
                JobStatus::Pending => c.pending += 1,
                JobStatus::Running => c.running += 1,
                JobStatus::Completed => c.completed += 1,
                JobStatus::Failed => c.failed += 1,
                JobStatus::Skipped => c.skipped += 1,
                JobStatus::Cancelled => c.cancelled += 1,
            }
        }
        c
    }

    pub fn export_report_json(&self, path: &Path) -> anyhow::Result<()> {
        #[derive(Serialize)]
        struct Report {
            app_version: &'static str,
            generated_at: String,
            summary: JobSummaryCounts,
            jobs: Vec<JobSnapshot>,
        }
        let report = Report {
            app_version: env!("CARGO_PKG_VERSION"),
            generated_at: Utc::now().to_rfc3339(),
            summary: self.summary_counts(),
            jobs: self.snapshots(),
        };
        std::fs::write(path, serde_json::to_string_pretty(&report)?)?;
        Ok(())
    }

    pub fn export_report_csv(&self, path: &Path) -> anyhow::Result<()> {
        let mut wtr = csv::Writer::from_path(path)?;
        for j in self.snapshots() {
            wtr.serialize(j)?;
        }
        wtr.flush()?;
        Ok(())
    }
}
