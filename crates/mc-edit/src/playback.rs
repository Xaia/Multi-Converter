use std::collections::{HashMap, VecDeque};
use std::io::Read;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU32, AtomicU64, Ordering};
use std::sync::Arc;
use std::thread;
use std::time::{Duration, Instant};

use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use mc_core::image_io::{read_image_f32, FloatImage};
use mc_core::process_utils::configure_command;
use mc_native::OcioConfig;
use parking_lot::{Mutex, RwLock};
use ringbuf::traits::{Consumer, Observer, Producer, Split};
use ringbuf::HeapRb;

use crate::timeline::{ClipItem, MediaSource, QuickEditState};

#[derive(Debug, Clone)]
pub struct DecodedFrame {
    pub width: u32,
    pub height: u32,
    /// Interleaved RGBA u8 (display-ready or linear-preview ready).
    pub rgba: Arc<Vec<u8>>,
    pub timeline_time: f64,
    pub clip_id: u64,
    /// True if frame pixels are raw linear EXR-originated (so GPU OCIO LUT can be applied).
    pub is_scene_linear: bool,
}

#[derive(Debug, Clone, Default)]
pub struct ClipMediaPreview {
    pub waveform: Vec<f32>,
    pub thumbnails: Vec<DecodedFrame>,
}

struct AudioEngine {
    _stream: cpal::Stream,
    sample_rate: u32,
    channels: usize,
    playing: Arc<AtomicBool>,
    muted: Arc<AtomicBool>,
    volume_bits: Arc<AtomicU32>,
    played_frames: Arc<AtomicU64>,
    producer: Arc<Mutex<ringbuf::HeapProd<f32>>>,
    clear_flag: Arc<AtomicBool>,
}

