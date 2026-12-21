use egui::{Color32, ComboBox, CornerRadius, DragValue, RichText, Sense, Stroke, Ui, Vec2};
use mc_core::settings::{
    BitDepth, ImageConversionSettings, ImageFormat, ImageOutputMode, ResampleFilter, ScalingMode,
};
use mc_native::ExrCompression;

use crate::theme::{
    form_row, section_card, tonal_button, ACCENT_AMBER, ACCENT_BLUE, ACCENT_CYAN, ACCENT_GREEN,
    ACCENT_PINK, ACCENT_PURPLE, BORDER_SUBTLE, TEXT_HINT, TEXT_MUTED,
};

const INPUT_SPACES: &[&str] = &[
    "Auto-detect",
    "sRGB - Texture",
    "sRGB - Display",
    "Linear Rec.709 (sRGB)",
    "ACEScg",
    "ACES2065-1",
    "Raw",
];

const OUTPUT_SPACES: &[&str] = &[
    "ACEScg",
    "ACES2065-1",
    "sRGB - Texture",
    "Linear Rec.709 (sRGB)",
    "sRGB - Display",
    "Rec.1886 Rec.709 - Display",
    "Rec.1886 Rec.2020 - Display",
    "Rec.2100-HLG - Display",
    "Rec.2100-PQ - Display",
    "ST2084-P3-D65 - Display",
    "P3-D60 - Display",
    "P3-D65 - Display",
    "P3-DCI - Display",
    "Raw (No Conversion)",
];

const PNG_HDR_PRESETS: &[&str] = &[
    "BT.2100 PQ (BT.2020 primaries, full range)",
    "BT.2100 HLG (BT.2020 primaries, full range)",
    "sRGB (BT.709 primaries, full range)",
];

const SEQ_FPS: &[f64] = &[23.976, 24.0, 25.0, 30.0, 48.0, 50.0, 60.0, 120.0];
const SEQ_PRESETS: &[&str] = &[
    "ultrafast",
    "superfast",
    "veryfast",
    "faster",
    "fast",
    "medium",
    "slow",
    "slower",
    "veryslow",
];
const CANVAS_SIZES: &[&str] = &[
    "Original",
    "4K (3840x2160)",
    "1440p (2560x1440)",
    "1080p (1920x1080)",
    "720p (1280x720)",
    "480p (854x480)",
    "Custom",
];
const TILE_SIZES: &[(u32, &str)] = &[
    (0, "Scanline"),
    (32, "32×32 Tiled"),
    (64, "64×64 Tiled"),
    (128, "128×128 Tiled"),
];

