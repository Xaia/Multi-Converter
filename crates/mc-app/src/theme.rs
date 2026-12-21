use egui::{
    Align, Color32, CornerRadius, FontId, Frame, Layout, Margin, Painter, Pos2, Rect, Response,
    RichText, Sense, Stroke, Style, Ui, Vec2, Visuals,
};

// Material-3 inspired dark surface hierarchy grounded in Multi-Converter's dark studio palette
pub const BG_CANVAS: Color32 = Color32::from_rgb(0x14, 0x14, 0x16);
pub const BG_SURFACE_LOW: Color32 = Color32::from_rgb(0x19, 0x1A, 0x1D);
pub const BG_CARD: Color32 = Color32::from_rgb(0x1E, 0x1F, 0x23);
pub const BG_CARD_HIGH: Color32 = Color32::from_rgb(0x25, 0x27, 0x2C);
pub const BG_INPUT: Color32 = Color32::from_rgb(0x27, 0x29, 0x2F);
pub const BG_HOVER: Color32 = Color32::from_rgb(0x32, 0x35, 0x3D);
pub const BG_ACTIVE: Color32 = Color32::from_rgb(0x3B, 0x3F, 0x49);

pub const BORDER_SUBTLE: Color32 = Color32::from_rgb(0x2C, 0x2E, 0x35);
pub const BORDER_STRONG: Color32 = Color32::from_rgb(0x3E, 0x41, 0x4B);

// Signature accents (matched to Python app + Material dark contrast)
pub const ACCENT_BLUE: Color32 = Color32::from_rgb(0x4A, 0x9E, 0xFF);
pub const ACCENT_BLUE_SOFT: Color32 = Color32::from_rgb(0x1F, 0x33, 0x4B);
pub const ACCENT_GREEN: Color32 = Color32::from_rgb(0x10, 0xB9, 0x81);
pub const ACCENT_GREEN_BRIGHT: Color32 = Color32::from_rgb(0x4A, 0xDE, 0x80);
pub const ACCENT_TEAL: Color32 = Color32::from_rgb(0x14, 0xB8, 0xA6);
pub const ACCENT_AMBER: Color32 = Color32::from_rgb(0xF5, 0x9E, 0x0B);
pub const ACCENT_PLAYHEAD: Color32 = Color32::from_rgb(0xFF, 0xB4, 0x3C);
pub const ACCENT_PURPLE: Color32 = Color32::from_rgb(0x8B, 0x5C, 0xF6);
pub const ACCENT_PINK: Color32 = Color32::from_rgb(0xEC, 0x48, 0x99);
pub const ACCENT_CYAN: Color32 = Color32::from_rgb(0x06, 0xB6, 0xD4);
pub const ACCENT_RED: Color32 = Color32::from_rgb(0xE8, 0x48, 0x55);

pub const TEXT_HEADING: Color32 = Color32::from_rgb(0xF3, 0xF4, 0xF6);
pub const TEXT_PRIMARY: Color32 = Color32::from_rgb(0xE5, 0xE7, 0xEB);
pub const TEXT_SECONDARY: Color32 = Color32::from_rgb(0xB3, 0xBA, 0xC6);
pub const TEXT_MUTED: Color32 = Color32::from_rgb(0x88, 0x8E, 0x99);
pub const TEXT_HINT: Color32 = Color32::from_rgb(0x63, 0x69, 0x74);

pub const CLIP_PALETTE: [Color32; 6] = [
    Color32::from_rgb(56, 134, 224),
    Color32::from_rgb(16, 165, 116),
    Color32::from_rgb(217, 138, 12),
    Color32::from_rgb(124, 82, 222),
    Color32::from_rgb(212, 62, 138),
    Color32::from_rgb(18, 168, 196),
];