impl AudioEngine {
    fn try_new() -> Option<Self> {
        let host = cpal::default_host();
        let device = host.default_output_device()?;
        let config = device.default_output_config().ok()?;
        let sample_rate = config.sample_rate().0;
        let channels = config.channels().max(1) as usize;

        // ~2 seconds of stereo f32 audio ring buffer
        let rb = HeapRb::<f32>::new((sample_rate as usize) * channels * 2);
        let (prod, mut cons) = rb.split();

        let playing = Arc::new(AtomicBool::new(false));
        let muted = Arc::new(AtomicBool::new(false));
        let volume_bits = Arc::new(AtomicU32::new(1.0f32.to_bits()));
        let played_frames = Arc::new(AtomicU64::new(0));
        let clear_flag = Arc::new(AtomicBool::new(false));

        let p_cb = playing.clone();
        let m_cb = muted.clone();
        let v_cb = volume_bits.clone();
        let pf_cb = played_frames.clone();
        let cl_cb = clear_flag.clone();

        let stream_cfg: cpal::StreamConfig = config.clone().into();
        let err_fn = |err| tracing::warn!("cpal audio stream error: {err}");

        let stream = match config.sample_format() {
            cpal::SampleFormat::F32 => device.build_output_stream(
                &stream_cfg,
                move |data: &mut [f32], _| {
                    if cl_cb.swap(false, Ordering::AcqRel) {
                        cons.clear();
                    }
                    if !p_cb.load(Ordering::Relaxed) {
                        data.fill(0.0);
                        return;
                    }
                    let vol = if m_cb.load(Ordering::Relaxed) {
                        0.0
                    } else {
                        f32::from_bits(v_cb.load(Ordering::Relaxed))
                    };
                    let mut frames_consumed = 0u64;
                    for frame in data.chunks_mut(channels) {
                        if cons.occupied_len() >= channels {
                            for sample in frame.iter_mut() {
                                *sample = cons.try_pop().unwrap_or(0.0) * vol;
                            }
                            frames_consumed += 1;
                        } else {
                            frame.fill(0.0);
                        }
                    }
                    pf_cb.fetch_add(frames_consumed, Ordering::Relaxed);
                },
                err_fn,
                None,
            ),
            cpal::SampleFormat::I16 => device.build_output_stream(
                &stream_cfg,
                move |data: &mut [i16], _| {
                    if cl_cb.swap(false, Ordering::AcqRel) {
                        cons.clear();
                    }
                    if !p_cb.load(Ordering::Relaxed) {
                        data.fill(0);
                        return;
                    }
                    let vol = if m_cb.load(Ordering::Relaxed) {
                        0.0
                    } else {
                        f32::from_bits(v_cb.load(Ordering::Relaxed))
                    };
                    let mut frames_consumed = 0u64;
                    for frame in data.chunks_mut(channels) {
                        if cons.occupied_len() >= channels {
                            for sample in frame.iter_mut() {
                                let v = (cons.try_pop().unwrap_or(0.0) * vol).clamp(-1.0, 1.0);
                                *sample = (v * i16::MAX as f32) as i16;
                            }
                            frames_consumed += 1;
                        } else {
                            frame.fill(0);
                        }
                    }
                    pf_cb.fetch_add(frames_consumed, Ordering::Relaxed);
                },
                err_fn,
                None,
            ),
            cpal::SampleFormat::U16 => device.build_output_stream(
                &stream_cfg,
                move |data: &mut [u16], _| {
                    if cl_cb.swap(false, Ordering::AcqRel) {
                        cons.clear();
                    }
                    if !p_cb.load(Ordering::Relaxed) {
                        data.fill(u16::MAX / 2);
                        return;
                    }
                    let vol = if m_cb.load(Ordering::Relaxed) {
                        0.0
                    } else {
                        f32::from_bits(v_cb.load(Ordering::Relaxed))
                    };
                    let mut frames_consumed = 0u64;
                    for frame in data.chunks_mut(channels) {
                        if cons.occupied_len() >= channels {
                            for sample in frame.iter_mut() {
                                let v = (cons.try_pop().unwrap_or(0.0) * vol).clamp(-1.0, 1.0);
                                *sample = ((v * 0.5 + 0.5) * u16::MAX as f32) as u16;
                            }
                            frames_consumed += 1;
                        } else {
                            frame.fill(u16::MAX / 2);
                        }
                    }
                    pf_cb.fetch_add(frames_consumed, Ordering::Relaxed);
                },
                err_fn,
                None,
            ),
            _ => return None,
        }
        .ok()?;

        stream.play().ok()?;

        Some(Self {
            _stream: stream,
            sample_rate,
            channels,
            playing,
            muted,
            volume_bits,
            played_frames,
            producer: Arc::new(Mutex::new(prod)),
            clear_flag,
        })
    }

    fn reset_clock(&self) {
        self.played_frames.store(0, Ordering::Release);
        self.clear_flag.store(true, Ordering::Release);
    }

    fn elapsed_audio_secs(&self) -> f64 {
        let frames = self.played_frames.load(Ordering::Acquire);
        (frames as f64) / (self.sample_rate.max(1) as f64)
    }
}

/// Real-time A/V playback & frame-cache controller for the Quick-Edit tab.
pub struct EditPlaybackEngine {
    ffmpeg_path: String,
    preview_width: u32,
    audio: Option<AudioEngine>,
    playing: bool,
    play_anchor_timeline: f64,
    play_anchor_instant: Instant,
    use_audio_clock: bool,
    generation: Arc<AtomicU64>,
    current_frame: Arc<RwLock<Option<DecodedFrame>>>,
    frame_ring: Arc<Mutex<VecDeque<DecodedFrame>>>,
    previews: Arc<RwLock<HashMap<String, ClipMediaPreview>>>,
    previews_in_flight: Arc<Mutex<HashMap<String, bool>>>,
    ocio_config: Arc<RwLock<Option<OcioConfig>>>,
    preview_display: Arc<RwLock<String>>,
}

