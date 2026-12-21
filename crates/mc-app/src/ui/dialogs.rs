use std::path::{Path, PathBuf};

use egui::{ComboBox, CornerRadius, Frame, Margin, RichText, Stroke, Ui, Vec2};
use mc_core::preflight::PreflightReport;
use mc_core::process_utils::check_tool_version;
use mc_core::settings::{
    AppSettings, CollisionPolicy, ColorDetectionSettings, MetadataPolicy, SequenceGapPolicy,
};
use mc_native::{
    find_bundled_ocio_config, ocio_version, openexr_version, read_exr_header, ExrHeader, OcioConfig,
};

use crate::theme::{
    form_row, outline_button, pill_badge, primary_button, section_card, tonal_button, ACCENT_AMBER,
    ACCENT_BLUE, ACCENT_CYAN, ACCENT_GREEN, ACCENT_GREEN_BRIGHT, ACCENT_PURPLE, ACCENT_RED,
    BG_SURFACE_LOW, BORDER_SUBTLE, TEXT_HEADING, TEXT_MUTED, TEXT_PRIMARY,
};

#[derive(Default)]
pub struct DialogStates {
    pub settings_open: bool,
    pub diagnostics_open: bool,
    pub about_open: bool,
    pub save_preset_open: bool,
    pub preset_name_draft: String,
    pub ffmpeg_status: Option<Result<String, String>>,
    pub ffprobe_status: Option<Result<String, String>>,
    pub ocio_status: Option<Result<String, String>>,

    // Preflight modal
    pub preflight_open: bool,
    pub preflight_report: PreflightReport,
    pub preflight_pending_action: bool,

    // Batch error summary modal
    pub errors_open: bool,
    pub batch_errors: Vec<(String, String)>,

    // Custom per-file colorspace override modal
    pub custom_cs_open: bool,
    pub custom_cs_target_path: Option<String>,
    pub custom_cs_draft: String,

    // EXR header inspector modal
    pub exr_inspect_open: bool,
    pub exr_inspect_path: Option<PathBuf>,
    pub exr_inspect_result: Option<Result<ExrHeader, String>>,
}

impl DialogStates {
    pub fn refresh_tool_statuses(&mut self, settings: &AppSettings) {
        self.ffmpeg_status = Some(check_tool_version(&settings.effective_ffmpeg()));
        self.ffprobe_status = Some(check_tool_version(&settings.effective_ffprobe()));
        self.ocio_status = Some(validate_ocio_config(settings));
    }

    pub fn open_exr_inspector(&mut self, path: PathBuf) {
        let res = read_exr_header(&path).map_err(|e| format!("{e}"));
        self.exr_inspect_path = Some(path);
        self.exr_inspect_result = Some(res);
        self.exr_inspect_open = true;
    }
}

pub fn validate_ocio_config(settings: &AppSettings) -> Result<String, String> {
    if settings.tool_paths.use_custom_ocio {
        let raw = settings.tool_paths.ocio_config_path.trim();
        if raw.is_empty() {
            return Err("Custom OCIO enabled but path is empty".into());
        }
        let p = Path::new(raw);
        if !p.is_file() {
            return Err(format!("File not found: {}", p.display()));
        }
        match OcioConfig::from_file(p) {
            Ok(cfg) => Ok(format!(
                "Custom config loaded ({} colorspaces)",
                cfg.colorspace_names().len()
            )),
            Err(e) => Err(format!("Invalid OCIO config: {e}")),
        }
    } else {
        match OcioConfig::bundled_default() {
            Ok(cfg) => Ok(format!(
                "Bundled ACES 1.3 ({} colorspaces)",
                cfg.colorspace_names().len()
            )),
            Err(e) => Err(format!("Bundled OCIO missing: {e}")),
        }
    }
}

