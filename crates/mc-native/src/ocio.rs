use std::path::{Path, PathBuf};
use std::sync::Arc;

use cxx::UniquePtr;
use thiserror::Error;

use crate::ffi::ffi;

#[derive(Debug, Error)]
pub enum OcioError {
    #[error("OpenColorIO config not found: {0}")]
    ConfigNotFound(String),
    #[error("OpenColorIO colorspace not found (input='{input}', output='{output}')")]
    ColorspaceNotFound { input: String, output: String },
    #[error("OpenColorIO error: {0}")]
    Native(String),
}

/// Official OpenColorIO 2.5 built-in ACES 2.0 CG config URI (v4.0.0).
pub const ACES_2_0_CG_URI: &str = "ocio://cg-config-v4.0.0_aces-v2.0_ocio-v2.5";
/// Official OpenColorIO 2.5 built-in ACES 2.0 Studio config URI (v4.0.0, includes camera log spaces).
pub const ACES_2_0_STUDIO_URI: &str = "ocio://studio-config-v4.0.0_aces-v2.0_ocio-v2.5";
/// Official OpenColorIO built-in ACES 1.3 CG config URI (v2.2.0).
pub const ACES_1_3_CG_URI: &str = "ocio://cg-config-v2.2.0_aces-v1.3_ocio-v2.4";

#[derive(Debug, Clone)]
pub struct BuiltinOcioConfig {
    pub name: String,
    pub ui_name: String,
    pub is_recommended: bool,
}

pub fn builtin_ocio_configs() -> Vec<BuiltinOcioConfig> {
    ffi::ocio_builtin_configs()
        .into_iter()
        .map(|b| BuiltinOcioConfig {
            name: b.name,
            ui_name: b.ui_name,
            is_recommended: b.is_recommended,
        })
        .collect()
}

pub const UI_COLORSPACES: &[&str] = &[
    "sRGB - Texture",
    "Linear Rec.709 (sRGB)",
    "sRGB - Display",
    "Rec.1886 Rec.709 - Display",
    "Rec.1886 Rec.2020 - Display",
    "Rec.2100-HLG - Display",
    "Rec.2100-PQ - Display",
    "ST2084-P3-D65 - Display",
    "Display P3 - Display",
    "Gamma 2.2 Rec.709 - Display",
    "P3-D60 - Display",
    "P3-D65 - Display",
    "P3-DCI - Display",
    "ACEScg",
    "ACES2065-1",
    "ACEScct",
    "Raw",
];

fn ocio_alias_to_ui(key: &str) -> Option<&'static str> {
    match key {
        "lin_ap1_scene" | "lin_ap1" | "acescg" => Some("ACEScg"),
        "aces2065_1" => Some("ACES2065-1"),
        "acescct" | "acescct_ap1" => Some("ACEScct"),
        "srgb_texture" | "srgb_tex" | "srgb_tx" | "srgb_rec709_scene"
        | "srgb_encoded_rec709_srgb" => Some("sRGB - Texture"),
        "lin_srgb" | "lin_rec709_scene" | "lin_rec709_srgb" => Some("Linear Rec.709 (sRGB)"),
        "srgb_display" | "srgb-display" | "srgb_rec709_display" => Some("sRGB - Display"),
        "g22_rec709_display" => Some("Gamma 2.2 Rec.709 - Display"),
        "displayp3_display" | "srgb_p3d65_display" => Some("Display P3 - Display"),
        "rec1886_rec709_display" => Some("Rec.1886 Rec.709 - Display"),
        "rec1886_rec2020_display" => Some("Rec.1886 Rec.2020 - Display"),
        "rec2100_hlg_display" => Some("Rec.2100-HLG - Display"),
        "rec2100_pq_display" => Some("Rec.2100-PQ - Display"),
        "st2084_p3_d65_display" => Some("ST2084-P3-D65 - Display"),
        "p3_d60_display" => Some("P3-D60 - Display"),
        "p3_d65_display" => Some("P3-D65 - Display"),
        "p3_dci_display" => Some("P3-DCI - Display"),
        "raw" | "data" => Some("Raw"),
        _ => None,
    }
}