impl EditPlaybackEngine {
    pub fn new(ffmpeg_path: impl Into<String>) -> Self {
        Self {
            ffmpeg_path: ffmpeg_path.into(),
            preview_width: 960,
            audio: AudioEngine::try_new(),
            playing: false,
            play_anchor_timeline: 0.0,
            play_anchor_instant: Instant::now(),
            use_audio_clock: false,
            generation: Arc::new(AtomicU64::new(1)),
            current_frame: Arc::new(RwLock::new(None)),
            frame_ring: Arc::new(Mutex::new(VecDeque::with_capacity(96))),
            previews: Arc::new(RwLock::new(HashMap::new())),
            previews_in_flight: Arc::new(Mutex::new(HashMap::new())),
            ocio_config: Arc::new(RwLock::new(None)),
            preview_display: Arc::new(RwLock::new("sRGB - Display".into())),
        }
    }

    /// Update the active OCIO config and preview display used for full-precision f32 EXR decoding.
    /// Returns `true` if either changed (and clears buffered frames so the next seek re-renders).
    pub fn set_ocio_preview(&self, ocio: Option<&OcioConfig>, display: &str) -> bool {
        let new_spec = ocio.map(|c| c.source_spec().to_string());
        let old_spec = self
            .ocio_config
            .read()
            .as_ref()
            .map(|c| c.source_spec().to_string());
        let old_disp = self.preview_display.read().clone();
        if old_spec == new_spec && old_disp == display {
            return false;
        }
        *self.ocio_config.write() = ocio.cloned();
        *self.preview_display.write() = display.to_string();
        self.frame_ring.lock().clear();
        true
    }

    pub fn is_preview_ready(&self, source: &MediaSource) -> bool {
        self.previews.read().contains_key(&source.cache_key())
    }

    pub fn set_ffmpeg_path(&mut self, path: impl Into<String>) {
        let p = path.into();
        if !p.trim().is_empty() {
            self.ffmpeg_path = p;
        }
    }

    pub fn is_playing(&self) -> bool {
        self.playing
    }

    pub fn set_muted(&self, muted: bool) {
        if let Some(a) = &self.audio {
            a.muted.store(muted, Ordering::Relaxed);
        }
    }

    pub fn set_volume(&self, vol: f32) {
        if let Some(a) = &self.audio {
            a.volume_bits
                .store(vol.clamp(0.0, 1.5).to_bits(), Ordering::Relaxed);
        }
    }

    pub fn current_frame(&self) -> Option<DecodedFrame> {
        self.current_frame.read().clone()
    }

    pub fn get_clip_preview(&self, source: &MediaSource) -> Option<ClipMediaPreview> {
        self.previews.read().get(&source.cache_key()).cloned()
    }