pub fn apply_studio_theme(ctx: &egui::Context) {
    let mut style = Style::default();
    let mut v = Visuals::dark();

    v.panel_fill = BG_CANVAS;
    v.window_fill = BG_CARD;
    v.faint_bg_color = BG_SURFACE_LOW;
    v.extreme_bg_color = Color32::from_rgb(0x10, 0x11, 0x13);
    v.override_text_color = Some(TEXT_PRIMARY);
    v.selection.bg_fill = ACCENT_BLUE_SOFT;
    v.selection.stroke = Stroke::new(1.0, ACCENT_BLUE);
    v.hyperlink_color = ACCENT_BLUE;

    // Non-interactive surfaces
    v.widgets.noninteractive.bg_fill = BG_CARD;
    v.widgets.noninteractive.weak_bg_fill = BG_SURFACE_LOW;
    v.widgets.noninteractive.bg_stroke = Stroke::new(1.0, BORDER_SUBTLE);
    v.widgets.noninteractive.fg_stroke = Stroke::new(1.0, TEXT_PRIMARY);
    v.widgets.noninteractive.corner_radius = CornerRadius::same(8);

    // Inactive controls (Material tonal filled inputs & buttons with crisp outline)
    v.widgets.inactive.bg_fill = BG_INPUT;
    v.widgets.inactive.weak_bg_fill = BG_INPUT;
    v.widgets.inactive.bg_stroke = Stroke::new(1.0, Color32::from_rgb(0x3A, 0x3D, 0x47));
    v.widgets.inactive.fg_stroke = Stroke::new(1.0, TEXT_PRIMARY);
    v.widgets.inactive.corner_radius = CornerRadius::same(8);

    // Hovered controls
    v.widgets.hovered.bg_fill = BG_HOVER;
    v.widgets.hovered.weak_bg_fill = BG_HOVER;
    v.widgets.hovered.bg_stroke = Stroke::new(1.0, ACCENT_BLUE);
    v.widgets.hovered.fg_stroke = Stroke::new(1.0, TEXT_HEADING);
    v.widgets.hovered.corner_radius = CornerRadius::same(8);
    v.widgets.hovered.expansion = 0.0;

    // Active / pressed controls
    v.widgets.active.bg_fill = BG_ACTIVE;
    v.widgets.active.weak_bg_fill = BG_ACTIVE;
    v.widgets.active.bg_stroke = Stroke::new(1.2, ACCENT_BLUE);
    v.widgets.active.fg_stroke = Stroke::new(1.0, Color32::WHITE);
    v.widgets.active.corner_radius = CornerRadius::same(8);
    v.widgets.active.expansion = 0.0;

    // Open combo / menu triggers
    v.widgets.open.bg_fill = BG_CARD_HIGH;
    v.widgets.open.weak_bg_fill = BG_CARD_HIGH;
    v.widgets.open.bg_stroke = Stroke::new(1.2, ACCENT_BLUE);
    v.widgets.open.fg_stroke = Stroke::new(1.0, TEXT_HEADING);
    v.widgets.open.corner_radius = CornerRadius::same(8);

    v.window_corner_radius = CornerRadius::same(12);
    v.window_stroke = Stroke::new(1.0, BORDER_STRONG);
    v.menu_corner_radius = CornerRadius::same(10);
    v.popup_shadow = egui::epaint::Shadow {
        offset: [0, 4],
        blur: 14,
        spread: 0,
        color: Color32::from_black_alpha(120),
    };
    v.window_shadow = egui::epaint::Shadow {
        offset: [0, 8],
        blur: 24,
        spread: 0,
        color: Color32::from_black_alpha(145),
    };

    style.visuals = v;
    style.spacing.item_spacing = egui::vec2(8.0, 8.0);
    style.spacing.button_padding = egui::vec2(12.0, 6.0);
    style.spacing.interact_size = egui::vec2(40.0, 28.0);
    style.spacing.combo_height = 280.0;
    style.spacing.slider_width = 160.0;

    // Slim modern scrollbars matching Python app_theme.py
    style.spacing.scroll = egui::style::ScrollStyle {
        floating: true,
        bar_width: 7.0,
        handle_min_length: 32.0,
        bar_inner_margin: 3.0,
        bar_outer_margin: 2.0,
        floating_width: 4.0,
        floating_allocated_width: 0.0,
        foreground_color: false,
        dormant_background_opacity: 0.0,
        active_background_opacity: 0.12,
        interact_background_opacity: 0.2,
        dormant_handle_opacity: 0.28,
        active_handle_opacity: 0.6,
        interact_handle_opacity: 0.9,
    };

    ctx.set_style(style);
}

/// Elevated Material surface card with accent pill header.
pub fn section_card(
    ui: &mut Ui,
    title: &str,
    accent: Color32,
    add_contents: impl FnOnce(&mut Ui),
) {
    section_card_header(ui, title, accent, None, add_contents);
}

/// Elevated Material surface card with optional right-aligned status pill or subtitle.
pub fn section_card_header(
    ui: &mut Ui,
    title: &str,
    accent: Color32,
    right_hint: Option<(&str, Color32)>,
    add_contents: impl FnOnce(&mut Ui),
) {
    Frame::new()
        .fill(BG_CARD)
        .stroke(Stroke::new(1.0, BORDER_SUBTLE))
        .corner_radius(CornerRadius::same(12))
        .inner_margin(Margin::symmetric(16, 13))
        .show(ui, |ui| {
            ui.set_min_width(ui.available_width());
            ui.horizontal(|ui| {
                let (bar_rect, _) =
                    ui.allocate_exact_size(egui::vec2(3.5, 16.0), Sense::hover());
                ui.painter().rect_filled(bar_rect, 2.0, accent);
                ui.add_space(4.0);
                ui.label(
                    RichText::new(title)
                        .strong()
                        .size(13.5)
                        .color(TEXT_HEADING),
                );
                if let Some((hint, col)) = right_hint {
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        pill_badge(ui, hint, col, col.gamma_multiply(0.16));
                    });
                }
            });
            ui.add_space(8.0);
            add_contents(ui);
        });
    ui.add_space(8.0);
}