fn ocio_candidates_for_ui(name: &str) -> &'static [&'static str] {
    match name {
        "sRGB - Texture" => &[
            "sRGB Encoded Rec.709 (sRGB)",
            "sRGB - Texture",
            "Utility - sRGB - Texture",
            "srgb_texture",
            "srgb_rec709_scene",
        ],
        "Linear Rec.709 (sRGB)" => &[
            "Linear Rec.709 (sRGB)",
            "Utility - Linear - sRGB",
            "Utility - Linear - Rec.709",
            "lin_srgb",
            "lin_rec709_scene",
        ],
        "sRGB - Display" => &["sRGB - Display", "srgb_rec709_display", "Output - sRGB", "Output - Rec.709"],
        "Gamma 2.2 Rec.709 - Display" => &["Gamma 2.2 Rec.709 - Display", "g22_rec709_display"],
        "Display P3 - Display" => &["Display P3 - Display", "displayp3_display", "P3-D65 - Display"],
        "Rec.1886 Rec.709 - Display" => &["Rec.1886 Rec.709 - Display", "Output - Rec.709"],
        "Rec.1886 Rec.2020 - Display" => &["Rec.1886 Rec.2020 - Display", "Output - Rec.2020"],
        "Rec.2100-HLG - Display" => &["Rec.2100-HLG - Display", "Output - Rec.2100 HLG", "Output - Rec.2100-HLG"],
        "Rec.2100-PQ - Display" => &["Rec.2100-PQ - Display", "Output - Rec.2100 PQ", "Output - Rec.2100-PQ"],
        "ST2084-P3-D65 - Display" => &["ST2084-P3-D65 - Display", "Output - ST2084-P3-D65", "Output - P3-D65 ST2084"],
        "P3-D60 - Display" => &["P3-D60 - Display", "Output - P3-D60"],
        "P3-D65 - Display" => &["P3-D65 - Display", "Output - P3-D65"],
        "P3-DCI - Display" => &["P3-DCI - Display", "Output - P3-DCI", "Output - DCI-P3"],
        "ACEScg" => &["ACEScg", "ACES - ACEScg", "lin_ap1_scene"],
        "ACES2065-1" => &["ACES2065-1", "ACES - ACES2065-1"],
        "ACEScct" => &["ACEScct", "ACES - ACEScct"],
        "Raw" => &["Raw", "Utility - Raw"],
        _ => &[],
    }
}

fn normalize_alnum(text: &str) -> String {
    text.chars()
        .filter(|c| c.is_ascii_alphanumeric())
        .map(|c| c.to_ascii_lowercase())
        .collect()
}

pub fn ocio_version() -> String {
    ffi::ocio_version()
}

pub fn find_bundled_ocio_config() -> Option<PathBuf> {
    let rel = Path::new("assets").join("ocio").join("ACES-1.3").join("config.ocio");
    let mut roots: Vec<PathBuf> = Vec::new();
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            roots.push(dir.to_path_buf());
            if let Some(p1) = dir.parent() {
                roots.push(p1.to_path_buf());
                if let Some(p2) = p1.parent() {
                    roots.push(p2.to_path_buf());
                }
            }
        }
    }
    if let Ok(cwd) = std::env::current_dir() {
        roots.push(cwd.clone());
        if let Some(p1) = cwd.parent() {
            roots.push(p1.to_path_buf());
            if let Some(p2) = p1.parent() {
                roots.push(p2.to_path_buf());
            }
        }
    }
    if let Ok(manifest) = std::env::var("CARGO_MANIFEST_DIR") {
        let m = PathBuf::from(manifest);
        roots.push(m.clone());
        if let Some(p1) = m.parent() {
            roots.push(p1.to_path_buf());
            if let Some(p2) = p1.parent() {
                roots.push(p2.to_path_buf());
            }
        }
    }

    for root in roots {
        let candidate = root.join(&rel);
        if candidate.is_file() {
            return Some(candidate);
        }
    }
    None
}

#[derive(Clone)]
pub struct OcioConfig {
    handle: Arc<UniquePtr<ffi::OcioConfigHandle>>,
    path: Option<PathBuf>,
    source_spec: String,
}

#[derive(Clone)]
pub struct CpuProcessor {
    handle: Arc<UniquePtr<ffi::OcioCpuProcHandle>>,
}

#[derive(Debug, Clone)]
pub struct BakedLut3D {
    pub edge_len: u32,
    /// `edge_len^3 * 4` RGBA f32 values ready for `wgpu::TextureDimension::D3`.
    pub rgba_data: Vec<f32>,
}

impl OcioConfig {
    pub fn from_file(path: &Path) -> Result<Self, OcioError> {
        let p_str = path.to_string_lossy();
        if p_str.starts_with("ocio://") {
            return Self::from_builtin(&p_str);
        }
        if !path.is_file() {
            return Err(OcioError::ConfigNotFound(path.display().to_string()));
        }
        let handle = ffi::ocio_config_from_file(&p_str)
            .map_err(|e| OcioError::Native(e.what().to_string()))?;
        Ok(Self {
            handle: Arc::new(handle),
            path: Some(path.to_path_buf()),
            source_spec: p_str.to_string(),
        })
    }