    /// Kick off background waveform + thumbnail extraction once per clip source.
    pub fn ensure_clip_preview(&self, clip: &ClipItem) {
        let key = clip.source.cache_key();
        if self.previews.read().contains_key(&key) {
            return;
        }
        {
            let mut inflight = self.previews_in_flight.lock();
            if inflight.contains_key(&key) {
                return;
            }
            inflight.insert(key.clone(), true);
        }

        let ffmpeg = self.ffmpeg_path.clone();
        let source = clip.source.clone();
        let duration = clip.source_duration;
        let has_audio = clip.has_audio;
        let previews = self.previews.clone();
        let inflight = self.previews_in_flight.clone();
        let ocio_cfg = self.ocio_config.read().clone();
        let disp_name = self.preview_display.read().clone();

        thread::spawn(move || {
            let mut preview = ClipMediaPreview::default();
            match &source {
                MediaSource::Video(path) => {
                    if has_audio {
                        preview.waveform = extract_waveform_peaks(&ffmpeg, path, 96);
                    }
                    preview.thumbnails = extract_video_thumbnails(&ffmpeg, path, duration, 6);
                }
                MediaSource::ImageSequence { frames, .. } => {
                    let count = frames.len().min(6);
                    let thumb_disp = if disp_name == "Off (Raw)" {
                        "sRGB - Display"
                    } else {
                        disp_name.as_str()
                    };
                    for i in 0..count {
                        let idx = if count <= 1 {
                            0
                        } else {
                            i * (frames.len() - 1) / (count - 1)
                        };
                        let frame_path = &frames[idx];
                        let is_exr = frame_path
                            .extension()
                            .and_then(|e| e.to_str())
                            .map(|e| e.eq_ignore_ascii_case("exr"))
                            .unwrap_or(false);
                        if let Ok(img) = read_image_f32(frame_path) {
                            if let Ok(mut small) = mc_core::image_io::resize_float_image(
                                &img,
                                120,
                                ((120.0 * img.height as f32 / img.width.max(1) as f32).round() as u32)
                                    .max(16),
                                mc_core::settings::ResampleFilter::Bicubic,
                            ) {
                                let rgba = if is_exr {
                                    ocio_cfg
                                        .as_ref()
                                        .and_then(|cfg| {
                                            scene_linear_to_display_rgba_u8(
                                                &mut small, cfg, thumb_disp,
                                            )
                                        })
                                        .unwrap_or_else(|| small.to_rgba_u8())
                                } else {
                                    small.to_rgba_u8()
                                };
                                preview.thumbnails.push(DecodedFrame {
                                    width: small.width,
                                    height: small.height,
                                    rgba: Arc::new(rgba),
                                    timeline_time: 0.0,
                                    clip_id: 0,
                                    is_scene_linear: false,
                                });
                            }
                        }
                    }
                }
            }
            previews.write().insert(key.clone(), preview);
            inflight.lock().remove(&key);
        });
    }

    pub fn pause(&mut self) {
        self.playing = false;
        self.generation.fetch_add(1, Ordering::AcqRel);
        if let Some(a) = &self.audio {
            a.playing.store(false, Ordering::Release);
            a.reset_clock();
        }
    }

    pub fn play(&mut self, state: &QuickEditState) {
        if state.clips.is_empty() {
            return;
        }
        let start_t = if state.playhead >= state.export_duration() - 0.04 {
            0.0
        } else {
            state.playhead
        };
        self.start_stream_at(state, start_t, true);
    }

    pub fn seek_paused(&mut self, state: &QuickEditState, timeline_time: f64) {
        self.playing = false;
        if let Some(a) = &self.audio {
            a.playing.store(false, Ordering::Release);
        }
        // Fast path: check ring buffer first for instant 0ms scrub hit!
        {
            let ring = self.frame_ring.lock();
            let frame_tol = 0.6 / state.fps.max(1.0);
            if let Some(hit) = ring
                .iter()
                .min_by(|a, b| {
                    (a.timeline_time - timeline_time)
                        .abs()
                        .total_cmp(&(b.timeline_time - timeline_time).abs())
                })
                .filter(|f| (f.timeline_time - timeline_time).abs() <= frame_tol)
            {
                *self.current_frame.write() = Some(hit.clone());
                return;
            }
        }
        self.start_stream_at(state, timeline_time, false);
    }

    /// Advance playback clock and pop the matching frame from the ring buffer.
    /// Returns updated playhead time when playing.
    pub fn tick(&mut self, state: &mut QuickEditState) -> bool {
        if !self.playing {
            return false;
        }
        let export_end = state.export_duration();
        let elapsed = if self.use_audio_clock {
            if let Some(a) = &self.audio {
                let ae = a.elapsed_audio_secs();
                if ae > 0.001 {
                    ae
                } else {
                    self.play_anchor_instant.elapsed().as_secs_f64()
                }
            } else {
                self.play_anchor_instant.elapsed().as_secs_f64()
            }
        } else {
            self.play_anchor_instant.elapsed().as_secs_f64()
        };

        let now_t = self.play_anchor_timeline + elapsed;
        if now_t >= export_end {
            state.playhead = export_end;
            self.pause();
            return true;
        }
        state.playhead = now_t;

        // Advance ring buffer to latest frame <= now_t + half-frame tolerance.
        let mut ring = self.frame_ring.lock();
        let mut latest: Option<DecodedFrame> = None;
        while let Some(front) = ring.front() {
            if front.timeline_time <= now_t + 0.008 {
                latest = ring.pop_front();
            } else {
                break;
            }
        }
        if let Some(frame) = latest {
            *self.current_frame.write() = Some(frame);
        }
        true
    }