pub fn show_settings_dialog(
    ctx: &egui::Context,
    dialogs: &mut DialogStates,
    settings: &mut AppSettings,
) -> bool {
    let mut saved = false;
    if !dialogs.settings_open {
        return false;
    }

    if dialogs.ffmpeg_status.is_none() {
        dialogs.refresh_tool_statuses(settings);
    }

    let mut open = dialogs.settings_open;
    egui::Window::new("Settings")
        .open(&mut open)
        .collapsible(false)
        .resizable(true)
        .default_width(600.0)
        .default_height(620.0)
        .show(ctx, |ui| {
            egui::ScrollArea::vertical()
                .max_height((ui.available_height() - 48.0).max(260.0))
                .show(ui, |ui| {
                    section_card(ui, "External Tools & Native Engines", ACCENT_BLUE, |ui| {
                        form_row(ui, "FFmpeg Path", |ui, w| {
                            ui.add(
                                egui::TextEdit::singleline(&mut settings.tool_paths.ffmpeg_path)
                                    .hint_text("ffmpeg (from PATH)")
                                    .desired_width((w - 84.0).max(120.0)),
                            );
                            if tonal_button(ui, "Browse", Vec2::new(76.0, 26.0)).clicked() {
                                if let Some(p) = rfd::FileDialog::new().pick_file() {
                                    settings.tool_paths.ffmpeg_path =
                                        p.to_string_lossy().to_string();
                                    dialogs.refresh_tool_statuses(settings);
                                }
                            }
                        });

                        form_row(ui, "FFprobe Path", |ui, w| {
                            ui.add(
                                egui::TextEdit::singleline(&mut settings.tool_paths.ffprobe_path)
                                    .hint_text("Auto-detected beside FFmpeg")
                                    .desired_width((w - 84.0).max(120.0)),
                            );
                            if tonal_button(ui, "Browse", Vec2::new(76.0, 26.0)).clicked() {
                                if let Some(p) = rfd::FileDialog::new().pick_file() {
                                    settings.tool_paths.ffprobe_path =
                                        p.to_string_lossy().to_string();
                                    dialogs.refresh_tool_statuses(settings);
                                }
                            }
                        });

                        form_row(ui, "OCIO Config", |ui, w| {
                            let mode_lbl = if settings.tool_paths.use_custom_ocio {
                                "Custom .ocio file…"
                            } else {
                                "Bundled (ACES 1.3 Default)"
                            };
                            ComboBox::from_id_salt("set_ocio_mode")
                                .selected_text(mode_lbl)
                                .width(w)
                                .show_ui(ui, |ui| {
                                    if ui
                                        .selectable_value(
                                            &mut settings.tool_paths.use_custom_ocio,
                                            false,
                                            "Bundled (ACES 1.3 Default)",
                                        )
                                        .changed()
                                    {
                                        dialogs.refresh_tool_statuses(settings);
                                    }
                                    if ui
                                        .selectable_value(
                                            &mut settings.tool_paths.use_custom_ocio,
                                            true,
                                            "Custom .ocio file…",
                                        )
                                        .changed()
                                    {
                                        dialogs.refresh_tool_statuses(settings);
                                    }
                                });
                        });

                        if settings.tool_paths.use_custom_ocio {
                            form_row(ui, "Custom .ocio", |ui, w| {
                                ui.add(
                                    egui::TextEdit::singleline(
                                        &mut settings.tool_paths.ocio_config_path,
                                    )
                                    .hint_text("/path/to/config.ocio")
                                    .desired_width((w - 84.0).max(120.0)),
                                );
                                if tonal_button(ui, "Browse", Vec2::new(76.0, 26.0)).clicked() {
                                    if let Some(p) = rfd::FileDialog::new()
                                        .add_filter("OCIO Config", &["ocio"])
                                        .pick_file()
                                    {
                                        settings.tool_paths.ocio_config_path =
                                            p.to_string_lossy().to_string();
                                        dialogs.refresh_tool_statuses(settings);
                                    }
                                }
                            });
                        } else if let Some(bundled) = find_bundled_ocio_config() {
                            ui.label(
                                RichText::new(format!("Bundled: {}", bundled.display()))
                                    .size(11.0)
                                    .color(TEXT_MUTED),
                            );
                        }

                        ui.add_space(4.0);
                        Frame::new()
                            .fill(BG_SURFACE_LOW)
                            .stroke(Stroke::new(1.0, BORDER_SUBTLE))
                            .corner_radius(CornerRadius::same(8))
                            .inner_margin(Margin::symmetric(10, 8))
                            .show(ui, |ui| {
                                ui.set_min_width(ui.available_width());
                                show_status_line(ui, "FFmpeg", dialogs.ffmpeg_status.as_ref());
                                show_status_line(ui, "FFprobe", dialogs.ffprobe_status.as_ref());
                                show_status_line(ui, "OCIO", dialogs.ocio_status.as_ref());
                                ui.horizontal(|ui| {
                                    ui.label(RichText::new("●").color(ACCENT_GREEN_BRIGHT));
                                    ui.label(
                                        RichText::new(format!(
                                            "Native OpenEXR {} (DWAA default) & OpenColorIO {}",
                                            openexr_version(),
                                            ocio_version()
                                        ))
                                        .size(11.5)
                                        .color(TEXT_PRIMARY),
                                    );
                                });
                            });

                        ui.add_space(4.0);
                        ui.horizontal(|ui| {
                            if tonal_button(ui, "↻ Re-check Tools", Vec2::new(124.0, 26.0)).clicked()
                            {
                                dialogs.refresh_tool_statuses(settings);
                            }
                            if outline_button(ui, "Open Log File", Vec2::new(108.0, 26.0)).clicked()
                            {
                                let _ = open::that(AppSettings::log_file());
                            }
                        });
                    });

                    section_card(ui, "Conversion Policies & Queue", ACCENT_GREEN, |ui| {
                        form_row(ui, "Output Collisions", |ui, w| {
                            ComboBox::from_id_salt("set_collision")
                                .selected_text(settings.conversion.collision_policy.label())
                                .width(w)
                                .show_ui(ui, |ui| {
                                    for &p in CollisionPolicy::ALL {
                                        ui.selectable_value(
                                            &mut settings.conversion.collision_policy,
                                            p,
                                            p.label(),
                                        );
                                    }
                                });
                        });

                        form_row(ui, "Sequence Gaps", |ui, w| {
                            ComboBox::from_id_salt("set_gap")
                                .selected_text(settings.conversion.sequence_gap_policy.label())
                                .width(w)
                                .show_ui(ui, |ui| {
                                    for &p in SequenceGapPolicy::ALL {
                                        ui.selectable_value(
                                            &mut settings.conversion.sequence_gap_policy,
                                            p,
                                            p.label(),
                                        );
                                    }
                                });
                        });

                        form_row(ui, "Metadata Policy", |ui, w| {
                            ComboBox::from_id_salt("set_meta")
                                .selected_text(settings.conversion.metadata_policy.label())
                                .width(w)
                                .show_ui(ui, |ui| {
                                    for &p in MetadataPolicy::ALL {
                                        ui.selectable_value(
                                            &mut settings.conversion.metadata_policy,
                                            p,
                                            p.label(),
                                        );
                                    }
                                });
                        });

                        form_row(ui, "Parallel Workers", |ui, w| {
                            ui.spacing_mut().slider_width = (w - 80.0).max(120.0);
                            ui.add(
                                egui::Slider::new(&mut settings.conversion.max_workers, 1..=8)
                                    .suffix(" jobs"),
                            );
                        });

                        form_row(ui, "Preflight", |ui, _w| {
                            ui.checkbox(
                                &mut settings.conversion.strict_preflight,
                                "Prompt on warnings before converting",
                            );
                        });
                        form_row(ui, "Diagnostics", |ui, _w| {
                            ui.checkbox(
                                &mut settings.conversion.show_diagnostics_menu,
                                "Show Diagnostics entry in Help menu",
                            );
                        });
                    });

                    section_card(ui, "Colorspace Auto-Detection Rules", ACCENT_PURPLE, |ui| {
                        ui.label(
                            RichText::new(
                                "Filename suffix rules and custom tokens used when Input Colorspace is Auto-detect.",
                            )
                            .size(11.0)
                            .color(TEXT_MUTED),
                        );
                        ui.add_space(4.0);

                        form_row(ui, "8-bit Suffixes", |ui, w| {
                            ui.add(
                                egui::TextEdit::singleline(
                                    &mut settings.color_detection.custom_suffix_map_8,
                                )
                                .hint_text("e.g. _col:sRGB - Texture, _alb:sRGB - Texture")
                                .desired_width(w),
                            );
                        });
                        form_row(ui, "16-bit Suffixes", |ui, w| {
                            ui.add(
                                egui::TextEdit::singleline(
                                    &mut settings.color_detection.custom_suffix_map_16,
                                )
                                .hint_text("e.g. _disp:Raw, _exr:ACEScg")
                                .desired_width(w),
                            );
                        });
                        form_row(ui, "32-bit Suffixes", |ui, w| {
                            ui.add(
                                egui::TextEdit::singleline(
                                    &mut settings.color_detection.custom_suffix_map_32,
                                )
                                .hint_text("e.g. _height:Raw")
                                .desired_width(w),
                            );
                        });

                        ui.add_space(4.0);
                        for (key, label) in [
                            ("acescg", "ACEScg Suffix"),
                            ("lin_srgb", "Linear sRGB Suffix"),
                            ("srgb_texture", "sRGB Texture Suffix"),
                            ("raw", "Raw / Data Suffix"),
                        ] {
                            let val = settings
                                .color_detection
                                .patterns
                                .entry(key.to_string())
                                .or_default();
                            form_row(ui, label, |ui, w| {
                                ui.add(egui::TextEdit::singleline(val).desired_width(w));
                            });
                        }

                        ui.add_space(4.0);
                        for (key, label) in [
                            ("acescg", "Custom ACEScg"),
                            ("lin_srgb", "Custom Lin sRGB"),
                            ("srgb_texture", "Custom sRGB"),
                            ("raw", "Custom Raw"),
                        ] {
                            let list = settings
                                .color_detection
                                .custom_patterns
                                .entry(key.to_string())
                                .or_default();
                            let mut joined = list.join(", ");
                            form_row(ui, label, |ui, w| {
                                if ui
                                    .add(
                                        egui::TextEdit::singleline(&mut joined)
                                            .hint_text("comma-separated tokens")
                                            .desired_width(w),
                                    )
                                    .changed()
                                {
                                    *list = joined
                                        .split(',')
                                        .map(|s| s.trim().to_string())
                                        .filter(|s| !s.is_empty())
                                        .collect();
                                }
                            });
                        }

                        ui.add_space(4.0);
                        if outline_button(ui, "Reset Detection Rules", Vec2::new(150.0, 26.0))
                            .clicked()
                        {
                            settings.color_detection = ColorDetectionSettings::default();
                        }
                    });
                });

            ui.add_space(8.0);
            ui.horizontal(|ui| {
                ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                    if primary_button(ui, "Save Settings", Vec2::new(124.0, 32.0)).clicked() {
                        let _ = settings.save();
                        saved = true;
                        dialogs.settings_open = false;
                    }
                    if outline_button(ui, "Cancel", Vec2::new(88.0, 32.0)).clicked() {
                        dialogs.settings_open = false;
                    }
                });
            });
        });

    if !open {
        dialogs.settings_open = false;
    }
    saved
}

