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

pub const UI_COLORSPACES: &[&str] = &[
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
    "ACEScg",
    "ACES2065-1",
    "Raw",
];

fn ocio_alias_to_ui(key: &str) -> Option<&'static str> {
    match key {
        "lin_ap1_scene" | "lin_ap1" | "acescg" => Some("ACEScg"),
        "aces2065_1" => Some("ACES2065-1"),
        "srgb_texture" | "srgb_tex" => Some("sRGB - Texture"),
        "lin_srgb" => Some("Linear Rec.709 (sRGB)"),
        "srgb_display" | "srgb-display" | "srgb_rec709_scene" => Some("sRGB - Display"),
        "rec1886_rec709_display" => Some("Rec.1886 Rec.709 - Display"),
        "rec1886_rec2020_display" => Some("Rec.1886 Rec.2020 - Display"),
        "rec2100_hlg_display" => Some("Rec.2100-HLG - Display"),
        "rec2100_pq_display" => Some("Rec.2100-PQ - Display"),
        "st2084_p3_d65_display" => Some("ST2084-P3-D65 - Display"),
        "p3_d60_display" => Some("P3-D60 - Display"),
        "p3_d65_display" => Some("P3-D65 - Display"),
        "p3_dci_display" => Some("P3-DCI - Display"),
        "raw" => Some("Raw"),
        _ => None,
    }
}

fn ocio_candidates_for_ui(name: &str) -> &'static [&'static str] {
    match name {
        "sRGB - Texture" => &["Utility - sRGB - Texture", "srgb_texture"],
        "Linear Rec.709 (sRGB)" => &["Utility - Linear - sRGB", "Utility - Linear - Rec.709", "lin_srgb"],
        "sRGB - Display" => &["sRGB - Display", "Output - sRGB", "Output - Rec.709"],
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
        if !path.is_file() {
            return Err(OcioError::ConfigNotFound(path.display().to_string()));
        }
        let p_str = path.to_string_lossy();
        let handle = ffi::ocio_config_from_file(&p_str)
            .map_err(|e| OcioError::Native(e.what().to_string()))?;
        Ok(Self {
            handle: Arc::new(handle),
            path: Some(path.to_path_buf()),
        })
    }

    pub fn bundled_default() -> Result<Self, OcioError> {
        if let Some(path) = find_bundled_ocio_config() {
            return Self::from_file(&path);
        }
        let handle = ffi::ocio_config_from_env()
            .map_err(|e| OcioError::Native(e.what().to_string()))?;
        Ok(Self {
            handle: Arc::new(handle),
            path: None,
        })
    }

    pub fn config_path(&self) -> Option<&Path> {
        self.path.as_deref()
    }

    pub fn colorspace_names(&self) -> Vec<String> {
        ffi::ocio_config_colorspaces(&self.handle)
    }

    pub fn displays(&self) -> Vec<String> {
        ffi::ocio_config_displays(&self.handle)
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

        let all_names = self.colorspace_names();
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

        let handle = ffi::ocio_create_processor(&self.handle, &resolved_in, &resolved_out)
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