    fn start_stream_at(&mut self, state: &QuickEditState, start_timeline: f64, continuous: bool) {
        let gen = self.generation.fetch_add(1, Ordering::AcqRel) + 1;
        self.frame_ring.lock().clear();
        self.playing = continuous;
        self.play_anchor_timeline = start_timeline;
        self.play_anchor_instant = Instant::now();

        let clips = state.clips.clone();
        let export_end = state.export_duration();
        let ffmpeg = self.ffmpeg_path.clone();
        let preview_w = self.preview_width;
        let gen_arc = self.generation.clone();
        let ring_arc = self.frame_ring.clone();
        let current_arc = self.current_frame.clone();

        // Check if any active clip from start_timeline onward has audio.
        let mut has_any_audio = false;
        if continuous {
            let mut acc = 0.0;
            for c in &clips {
                let end = acc + c.duration();
                if end > start_timeline && acc < export_end && c.has_audio {
                    has_any_audio = true;
                    break;
                }
                acc = end;
            }
        }
        self.use_audio_clock = continuous && has_any_audio && self.audio.is_some();

        if let Some(a) = &self.audio {
            a.reset_clock();
            a.playing.store(self.use_audio_clock, Ordering::Release);

            if self.use_audio_clock {
                let prod_arc = a.producer.clone();
                let sr = a.sample_rate;
                let ch = a.channels;
                let ffmpeg_a = ffmpeg.clone();
                let clips_a = clips.clone();
                let gen_a = gen_arc.clone();

                thread::spawn(move || {
                    stream_audio_segments(
                        &ffmpeg_a,
                        &clips_a,
                        start_timeline,
                        export_end,
                        sr,
                        ch,
                        gen,
                        &gen_a,
                        &prod_arc,
                    );
                });
            }
        }

        let ocio_cfg = self.ocio_config.read().clone();
        let preview_disp = self.preview_display.read().clone();
        thread::spawn(move || {
            stream_video_segments(
                &ffmpeg,
                &clips,
                start_timeline,
                export_end,
                preview_w,
                continuous,
                gen,
                &gen_arc,
                &ring_arc,
                &current_arc,
                ocio_cfg.as_ref(),
                &preview_disp,
            );
        });
    }
}

impl Drop for EditPlaybackEngine {
    fn drop(&mut self) {
        self.pause();
    }
}