    pub fn from_builtin(uri_or_name: &str) -> Result<Self, OcioError> {
        let handle = ffi::ocio_config_from_builtin(uri_or_name)
            .map_err(|e| OcioError::Native(e.what().to_string()))?;
        Ok(Self {
            handle: Arc::new(handle),
            path: None,
            source_spec: uri_or_name.to_string(),
        })
    }

    pub fn from_spec(spec: &str) -> Result<Self, OcioError> {
        let trimmed = spec.trim();
        if trimmed.starts_with("ocio://") {
            Self::from_builtin(trimmed)
        } else {
            Self::from_file(Path::new(trimmed))
        }
    }

    pub fn aces_2_0_cg() -> Result<Self, OcioError> {
        Self::from_builtin(ACES_2_0_CG_URI)
    }

    pub fn aces_2_0_studio() -> Result<Self, OcioError> {
        Self::from_builtin(ACES_2_0_STUDIO_URI)
    }

    pub fn bundled_default() -> Result<Self, OcioError> {
        if let Some(path) = find_bundled_ocio_config() {
            return Self::from_file(&path);
        }
        if let Ok(cfg) = Self::from_builtin(ACES_1_3_CG_URI) {
            return Ok(cfg);
        }
        let handle = ffi::ocio_config_from_env()
            .map_err(|e| OcioError::Native(e.what().to_string()))?;
        Ok(Self {
            handle: Arc::new(handle),
            path: None,
            source_spec: "env".to_string(),
        })
    }

    pub fn config_path(&self) -> Option<&Path> {
        self.path.as_deref()
    }

    pub fn source_spec(&self) -> &str {
        &self.source_spec
    }

    pub fn name(&self) -> String {
        ffi::ocio_config_name(&self.handle)
    }

    pub fn colorspace_names(&self) -> Vec<String> {
        ffi::ocio_config_colorspaces(&self.handle)
    }

    pub fn scene_colorspace_names(&self) -> Vec<String> {
        ffi::ocio_config_scene_colorspaces(&self.handle)
    }

    pub fn all_colorspace_names(&self) -> Vec<String> {
        ffi::ocio_config_all_colorspaces(&self.handle)
    }

    pub fn displays(&self) -> Vec<String> {
        ffi::ocio_config_displays(&self.handle)
    }

    pub fn views(&self, display: &str) -> Vec<String> {
        ffi::ocio_config_views(&self.handle, display)
    }

    pub fn default_view(&self, display: &str) -> String {
        ffi::ocio_config_default_view(&self.handle, display)
    }

    pub fn is_scene_space(&self, name: &str) -> bool {
        ffi::ocio_config_is_scene_space(&self.handle, name)
    }

    pub fn is_display_space(&self, name: &str) -> bool {
        ffi::ocio_config_is_display_space(&self.handle, name)
    }

    pub fn resolve_colorspace(&self, raw_name: &str) -> Option<String> {
        let cleaned = raw_name.replace(" (No Conversion)", "");
        let alias_key = cleaned.trim().to_ascii_lowercase();
        let alias_norm: String = alias_key
            .chars()
            .map(|c| if c.is_ascii_alphanumeric() { c } else { '_' })
            .collect::<String>()
            .trim_matches('_')
            .to_string();

        let mapped = ocio_alias_to_ui(&alias_key)
            .or_else(|| ocio_alias_to_ui(&alias_norm))
            .unwrap_or(cleaned.trim());

        if ffi::ocio_config_has_colorspace(&self.handle, mapped) {
            return Some(mapped.to_string());
        }

        for candidate in ocio_candidates_for_ui(mapped) {
            if ffi::ocio_config_has_colorspace(&self.handle, candidate) {
                return Some((*candidate).to_string());
            }
        }

        let all_names = self.all_colorspace_names();
        for cs_name in &all_names {
            for alias in ffi::ocio_config_aliases(&self.handle, cs_name) {
                if alias.trim().eq_ignore_ascii_case(&alias_key) {
                    return Some(cs_name.clone());
                }
            }
        }

        let target = normalize_alnum(mapped);
        for cs_name in all_names {
            if normalize_alnum(&cs_name) == target {
                return Some(cs_name);
            }
        }
        None
    }