fn show_status_line(ui: &mut Ui, label: &str, status: Option<&Result<String, String>>) {
    ui.horizontal(|ui| match status {
        Some(Ok(ver)) => {
            ui.label(RichText::new("●").color(ACCENT_GREEN_BRIGHT));
            ui.label(RichText::new(format!("{label}:")).strong().size(11.5));
            ui.label(RichText::new(ver).size(11.5).color(TEXT_PRIMARY));
        }
        Some(Err(err)) => {
            ui.label(RichText::new("●").color(ACCENT_RED));
            ui.label(RichText::new(format!("{label}:")).strong().size(11.5));
            ui.label(RichText::new(err).size(11.5).color(ACCENT_RED));
        }
        None => {
            ui.label(RichText::new("●").color(TEXT_MUTED));
            ui.label(RichText::new(format!("{label}: Checking…")).size(11.5).color(TEXT_MUTED));
        }
    });
}

pub fn show_diagnostics_dialog(
    ctx: &egui::Context,
    dialogs: &mut DialogStates,
    settings: &AppSettings,
    hw_encoders: &[String],
) {
    if !dialogs.diagnostics_open {
        return;
    }
    if dialogs.ffmpeg_status.is_none() {
        dialogs.refresh_tool_statuses(settings);
    }
    let mut open = dialogs.diagnostics_open;
    egui::Window::new("Diagnostics")
        .open(&mut open)
        .collapsible(false)
        .default_width(580.0)
        .show(ctx, |ui| {
            let bundled = find_bundled_ocio_config()
                .map(|p| p.display().to_string())
                .unwrap_or_else(|| "(not found)".into());
            let mut text = format!(
                "Multi-Converter v{} (Rust / egui + wgpu)\n\
                 OpenColorIO: {}\n\
                 OpenEXR: {} (DWAA default, DWAB, ZIP, PIZ, RLE, None, Mipmaps)\n\
                 Bundled OCIO: {}\n\
                 OCIO Status: {:?}\n\
                 Settings File: {}\n\
                 Log File: {}\n\
                 FFmpeg: {:?}\n\
                 FFprobe: {:?}\n\
                 HW Encoders: {}\n",
                env!("CARGO_PKG_VERSION"),
                ocio_version(),
                openexr_version(),
                bundled,
                dialogs.ocio_status,
                AppSettings::settings_file().display(),
                AppSettings::log_file().display(),
                dialogs.ffmpeg_status,
                dialogs.ffprobe_status,
                hw_encoders.join(", ")
            );
            section_card(ui, "Environment & Native Libraries", ACCENT_CYAN, |ui| {
                ui.add(
                    egui::TextEdit::multiline(&mut text)
                        .font(egui::TextStyle::Monospace)
                        .desired_rows(11)
                        .desired_width(f32::INFINITY)
                        .interactive(false),
                );
            });
            ui.horizontal(|ui| {
                if primary_button(ui, "Copy to Clipboard", Vec2::new(140.0, 30.0)).clicked() {
                    if let Ok(mut cb) = arboard::Clipboard::new() {
                        let _ = cb.set_text(text);
                    }
                }
                if tonal_button(ui, "Open Log File", Vec2::new(112.0, 30.0)).clicked() {
                    let _ = open::that(AppSettings::log_file());
                }
                if outline_button(ui, "Refresh", Vec2::new(82.0, 30.0)).clicked() {
                    dialogs.refresh_tool_statuses(settings);
                }
            });
        });
    if !open {
        dialogs.diagnostics_open = false;
    }
}