#[allow(clippy::too_many_arguments)]
fn stream_audio_segments(
    ffmpeg: &str,
    clips: &[ClipItem],
    start_timeline: f64,
    export_end: f64,
    sample_rate: u32,
    channels: usize,
    gen: u64,
    gen_arc: &AtomicU64,
    producer: &Mutex<ringbuf::HeapProd<f32>>,
) {
    let mut acc = 0.0;
    for clip in clips {
        if gen_arc.load(Ordering::Acquire) != gen {
            return;
        }
        let clip_dur = clip.duration();
        let clip_end = (acc + clip_dur).min(export_end);
        if clip_end <= start_timeline {
            acc += clip_dur;
            continue;
        }
        if acc >= export_end {
            break;
        }

        let seg_start_tl = start_timeline.max(acc);
        let seg_dur = (clip_end - seg_start_tl).max(0.0);
        let src_seek = clip.source_in + (seg_start_tl - acc);

        match &clip.source {
            MediaSource::Video(path) if clip.has_audio => {
                let mut cmd = Command::new(ffmpeg);
                configure_command(&mut cmd);
                cmd.args([
                    "-v",
                    "error",
                    "-ss",
                    &format!("{src_seek:.6}"),
                    "-t",
                    &format!("{seg_dur:.6}"),
                    "-i",
                ])
                .arg(path)
                .args([
                    "-vn",
                    "-f",
                    "f32le",
                    "-ac",
                    &channels.to_string(),
                    "-ar",
                    &sample_rate.to_string(),
                    "pipe:1",
                ])
                .stdin(Stdio::null())
                .stdout(Stdio::piped())
                .stderr(Stdio::null());

                if let Ok(mut child) = cmd.spawn() {
                    if let Some(mut stdout) = child.stdout.take() {
                        let mut byte_buf = vec![0u8; 4096 * channels * 4];
                        loop {
                            if gen_arc.load(Ordering::Acquire) != gen {
                                let _ = child.kill();
                                let _ = child.wait();
                                return;
                            }
                            let n = stdout.read(&mut byte_buf).unwrap_or(0);
                            if n == 0 {
                                break;
                            }
                            let aligned = n - (n % 4);
                            let mut samples: Vec<f32> = byte_buf[..aligned]
                                .chunks_exact(4)
                                .map(|b| f32::from_le_bytes([b[0], b[1], b[2], b[3]]))
                                .collect();
                            let mut off = 0usize;
                            while off < samples.len() {
                                if gen_arc.load(Ordering::Acquire) != gen {
                                    let _ = child.kill();
                                    let _ = child.wait();
                                    return;
                                }
                                let pushed = producer.lock().push_slice(&samples[off..]);
                                off += pushed;
                                if off < samples.len() {
                                    thread::sleep(Duration::from_millis(4));
                                }
                            }
                            samples.clear();
                        }
                    }
                    let _ = child.wait();
                }
            }
            _ => {
                // Silent clip / image sequence: push matching silence to keep audio clock continuous.
                let total_samples = ((seg_dur * sample_rate as f64).round() as usize) * channels;
                let zeros = vec![0.0f32; 2048 * channels];
                let mut pushed_total = 0usize;
                while pushed_total < total_samples {
                    if gen_arc.load(Ordering::Acquire) != gen {
                        return;
                    }
                    let chunk = (total_samples - pushed_total).min(zeros.len());
                    let n = producer.lock().push_slice(&zeros[..chunk]);
                    pushed_total += n;
                    if n < chunk {
                        thread::sleep(Duration::from_millis(4));
                    }
                }
            }
        }
        acc += clip_dur;
    }
}