/// Consistent Material form row with a strictly fixed-width left label column and flush-right control column.
pub fn form_row(ui: &mut Ui, label: &str, add_control: impl FnOnce(&mut Ui, f32)) {
    form_row_with_label_width(ui, label, 132.0, add_control);
}

/// Compact form row for narrower sidebars (e.g. Quick Edit inspector).
pub fn form_row_compact(ui: &mut Ui, label: &str, add_control: impl FnOnce(&mut Ui, f32)) {
    form_row_with_label_width(ui, label, 96.0, add_control);
}

fn form_row_with_label_width(
    ui: &mut Ui,
    label: &str,
    fixed_label_w: f32,
    add_control: impl FnOnce(&mut Ui, f32),
) {
    let total_w = ui.available_width();
    let gap = 10.0;
    let label_w = fixed_label_w.min((total_w * 0.38).max(72.0));
    let ctrl_w = (total_w - label_w - gap).max(110.0);

    ui.horizontal(|ui| {
        ui.spacing_mut().item_spacing.x = gap;
        ui.allocate_ui_with_layout(
            Vec2::new(label_w, 28.0),
            Layout::left_to_right(Align::Center),
            |ui| {
                ui.set_min_width(label_w);
                ui.set_max_width(label_w);
                ui.label(RichText::new(label).size(12.0).color(TEXT_MUTED));
            },
        );
        ui.allocate_ui_with_layout(
            Vec2::new(ctrl_w, 28.0),
            Layout::left_to_right(Align::Center),
            |ui| {
                ui.spacing_mut().item_spacing.x = 8.0;
                ui.set_min_width(ctrl_w);
                ui.set_max_width(ctrl_w);
                add_control(ui, ctrl_w);
            },
        );
    });
}

/// Material rounded pill badge.
pub fn pill_badge(ui: &mut Ui, text: &str, fg: Color32, bg: Color32) {
    Frame::new()
        .fill(bg)
        .stroke(Stroke::new(1.0, fg.gamma_multiply(0.35)))
        .corner_radius(CornerRadius::same(10))
        .inner_margin(Margin::symmetric(8, 2))
        .show(ui, |ui| {
            ui.label(RichText::new(text).size(11.0).strong().color(fg));
        });
}

pub fn primary_button(ui: &mut Ui, label: &str, min_size: Vec2) -> Response {
    let enabled = ui.is_enabled();
    let (fill, text_col) = if enabled {
        (ACCENT_BLUE, Color32::WHITE)
    } else {
        (BG_CARD_HIGH, TEXT_MUTED)
    };
    ui.add(
        egui::Button::new(RichText::new(label).strong().size(13.5).color(text_col))
            .fill(fill)
            .stroke(if enabled {
                Stroke::NONE
            } else {
                Stroke::new(1.0, BORDER_SUBTLE)
            })
            .corner_radius(CornerRadius::same(9))
            .min_size(min_size),
    )
}

pub fn danger_button(ui: &mut Ui, label: &str, min_size: Vec2) -> Response {
    let enabled = ui.is_enabled();
    let (fill, text_col) = if enabled {
        (ACCENT_RED, Color32::WHITE)
    } else {
        (BG_CARD_HIGH, TEXT_MUTED)
    };
    ui.add(
        egui::Button::new(RichText::new(label).strong().size(13.5).color(text_col))
            .fill(fill)
            .stroke(if enabled {
                Stroke::NONE
            } else {
                Stroke::new(1.0, BORDER_SUBTLE)
            })
            .corner_radius(CornerRadius::same(9))
            .min_size(min_size),
    )
}

pub fn tonal_button(ui: &mut Ui, label: &str, min_size: Vec2) -> Response {
    ui.add(
        egui::Button::new(RichText::new(label).size(12.0).color(TEXT_PRIMARY))
            .fill(BG_CARD_HIGH)
            .stroke(Stroke::new(1.0, BORDER_SUBTLE))
            .corner_radius(CornerRadius::same(8))
            .min_size(min_size),
    )
}

pub fn outline_button(ui: &mut Ui, label: &str, min_size: Vec2) -> Response {
    ui.add(
        egui::Button::new(RichText::new(label).size(12.0).color(TEXT_SECONDARY))
            .fill(Color32::TRANSPARENT)
            .stroke(Stroke::new(1.0, BORDER_STRONG))
            .corner_radius(CornerRadius::same(8))
            .min_size(min_size),
    )
}