pub fn show_about_dialog(ctx: &egui::Context, dialogs: &mut DialogStates) {
    if !dialogs.about_open {
        return;
    }
    let mut open = dialogs.about_open;
    egui::Window::new("About Multi-Converter")
        .open(&mut open)
        .collapsible(false)
        .resizable(false)
        .default_width(420.0)
        .show(ctx, |ui| {
            section_card(ui, "Multi-Converter", ACCENT_BLUE, |ui| {
                ui.horizontal(|ui| {
                    ui.label(
                        RichText::new(format!("v{}", env!("CARGO_PKG_VERSION")))
                            .strong()
                            .size(16.0)
                            .color(TEXT_HEADING),
                    );
                    pill_badge(ui, "Rust + wgpu", ACCENT_BLUE, ACCENT_BLUE.gamma_multiply(0.18));
                });
                ui.add_space(4.0);
                ui.label(
                    RichText::new(
                        "Native high-speed video, EXR/image, ACES/OCIO, and quick-edit studio converter.",
                    )
                    .color(TEXT_MUTED),
                );
                ui.add_space(8.0);
                ui.label(format!("• OpenColorIO {} (bundled ACES 1.3 + GPU 3D LUTs)", ocio_version()));
                ui.label(format!(
                    "• OpenEXR {} (DWAA default, DWAB, Mipmaps, displayWindow crop)",
                    openexr_version()
                ));
                ui.label("• Zero-temp-file Rayon EXR ↔ MP4 streaming pipes");
                ui.label("• Real-time audio-synced Quick Edit (cpal + ringbuf)");
            });
        });
    if !open {
        dialogs.about_open = false;
    }
}