#[allow(clippy::too_many_arguments)]
fn stream_video_segments(
    ffmpeg: &str,
    clips: &[ClipItem],
    start_timeline: f64,
    export_end: f64,
    preview_width: u32,
    continuous: bool,
    gen: u64,
    gen_arc: &AtomicU64,
    ring_arc: &Mutex<VecDeque<DecodedFrame>>,
    current_arc: &RwLock<Option<DecodedFrame>>,
    ocio_cfg: Option<&OcioConfig>,
    preview_display: &str,
) {
    let mut acc = 0.0;
    for clip in clips {
        if gen_arc.load(Ordering::Acquire) != gen {
            return;
        }
        let clip_dur = clip.duration();
        let clip_end = (acc + clip_dur).min(export_end);
        if clip_end <= start_timeline && continuous {
            acc += clip_dur;
            continue;
        }
        if !continuous && !(start_timeline >= acc && (start_timeline < acc + clip_dur || acc + clip_dur >= export_end - 0.001)) {
            acc += clip_dur;
            continue;
        }
        if acc >= export_end {
            break;
        }

        let seg_start_tl = start_timeline.max(acc);
        let seg_dur = (clip_end - seg_start_tl).max(0.04);
        let src_seek = clip.source_in + (seg_start_tl - acc);
        let fps = clip.fps.max(1.0);

        match &clip.source {
            MediaSource::Video(path) => {
                let src_w = clip.width.max(2);
                let src_h = clip.height.max(2);
                let out_w = src_w.min(preview_width) & !1;
                let out_h = (((out_w as f64) * (src_h as f64) / (src_w as f64)).round() as u32).max(2) & !1;
                let frame_bytes = (out_w as usize) * (out_h as usize) * 4;

                let mut cmd = Command::new(ffmpeg);
                configure_command(&mut cmd);
                cmd.args([
                    "-v",
                    "error",
                    "-ss",
                    &format!("{src_seek:.6}"),
                ]);
                if continuous {
                    cmd.args(["-t", &format!("{seg_dur:.6}")]);
                }
                cmd.arg("-i").arg(path).args([
                    "-an",
                    "-vf",
                    &format!("scale={out_w}:{out_h}"),
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "rgba",
                ]);
                if !continuous {
                    cmd.args(["-frames:v", "1"]);
                }
                cmd.arg("pipe:1")
                    .stdin(Stdio::null())
                    .stdout(Stdio::piped())
                    .stderr(Stdio::null());

                if let Ok(mut child) = cmd.spawn() {
                    if let Some(mut stdout) = child.stdout.take() {
                        let mut frame_idx = 0usize;
                        loop {
                            if gen_arc.load(Ordering::Acquire) != gen {
                                let _ = child.kill();
                                let _ = child.wait();
                                return;
                            }
                            let mut buf = vec![0u8; frame_bytes];
                            if stdout.read_exact(&mut buf).is_err() {
                                break;
                            }
                            let tl_time = seg_start_tl + (frame_idx as f64) / fps;
                            let frame = DecodedFrame {
                                width: out_w,
                                height: out_h,
                                rgba: Arc::new(buf),
                                timeline_time: tl_time,
                                clip_id: clip.id,
                                is_scene_linear: false,
                            };

                            if frame_idx == 0 {
                                *current_arc.write() = Some(frame.clone());
                            }
                            if !continuous {
                                let _ = child.kill();
                                let _ = child.wait();
                                return;
                            }

                            // Backpressure so ring buffer stays <= 75 frames (~100MB max)
                            while ring_arc.lock().len() >= 75 {
                                if gen_arc.load(Ordering::Acquire) != gen {
                                    let _ = child.kill();
                                    let _ = child.wait();
                                    return;
                                }
                                thread::sleep(Duration::from_millis(8));
                            }
                            ring_arc.lock().push_back(frame);
                            frame_idx += 1;
                        }
                    }
                    let _ = child.wait();
                }
            }
            MediaSource::ImageSequence { frames, fps: seq_fps, .. } => {
                let seq_fps = seq_fps.max(1.0);
                let start_idx = ((src_seek * seq_fps).floor() as usize).min(frames.len().saturating_sub(1));
                let end_idx = if continuous {
                    (((src_seek + seg_dur) * seq_fps).ceil() as usize).min(frames.len())
                } else {
                    (start_idx + 1).min(frames.len())
                };
                for (offset, idx) in (start_idx..end_idx).enumerate() {
                    if gen_arc.load(Ordering::Acquire) != gen {
                        return;
                    }
                    let path = &frames[idx];
                    let is_exr = path
                        .extension()
                        .and_then(|e| e.to_str())
                        .map(|e| e.eq_ignore_ascii_case("exr"))
                        .unwrap_or(false);
                    if let Ok(mut img) = read_image_f32(path) {
                        if img.width > preview_width {
                            let nh = ((preview_width as f32) * (img.height as f32) / (img.width as f32))
                                .round()
                                .max(2.0) as u32;
                            if let Ok(r) = mc_core::image_io::resize_float_image(
                                &img,
                                preview_width,
                                nh,
                                mc_core::settings::ResampleFilter::Bicubic,
                            ) {
                                img = r;
                            }
                        }
                        let (rgba, still_linear) = if is_exr && preview_display != "Off (Raw)" {
                            if let Some(mapped) = ocio_cfg.and_then(|cfg| {
                                scene_linear_to_display_rgba_u8(&mut img, cfg, preview_display)
                            }) {
                                (mapped, false)
                            } else {
                                (img.to_rgba_u8(), true)
                            }
                        } else {
                            (img.to_rgba_u8(), is_exr)
                        };
                        let frame = DecodedFrame {
                            width: img.width,
                            height: img.height,
                            rgba: Arc::new(rgba),
                            timeline_time: seg_start_tl + (offset as f64) / seq_fps,
                            clip_id: clip.id,
                            is_scene_linear: still_linear,
                        };
                        if offset == 0 {
                            *current_arc.write() = Some(frame.clone());
                        }
                        if !continuous {
                            return;
                        }
                        while ring_arc.lock().len() >= 60 {
                            if gen_arc.load(Ordering::Acquire) != gen {
                                return;
                            }
                            thread::sleep(Duration::from_millis(8));
                        }
                        ring_arc.lock().push_back(frame);
                    }
                }
            }
        }
        acc += clip_dur;
    }
}