/// Smooth Python-style blue (#4a9eff) -> green (#10b981) horizontal gradient progress bar.
pub fn gradient_progress_bar(ui: &mut Ui, fraction: f32, height: f32) {
    let frac = fraction.clamp(0.0, 1.0);
    let (rect, _) = ui.allocate_exact_size(Vec2::new(ui.available_width(), height), Sense::hover());
    let painter = ui.painter();
    let rad = (height * 0.5).round() as u8;
    painter.rect_filled(rect, CornerRadius::same(rad), BG_INPUT);

    let fill_w = rect.width() * frac;
    if fill_w > 1.0 {
        let steps = 20usize;
        let seg_w = fill_w / steps as f32;
        for i in 0..steps {
            let t = i as f32 / (steps - 1) as f32;
            let r = (ACCENT_BLUE.r() as f32 * (1.0 - t) + ACCENT_GREEN.r() as f32 * t) as u8;
            let g = (ACCENT_BLUE.g() as f32 * (1.0 - t) + ACCENT_GREEN.g() as f32 * t) as u8;
            let b = (ACCENT_BLUE.b() as f32 * (1.0 - t) + ACCENT_GREEN.b() as f32 * t) as u8;
            let x0 = rect.min.x + i as f32 * seg_w;
            let x1 = (x0 + seg_w + 0.8).min(rect.min.x + fill_w);
            let cr = if i == 0 && i == steps - 1 {
                CornerRadius::same(rad)
            } else if i == 0 {
                CornerRadius {
                    nw: rad,
                    sw: rad,
                    ne: 0,
                    se: 0,
                }
            } else if i == steps - 1 {
                CornerRadius {
                    nw: 0,
                    sw: 0,
                    ne: rad,
                    se: rad,
                }
            } else {
                CornerRadius::ZERO
            };
            painter.rect_filled(
                Rect::from_min_max(Pos2::new(x0, rect.min.y), Pos2::new(x1, rect.max.y)),
                cr,
                Color32::from_rgb(r, g, b),
            );
        }
    }
}

/// Paints a clean dashed rounded border around `rect` (used for the drag-and-drop zone).
pub fn paint_dashed_rect(
    painter: &Painter,
    rect: Rect,
    stroke: Stroke,
    dash: f32,
    gap: f32,
) {
    let draw_edge = |a: Pos2, b: Pos2| {
        let delta = b - a;
        let len = delta.length();
        if len <= 0.1 {
            return;
        }
        let dir = delta / len;
        let mut d = 0.0f32;
        while d < len {
            let end = (d + dash).min(len);
            painter.line_segment([a + dir * d, a + dir * end], stroke);
            d += dash + gap;
        }
    };
    let inset = 6.0;
    draw_edge(
        Pos2::new(rect.min.x + inset, rect.min.y),
        Pos2::new(rect.max.x - inset, rect.min.y),
    );
    draw_edge(
        Pos2::new(rect.max.x, rect.min.y + inset),
        Pos2::new(rect.max.x, rect.max.y - inset),
    );
    draw_edge(
        Pos2::new(rect.max.x - inset, rect.max.y),
        Pos2::new(rect.min.x + inset, rect.max.y),
    );
    draw_edge(
        Pos2::new(rect.min.x, rect.max.y - inset),
        Pos2::new(rect.min.x, rect.min.y + inset),
    );
}

/// Material segmented tab button with subtle bottom active indicator bar.
pub fn tab_button(ui: &mut Ui, label: &str, active: bool, min_w: f32) -> Response {
    let desired = Vec2::new(min_w, 36.0);
    let (rect, resp) = ui.allocate_exact_size(desired, Sense::click());
    let bg = if active {
        BG_CARD_HIGH
    } else if resp.hovered() {
        BG_CARD
    } else {
        BG_SURFACE_LOW
    };
    let fg = if active {
        TEXT_HEADING
    } else if resp.hovered() {
        TEXT_PRIMARY
    } else {
        TEXT_MUTED
    };

    let painter = ui.painter();
    painter.rect_filled(rect, CornerRadius::same(9), bg);
    painter.rect_stroke(
        rect,
        CornerRadius::same(9),
        Stroke::new(1.0, if active { BORDER_STRONG } else { BORDER_SUBTLE }),
        egui::StrokeKind::Inside,
    );
    if active {
        let ind_w = (rect.width() * 0.44).max(28.0);
        let ind = Rect::from_center_size(
            Pos2::new(rect.center().x, rect.max.y - 2.5),
            Vec2::new(ind_w, 3.0),
        );
        painter.rect_filled(ind, CornerRadius::same(2), ACCENT_BLUE);
    }
    painter.text(
        rect.center(),
        egui::Align2::CENTER_CENTER,
        label,
        FontId::proportional(13.0),
        fg,
    );
    resp
}