/// Returns `Some(true)` if user chose "Continue Anyway" on warnings, `Some(false)` if cancelled.
pub fn show_preflight_dialog(ctx: &egui::Context, dialogs: &mut DialogStates) -> Option<bool> {
    if !dialogs.preflight_open {
        return None;
    }
    let mut decision = None;
    let mut open = dialogs.preflight_open;
    let has_errors = dialogs.preflight_report.has_errors();
    let title = if has_errors {
        "Preflight Check Failed"
    } else {
        "Preflight Warnings"
    };

    egui::Window::new(title)
        .open(&mut open)
        .collapsible(false)
        .resizable(false)
        .default_width(480.0)
        .show(ctx, |ui| {
            if !dialogs.preflight_report.errors.is_empty() {
                section_card(ui, "Blocking Errors", ACCENT_RED, |ui| {
                    for err in &dialogs.preflight_report.errors {
                        ui.label(RichText::new(format!("• {err}")).color(ACCENT_RED));
                    }
                });
            }
            if !dialogs.preflight_report.warnings.is_empty() {
                section_card(ui, "Warnings", ACCENT_AMBER, |ui| {
                    for warn in &dialogs.preflight_report.warnings {
                        ui.label(RichText::new(format!("• {warn}")).color(ACCENT_AMBER));
                    }
                });
            }
            ui.horizontal(|ui| {
                ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                    if !has_errors && primary_button(ui, "Continue Anyway", Vec2::new(136.0, 30.0)).clicked() {
                        decision = Some(true);
                        dialogs.preflight_open = false;
                    }
                    let cancel_lbl = if has_errors { "Close" } else { "Cancel" };
                    if outline_button(ui, cancel_lbl, Vec2::new(88.0, 30.0)).clicked() {
                        decision = Some(false);
                        dialogs.preflight_open = false;
                    }
                });
            });
        });

    if !open {
        dialogs.preflight_open = false;
        if decision.is_none() {
            decision = Some(false);
        }
    }
    decision
}