    pub fn processor(&self, input_cs: &str, output_cs: &str) -> Result<CpuProcessor, OcioError> {
        self.processor_with_view(input_cs, output_cs, "")
    }

    pub fn processor_with_view(
        &self,
        input_cs: &str,
        output_cs: &str,
        view: &str,
    ) -> Result<CpuProcessor, OcioError> {
        let resolved_in = self.resolve_colorspace(input_cs).ok_or_else(|| {
            OcioError::ColorspaceNotFound {
                input: input_cs.to_string(),
                output: output_cs.to_string(),
            }
        })?;
        let resolved_out = self.resolve_colorspace(output_cs).ok_or_else(|| {
            OcioError::ColorspaceNotFound {
                input: input_cs.to_string(),
                output: output_cs.to_string(),
            }
        })?;

        let handle = ffi::ocio_create_processor_with_view(
            &self.handle,
            &resolved_in,
            &resolved_out,
            view.trim(),
        )
        .map_err(|e| OcioError::Native(e.what().to_string()))?;
        Ok(CpuProcessor {
            handle: Arc::new(handle),
        })
    }

    pub fn display_processor(
        &self,
        input_cs: &str,
        display: &str,
        view: &str,
    ) -> Result<CpuProcessor, OcioError> {
        let resolved_in = self.resolve_colorspace(input_cs).ok_or_else(|| {
            OcioError::ColorspaceNotFound {
                input: input_cs.to_string(),
                output: display.to_string(),
            }
        })?;
        let resolved_disp = self
            .resolve_colorspace(display)
            .unwrap_or_else(|| display.to_string());
        let handle = ffi::ocio_create_display_processor(&self.handle, &resolved_in, &resolved_disp, view)
            .map_err(|e| OcioError::Native(e.what().to_string()))?;
        Ok(CpuProcessor {
            handle: Arc::new(handle),
        })
    }

    pub fn bake_viewport_lut3d(
        &self,
        input_cs: &str,
        output_cs: &str,
        edge_len: u32,
    ) -> Result<BakedLut3D, OcioError> {
        let proc = self.processor(input_cs, output_cs)?;
        proc.bake_lut3d(edge_len)
    }
}

impl CpuProcessor {
    pub fn apply_rgb_f32(&self, pixels: &mut [f32]) -> Result<(), OcioError> {
        ffi::ocio_apply_rgb_f32(&self.handle, pixels)
            .map_err(|e| OcioError::Native(e.what().to_string()))
    }

    pub fn apply_rgba_f32(&self, pixels: &mut [f32]) -> Result<(), OcioError> {
        ffi::ocio_apply_rgba_f32(&self.handle, pixels)
            .map_err(|e| OcioError::Native(e.what().to_string()))
    }

    pub fn apply_interleaved(&self, pixels: &mut [f32], channels: u32) -> Result<(), OcioError> {
        match channels {
            1 => {
                let mut rgb = Vec::with_capacity(pixels.len() * 3);
                for &v in pixels.iter() {
                    rgb.push(v);
                    rgb.push(v);
                    rgb.push(v);
                }
                self.apply_rgb_f32(&mut rgb)?;
                for (dst, chunk) in pixels.iter_mut().zip(rgb.chunks_exact(3)) {
                    *dst = 0.2126 * chunk[0] + 0.7152 * chunk[1] + 0.0722 * chunk[2];
                }
                Ok(())
            }
            3 => self.apply_rgb_f32(pixels),
            4 => self.apply_rgba_f32(pixels),
            c if c > 4 => {
                let c = c as usize;
                let n_px = pixels.len() / c;
                let mut rgb = vec![0.0f32; n_px * 3];
                for i in 0..n_px {
                    rgb[i * 3] = pixels[i * c];
                    rgb[i * 3 + 1] = pixels[i * c + 1];
                    rgb[i * 3 + 2] = pixels[i * c + 2];
                }
                self.apply_rgb_f32(&mut rgb)?;
                for i in 0..n_px {
                    pixels[i * c] = rgb[i * 3];
                    pixels[i * c + 1] = rgb[i * 3 + 1];
                    pixels[i * c + 2] = rgb[i * 3 + 2];
                }
                Ok(())
            }
            _ => Ok(()),
        }
    }

    pub fn bake_lut3d(&self, edge_len: u32) -> Result<BakedLut3D, OcioError> {
        let rgba_data = ffi::ocio_bake_lut3d(&self.handle, edge_len)
            .map_err(|e| OcioError::Native(e.what().to_string()))?;
        Ok(BakedLut3D {
            edge_len,
            rgba_data,
        })
    }
}