pub fn show_image_panel(ui: &mut Ui, s: &mut ImageConversionSettings) {
    let is_seq_mp4 = s.output_mode == ImageOutputMode::SequenceToMp4;

    // 1. Output Format
    section_card(ui, "Output Format", ACCENT_BLUE, |ui| {
        form_row(ui, "Mode", |ui, w| {
            ComboBox::from_id_salt("img_mode")
                .selected_text(s.output_mode.label())
                .width(w)
                .show_ui(ui, |ui| {
                    for &m in ImageOutputMode::ALL {
                        if ui.selectable_value(&mut s.output_mode, m, m.label()).changed()
                            && m == ImageOutputMode::SequenceToMp4
                            && !matches!(
                                s.output_colorspace.as_str(),
                                "sRGB - Display" | "Rec.1886 Rec.709 - Display"
                            )
                        {
                            s.output_colorspace = "sRGB - Display".into();
                        }
                    }
                });
        });

        if !is_seq_mp4 {
            form_row(ui, "Format", |ui, w| {
                ComboBox::from_id_salt("img_fmt")
                    .selected_text(s.format.label())
                    .width(w)
                    .show_ui(ui, |ui| {
                        for &fmt in ImageFormat::ALL {
                            if ui.selectable_value(&mut s.format, fmt, fmt.label()).changed() {
                                let valid = BitDepth::for_format(fmt);
                                if !valid.contains(&s.bit_depth) {
                                    s.bit_depth = valid[0];
                                }
                            }
                        }
                    });
            });

            form_row(ui, "Bit Depth", |ui, w| {
                let valid = BitDepth::for_format(s.format);
                ComboBox::from_id_salt("img_depth")
                    .selected_text(s.bit_depth.label())
                    .width(w)
                    .show_ui(ui, |ui| {
                        for &d in valid {
                            ui.selectable_value(&mut s.bit_depth, d, d.label());
                        }
                    });
            });
        }
    });

    // 2. Color Management (OCIO)
    section_card(ui, "Color Management (OpenColorIO)", ACCENT_GREEN, |ui| {
        form_row(ui, "Input Space", |ui, w| {
            ComboBox::from_id_salt("img_in_cs")
                .selected_text(&s.input_colorspace)
                .width(w)
                .show_ui(ui, |ui| {
                    for &cs in INPUT_SPACES {
                        ui.selectable_value(&mut s.input_colorspace, cs.into(), cs);
                    }
                });
        });

        form_row(ui, "Output Space", |ui, w| {
            let spaces: &[&str] = if is_seq_mp4 {
                &["sRGB - Display", "Rec.1886 Rec.709 - Display"]
            } else {
                OUTPUT_SPACES
            };
            ComboBox::from_id_salt("img_out_cs")
                .selected_text(&s.output_colorspace)
                .width(w)
                .show_ui(ui, |ui| {
                    for &cs in spaces {
                        ui.selectable_value(&mut s.output_colorspace, cs.into(), cs);
                    }
                });
        });

        form_row(ui, "OCIO Config", |ui, w| {
            let mode_lbl = if s.use_custom_ocio {
                "Custom .ocio file…"
            } else {
                "Bundled (ACES 1.3 Default)"
            };
            ComboBox::from_id_salt("img_ocio_mode")
                .selected_text(mode_lbl)
                .width(w)
                .show_ui(ui, |ui| {
                    ui.selectable_value(&mut s.use_custom_ocio, false, "Bundled (ACES 1.3 Default)");
                    ui.selectable_value(&mut s.use_custom_ocio, true, "Custom .ocio file…");
                });
        });

        if s.use_custom_ocio {
            form_row(ui, "Config Path", |ui, w| {
                ui.add(
                    egui::TextEdit::singleline(&mut s.ocio_config_path)
                        .hint_text("Path to .ocio config")
                        .desired_width((w - 84.0).max(120.0)),
                );
                if tonal_button(ui, "Browse", Vec2::new(76.0, 26.0)).clicked() {
                    if let Some(p) = rfd::FileDialog::new()
                        .add_filter("OCIO Config", &["ocio"])
                        .pick_file()
                    {
                        s.ocio_config_path = p.to_string_lossy().to_string();
                    }
                }
            });
        }
    });

    // 3. Format-specific Card
    if is_seq_mp4 {
        section_card(ui, "Sequence → MP4 (Direct 16-bit Pipe)", ACCENT_CYAN, |ui| {
            form_row(ui, "Frame Rate", |ui, w| {
                ComboBox::from_id_salt("seq_fps")
                    .selected_text(format!("{} fps", s.sequence_video_fps))
                    .width(w)
                    .show_ui(ui, |ui| {
                        for &fps in SEQ_FPS {
                            ui.selectable_value(&mut s.sequence_video_fps, fps, format!("{fps} fps"));
                        }
                    });
            });

            form_row(ui, "Video Codec", |ui, w| {
                ComboBox::from_id_salt("seq_codec")
                    .selected_text(&s.sequence_video_codec)
                    .width(w)
                    .show_ui(ui, |ui| {
                        for c in ["H.264 (libx264)", "H.265 (libx265)"] {
                            ui.selectable_value(&mut s.sequence_video_codec, c.into(), c);
                        }
                    });
            });

            form_row(ui, "Preset", |ui, w| {
                ComboBox::from_id_salt("seq_preset")
                    .selected_text(&s.sequence_video_preset)
                    .width(w)
                    .show_ui(ui, |ui| {
                        for &p in SEQ_PRESETS {
                            ui.selectable_value(&mut s.sequence_video_preset, p.into(), p);
                        }
                    });
            });

            form_row(ui, "CRF Quality", |ui, w| {
                ui.spacing_mut().slider_width = (w - 64.0).max(120.0);
                ui.add(egui::Slider::new(&mut s.sequence_video_crf, 0..=51));
            });

            form_row(ui, "Canvas Size", |ui, w| {
                ComboBox::from_id_salt("seq_res")
                    .selected_text(&s.sequence_video_resolution)
                    .width(w)
                    .show_ui(ui, |ui| {
                        for &r in CANVAS_SIZES {
                            ui.selectable_value(&mut s.sequence_video_resolution, r.into(), r);
                        }
                    });
            });

            if s.sequence_video_resolution == "Custom" {
                form_row(ui, "Custom Size", |ui, _w| {
                    ui.add(
                        DragValue::new(&mut s.sequence_video_custom_width)
                            .range(2..=16384)
                            .suffix(" px"),
                    );
                    ui.label("×");
                    ui.add(
                        DragValue::new(&mut s.sequence_video_custom_height)
                            .range(2..=16384)
                            .suffix(" px"),
                    );
                });
            }

            if s.sequence_video_resolution != "Original" {
                form_row(ui, "Scaling Mode", |ui, w| {
                    ComboBox::from_id_salt("seq_scale_mode")
                        .selected_text(s.sequence_video_scaling_mode.label())
                        .width(w)
                        .show_ui(ui, |ui| {
                            for &m in ScalingMode::ALL {
                                ui.selectable_value(
                                    &mut s.sequence_video_scaling_mode,
                                    m,
                                    m.label(),
                                );
                            }
                        });
                });

                form_row(ui, "Padding Color", |ui, _w| {
                    let swatch = parse_hex_color(&s.sequence_video_pad_color);
                    let (sr, _) = ui.allocate_exact_size(Vec2::new(22.0, 22.0), Sense::hover());
                    ui.painter().rect_filled(sr, CornerRadius::same(4), swatch);
                    ui.painter().rect_stroke(
                        sr,
                        CornerRadius::same(4),
                        Stroke::new(1.0, BORDER_SUBTLE),
                        egui::StrokeKind::Inside,
                    );
                    ui.add(
                        egui::TextEdit::singleline(&mut s.sequence_video_pad_color)
                            .hint_text("#000000")
                            .desired_width(100.0),
                    );
                });
            }
        });
    } else if s.format == ImageFormat::Exr {
        section_card(ui, "EXR Options", ACCENT_AMBER, |ui| {
            form_row(ui, "Compression", |ui, w| {
                let cur = if s.exr_compression == ExrCompression::Dwaa {
                    "DWAA (Default)"
                } else {
                    s.exr_compression.label()
                };
                ComboBox::from_id_salt("exr_comp")
                    .selected_text(cur)
                    .width(w)
                    .show_ui(ui, |ui| {
                        for &c in ExrCompression::ALL {
                            let label = if c == ExrCompression::Dwaa {
                                "DWAA (Default)"
                            } else {
                                c.label()
                            };
                            ui.selectable_value(&mut s.exr_compression, c, label);
                        }
                    });
            });

            if matches!(s.exr_compression, ExrCompression::Dwaa | ExrCompression::Dwab) {
                form_row(ui, "DWA Level", |ui, w| {
                    ui.spacing_mut().slider_width = (w - 200.0).max(120.0);
                    ui.add(egui::Slider::new(&mut s.exr_dwa_level, 10.0..=200.0).fixed_decimals(0));
                    ui.label(RichText::new("(45 = visually lossless)").size(10.5).color(TEXT_HINT));
                });
            }

            form_row(ui, "Layout / Tile", |ui, w| {
                let cur_tile = TILE_SIZES
                    .iter()
                    .find(|(sz, _)| *sz == s.exr_tile_size)
                    .map(|(_, l)| *l)
                    .unwrap_or("Scanline");
                ComboBox::from_id_salt("exr_tile")
                    .selected_text(cur_tile)
                    .width(w)
                    .show_ui(ui, |ui| {
                        for &(sz, lbl) in TILE_SIZES {
                            if ui.selectable_value(&mut s.exr_tile_size, sz, lbl).changed()
                                && sz == 0
                            {
                                s.exr_generate_mipmaps = false;
                            }
                        }
                    });
            });

            form_row(ui, "Mipmaps", |ui, _w| {
                if ui
                    .checkbox(
                        &mut s.exr_generate_mipmaps,
                        "Generate Mipmaps (multi-level tiled OpenEXR)",
                    )
                    .changed()
                    && s.exr_generate_mipmaps
                    && s.exr_tile_size == 0
                {
                    s.exr_tile_size = 64;
                }
            });
        });
    } else if s.format == ImageFormat::Jpeg {
        section_card(ui, "JPEG Options", ACCENT_AMBER, |ui| {
            form_row(ui, "Quality", |ui, w| {
                ui.spacing_mut().slider_width = (w - 64.0).max(120.0);
                ui.add(egui::Slider::new(&mut s.jpeg_quality, 1..=100));
            });
        });
    } else if s.format == ImageFormat::Png {
        section_card(ui, "PNG HDR Tagging (cICP)", ACCENT_AMBER, |ui| {
            form_row(ui, "HDR Tagging", |ui, _w| {
                ui.checkbox(&mut s.png_hdr_tagging, "Enable HDR tagging (inject cICP chunk)");
            });
            ui.add_enabled_ui(s.png_hdr_tagging, |ui| {
                form_row(ui, "HDR Preset", |ui, w| {
                    ComboBox::from_id_salt("png_hdr_preset")
                        .selected_text(&s.png_hdr_preset)
                        .width(w)
                        .show_ui(ui, |ui| {
                            for &p in PNG_HDR_PRESETS {
                                ui.selectable_value(&mut s.png_hdr_preset, p.into(), p);
                            }
                        });
                });
                form_row(ui, "Metadata", |ui, _w| {
                    ui.checkbox(
                        &mut s.png_strip_conflicts,
                        "Strip conflicting chunks (sRGB / gAMA / cHRM / iCCP)",
                    );
                });
            });
        });
    }

    // 4. Scaling
    section_card(ui, "Scaling", ACCENT_AMBER, |ui| {
        form_row(ui, "Scale Factor", |ui, _w| {
            ui.add(DragValue::new(&mut s.scale_percent).range(1..=800).suffix(" %"));
        });
        form_row(ui, "Resample Filter", |ui, w| {
            ComboBox::from_id_salt("img_filter")
                .selected_text(s.resample_filter.label())
                .width(w)
                .show_ui(ui, |ui| {
                    for &f in ResampleFilter::ALL {
                        ui.selectable_value(&mut s.resample_filter, f, f.label());
                    }
                });
        });
    });

    // 5. Quick Presets
    section_card(ui, "Quick Presets", ACCENT_PURPLE, |ui| {
        ui.horizontal_wrapped(|ui| {
            if tonal_button(ui, "EXR (ACEScg) → JPG (sRGB)", Vec2::new(182.0, 28.0)).clicked() {
                s.output_mode = ImageOutputMode::ImageFiles;
                s.format = ImageFormat::Jpeg;
                s.bit_depth = BitDepth::U8;
                s.input_colorspace = "ACEScg".into();
                s.output_colorspace = "sRGB - Display".into();
                s.suffix = String::new();
            }
            if tonal_button(ui, "Images → EXR (ACEScg DWAA)", Vec2::new(196.0, 28.0)).clicked() {
                s.output_mode = ImageOutputMode::ImageFiles;
                s.format = ImageFormat::Exr;
                s.bit_depth = BitDepth::F16;
                s.exr_compression = ExrCompression::Dwaa;
                s.input_colorspace = "Auto-detect".into();
                s.output_colorspace = "ACEScg".into();
                s.suffix = String::new();
            }
            if tonal_button(ui, "EXR Seq → MP4 (BT.709)", Vec2::new(168.0, 28.0)).clicked() {
                s.output_mode = ImageOutputMode::SequenceToMp4;
                s.input_colorspace = "Auto-detect".into();
                s.output_colorspace = "sRGB - Display".into();
            }
        });
    });

    // 6. Output
    section_card(ui, "Output", ACCENT_PINK, |ui| {
        form_row(ui, "Output Folder", |ui, w| {
            ui.add(
                egui::TextEdit::singleline(&mut s.output_dir)
                    .hint_text("Same folder as input")
                    .desired_width((w - 84.0).max(120.0)),
            );
            if tonal_button(ui, "Browse", Vec2::new(76.0, 26.0)).clicked() {
                if let Some(dir) = rfd::FileDialog::new().pick_folder() {
                    s.output_dir = dir.to_string_lossy().to_string();
                }
            }
        });

        form_row(ui, "Filename Suffix", |ui, w| {
            ui.add(
                egui::TextEdit::singleline(&mut s.suffix)
                    .hint_text("(optional)")
                    .desired_width(w),
            );
        });
        ui.label(
            RichText::new("EXR reads strictly honor displayWindow (no stretched edges on overscan).")
                .size(10.5)
                .color(TEXT_MUTED),
        );
    });
}

fn parse_hex_color(raw: &str) -> Color32 {
    let hex = raw.trim().trim_start_matches('#');
    if hex.len() == 6 {
        if let (Ok(r), Ok(g), Ok(b)) = (
            u8::from_str_radix(&hex[0..2], 16),
            u8::from_str_radix(&hex[2..4], 16),
            u8::from_str_radix(&hex[4..6], 16),
        ) {
            return Color32::from_rgb(r, g, b);
        }
    }
    Color32::BLACK
}
