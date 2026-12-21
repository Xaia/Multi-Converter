#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod app;
mod theme;
mod ui;
mod viewport_gpu;

use std::fs::{self, OpenOptions};
use std::path::PathBuf;
use std::sync::Mutex;

use app::MultiConverterApp;
use eframe::egui_wgpu::{WgpuConfiguration, WgpuSetup, WgpuSetupCreateNew};
use eframe::wgpu;
use mc_core::settings::AppSettings;
use viewport_gpu::ViewportGpuResources;

fn load_app_icon() -> Option<egui::IconData> {
    let mut candidates = Vec::new();
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            candidates.push(dir.join("icon.png"));
        }
    }
    candidates.push(PathBuf::from("icon.png"));
    for path in candidates {
        if let Ok(img) = image::open(&path) {
            let rgba = img.into_rgba8();
            let (width, height) = rgba.dimensions();
            return Some(egui::IconData {
                rgba: rgba.into_raw(),
                width,
                height,
            });
        }
    }
    // Compile-time embedded fallback so the window icon always appears even if icon.png is absent.
    let embedded = include_bytes!("../../../icon.png");
    if let Ok(img) = image::load_from_memory(embedded) {
        let rgba = img.into_rgba8();
        let (width, height) = rgba.dimensions();
        return Some(egui::IconData {
            rgba: rgba.into_raw(),
            width,
            height,
        });
    }
    None
}

fn init_logging() {
    let log_path = AppSettings::log_file();
    if let Some(parent) = log_path.parent() {
        let _ = fs::create_dir_all(parent);
    }
    if let Ok(meta) = fs::metadata(&log_path) {
        if meta.len() > 2 * 1024 * 1024 {
            let backup = log_path.with_extension("log.1");
            let _ = fs::rename(&log_path, backup);
        }
    }

    // Silence noisy wgpu/naga per-frame surface warnings so disk logging never stalls the UI thread.
    let filter = tracing_subscriber::EnvFilter::try_from_default_env().unwrap_or_else(|_| {
        tracing_subscriber::EnvFilter::new(
            "info,wgpu=error,wgpu_hal=error,wgpu_core=error,naga=error,eframe=warn",
        )
    });

    if let Ok(file) = OpenOptions::new().create(true).append(true).open(&log_path) {
        let _ = tracing_subscriber::fmt()
            .with_env_filter(filter)
            .with_ansi(false)
            .with_writer(Mutex::new(file))
            .try_init();
    } else {
        let _ = tracing_subscriber::fmt()
            .with_env_filter(filter)
            .try_init();
    }
}

fn build_wgpu_config() -> WgpuConfiguration {
    let mut setup = WgpuSetupCreateNew::default();
    setup.power_preference = wgpu::PowerPreference::HighPerformance;
    setup.instance_descriptor.backends = wgpu::Backends::PRIMARY;

    WgpuConfiguration {
        // Event-driven UI only repaints on input/playback; AutoNoVsync prevents VBlank stalls
        // during Windows WM_MOVING drags while keeping idle GPU usage at 0%.
        present_mode: wgpu::PresentMode::AutoNoVsync,
        desired_maximum_frame_latency: Some(1),
        wgpu_setup: WgpuSetup::CreateNew(setup),
        ..Default::default()
    }
}

fn main() -> eframe::Result {
    init_logging();

    let mut viewport = egui::ViewportBuilder::default()
        .with_title("Multi-Converter")
        .with_inner_size([1320.0, 900.0])
        .with_min_inner_size([1060.0, 700.0])
        .with_drag_and_drop(true);
    if let Some(icon) = load_app_icon() {
        viewport = viewport.with_icon(icon);
    }

    let options = eframe::NativeOptions {
        viewport,
        renderer: eframe::Renderer::Wgpu,
        vsync: false,
        wgpu_options: build_wgpu_config(),
        ..Default::default()
    };

    eframe::run_native(
        "Multi-Converter",
        options,
        Box::new(|cc| {
            if let Some(render_state) = cc.wgpu_render_state.as_ref() {
                let res = ViewportGpuResources::new(
                    &render_state.device,
                    &render_state.queue,
                    render_state.target_format,
                );
                render_state
                    .renderer
                    .write()
                    .callback_resources
                    .insert(res);
            }
            Ok(Box::new(MultiConverterApp::new(cc)))
        }),
    )
}