pub fn show_batch_errors_dialog(ctx: &egui::Context, dialogs: &mut DialogStates) {
    if !dialogs.errors_open {
        return;
    }
    let mut open = dialogs.errors_open;
    egui::Window::new("Conversion Errors")
        .open(&mut open)
        .collapsible(false)
        .default_width(540.0)
        .show(ctx, |ui| {
            section_card(ui, "Failed Jobs", ACCENT_RED, |ui| {
                egui::ScrollArea::vertical().max_height(260.0).show(ui, |ui| {
                    for (name, err) in &dialogs.batch_errors {
                        ui.label(RichText::new(name).strong().color(TEXT_HEADING));
                        ui.label(RichText::new(err).size(11.5).color(ACCENT_RED));
                        ui.add_space(6.0);
                    }
                });
                ui.label(
                    RichText::new(format!("Log file: {}", AppSettings::log_file().display()))
                        .size(11.0)
                        .color(TEXT_MUTED),
                );
            });
            ui.horizontal(|ui| {
                if tonal_button(ui, "Copy Errors", Vec2::new(104.0, 30.0)).clicked() {
                    let all: String = dialogs
                        .batch_errors
                        .iter()
                        .map(|(n, e)| format!("{n}: {e}"))
                        .collect::<Vec<_>>()
                        .join("\n\n");
                    if let Ok(mut cb) = arboard::Clipboard::new() {
                        let _ = cb.set_text(all);
                    }
                }
                if outline_button(ui, "Open Log File", Vec2::new(108.0, 30.0)).clicked() {
                    let _ = open::that(AppSettings::log_file());
                }
                ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                    if primary_button(ui, "Close", Vec2::new(82.0, 30.0)).clicked() {
                        dialogs.errors_open = false;
                    }
                });
            });
        });
    if !open {
        dialogs.errors_open = false;
    }
}