fn scene_linear_to_display_rgba_u8(
    img: &mut FloatImage,
    cfg: &OcioConfig,
    display: &str,
) -> Option<Vec<u8>> {
    let proc = cfg.processor("ACEScg", display).ok()?;
    let ch = img.channels.clamp(1, 4);
    proc.apply_interleaved(&mut img.data, ch).ok()?;
    Some(img.to_rgba_u8())
}

fn extract_waveform_peaks(ffmpeg: &str, path: &PathBuf, bins: usize) -> Vec<f32> {
    let mut cmd = Command::new(ffmpeg);
    configure_command(&mut cmd);
    cmd.args(["-v", "error", "-i"])
        .arg(path)
        .args(["-vn", "-ac", "1", "-ar", "4000", "-f", "f32le", "pipe:1"])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    let Ok(out) = cmd.output() else {
        return Vec::new();
    };
    let samples: Vec<f32> = out
        .stdout
        .chunks_exact(4)
        .map(|b| f32::from_le_bytes([b[0], b[1], b[2], b[3]]).abs())
        .collect();
    if samples.is_empty() || bins == 0 {
        return Vec::new();
    }
    let chunk = (samples.len() / bins).max(1);
    let mut peaks: Vec<f32> = samples
        .chunks(chunk)
        .take(bins)
        .map(|c| c.iter().copied().fold(0.0f32, f32::max))
        .collect();
    let max_peak = peaks.iter().copied().fold(0.001f32, f32::max);
    for p in &mut peaks {
        *p = (*p / max_peak).clamp(0.0, 1.0);
    }
    peaks
}

fn extract_video_thumbnails(
    ffmpeg: &str,
    path: &PathBuf,
    duration: f64,
    count: usize,
) -> Vec<DecodedFrame> {
    let mut thumbs = Vec::new();
    let count = count.max(1);
    let w = 120u32;
    let h = 68u32;
    let bytes = (w as usize) * (h as usize) * 4;
    for i in 0..count {
        let t = if count == 1 || duration <= 0.0 {
            0.0
        } else {
            (i as f64) * duration / (count as f64)
        };
        let mut cmd = Command::new(ffmpeg);
        configure_command(&mut cmd);
        cmd.args(["-v", "error", "-ss", &format!("{t:.3}"), "-i"])
            .arg(path)
            .args([
                "-frames:v",
                "1",
                "-vf",
                &format!("scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"),
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgba",
                "pipe:1",
            ])
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::null());
        if let Ok(out) = cmd.output() {
            if out.stdout.len() == bytes {
                thumbs.push(DecodedFrame {
                    width: w,
                    height: h,
                    rgba: Arc::new(out.stdout),
                    timeline_time: t,
                    clip_id: 0,
                    is_scene_linear: false,
                });
            }
        }
    }
    thumbs
}