/// Custom arbitrary OCIO colorspace override dialog (returns `Some((path_key, cs_name))`).
pub fn show_custom_colorspace_dialog(
    ctx: &egui::Context,
    dialogs: &mut DialogStates,
    ocio: Option<&OcioConfig>,
) -> Option<(String, String)> {
    if !dialogs.custom_cs_open {
        return None;
    }
    let mut result = None;
    let mut open = dialogs.custom_cs_open;
    egui::Window::new("Custom Input Colorspace Override")
        .open(&mut open)
        .collapsible(false)
        .resizable(false)
        .default_width(400.0)
        .show(ctx, |ui| {
            ui.label(
                RichText::new("Enter any colorspace name defined in your active OCIO config:")
                    .size(11.5)
                    .color(TEXT_MUTED),
            );
            ui.add_space(6.0);
            ui.add(
                egui::TextEdit::singleline(&mut dialogs.custom_cs_draft)
                    .hint_text("e.g. ACEScg, Utility - Linear - sRGB, Raw")
                    .desired_width(f32::INFINITY),
            );
            if let Some(cfg) = ocio {
                let spaces = cfg.colorspace_names();
                if !spaces.is_empty() {
                    ui.add_space(6.0);
                    ComboBox::from_id_salt("custom_cs_picker")
                        .selected_text("Pick from loaded OCIO config…")
                        .width(ui.available_width())
                        .show_ui(ui, |ui| {
                            for sp in spaces.iter().take(80) {
                                if ui.selectable_label(dialogs.custom_cs_draft == *sp, sp).clicked()
                                {
                                    dialogs.custom_cs_draft = sp.clone();
                                }
                            }
                        });
                }
            }
            ui.add_space(10.0);
            ui.horizontal(|ui| {
                ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                    if primary_button(ui, "Apply Override", Vec2::new(124.0, 30.0)).clicked()
                        && !dialogs.custom_cs_draft.trim().is_empty()
                    {
                        if let Some(target) = dialogs.custom_cs_target_path.clone() {
                            result = Some((target, dialogs.custom_cs_draft.trim().to_string()));
                        }
                        dialogs.custom_cs_open = false;
                    }
                    if outline_button(ui, "Cancel", Vec2::new(82.0, 30.0)).clicked() {
                        dialogs.custom_cs_open = false;
                    }
                });
            });
        });
    if !open {
        dialogs.custom_cs_open = false;
    }
    result
}

pub fn show_exr_inspector_dialog(ctx: &egui::Context, dialogs: &mut DialogStates) {
    if !dialogs.exr_inspect_open {
        return;
    }
    let mut open = dialogs.exr_inspect_open;
    egui::Window::new("EXR Header Inspector")
        .open(&mut open)
        .collapsible(false)
        .default_width(480.0)
        .show(ctx, |ui| {
            if let Some(p) = &dialogs.exr_inspect_path {
                ui.label(RichText::new(p.display().to_string()).size(11.0).color(TEXT_MUTED));
                ui.add_space(6.0);
            }
            match &dialogs.exr_inspect_result {
                Some(Ok(h)) => {
                    section_card(ui, "Geometry & Encoding", ACCENT_AMBER, |ui| {
                        let overscan = h.data_x != h.full_x
                            || h.data_y != h.full_y
                            || h.data_width != h.full_width
                            || h.data_height != h.full_height;
                        ui.label(format!(
                            "displayWindow: ({}, {}) {}×{}",
                            h.full_x, h.full_y, h.full_width, h.full_height
                        ));
                        ui.label(format!(
                            "dataWindow:    ({}, {}) {}×{}",
                            h.data_x, h.data_y, h.data_width, h.data_height
                        ));
                        if overscan {
                            pill_badge(
                                ui,
                                "Normalized to displayWindow on read (no stretched edges)",
                                ACCENT_GREEN_BRIGHT,
                                ACCENT_GREEN.gamma_multiply(0.18),
                            );
                        }
                        ui.add_space(4.0);
                        ui.label(format!("Compression:   {}", h.compression));
                        ui.label(format!("Bit Depth:     {}-bit float", h.bit_depth_hint));
                        ui.label(format!(
                            "Colorspace:    {}",
                            h.colorspace.as_deref().unwrap_or("(none / implicit)")
                        ));
                        ui.label(format!("Channels ({}): {}", h.channels, h.channel_names.join(", ")));
                        if let Some(ch) = h.chromaticities {
                            ui.label(format!(
                                "Chromaticities: R({:.4},{:.4}) G({:.4},{:.4}) B({:.4},{:.4}) W({:.4},{:.4})",
                                ch[0], ch[1], ch[2], ch[3], ch[4], ch[5], ch[6], ch[7]
                            ));
                        }
                    });
                }
                Some(Err(e)) => {
                    ui.label(RichText::new(format!("Could not read EXR header: {e}")).color(ACCENT_RED));
                }
                None => {}
            }
            ui.horizontal(|ui| {
                ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                    if primary_button(ui, "Close", Vec2::new(82.0, 30.0)).clicked() {
                        dialogs.exr_inspect_open = false;
                    }
                });
            });
        });
    if !open {
        dialogs.exr_inspect_open = false;
    }
}
