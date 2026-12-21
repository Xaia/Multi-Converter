pub mod exr;
mod ffi;
pub mod ocio;

pub use exr::{
    openexr_version, read_exr_display_window, read_exr_header, write_exr, write_exr_with_windows,
    ExrCompression, ExrError, ExrHeader, ExrImage, ExrWriteOptions,
};
pub use ocio::{
    find_bundled_ocio_config, ocio_version, BakedLut3D, CpuProcessor, OcioConfig, OcioError,
    UI_COLORSPACES,
};

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::TempDir;

    #[test]
    fn native_versions_are_reported() {
        assert!(!ocio_version().is_empty());
        assert!(!openexr_version().is_empty());
    }

    #[test]
    fn exr_roundtrip_all_compressions_including_dwaa_default() {
        let dir = TempDir::new().unwrap();
        let w = 64u32;
        let h = 48u32;
        let mut pixels = vec![0.0f32; (w * h * 3) as usize];
        for y in 0..h {
            for x in 0..w {
                let idx = ((y * w + x) * 3) as usize;
                pixels[idx] = 0.2 + (x as f32 / w as f32) * 1.5; // HDR > 1.0
                pixels[idx + 1] = 0.1 + (y as f32 / h as f32) * 0.6;
                pixels[idx + 2] = 0.18;
            }
        }

        assert_eq!(ExrCompression::default(), ExrCompression::Dwaa);

        for &comp in ExrCompression::ALL {
            let path = dir.path().join(format!("test_{}.exr", comp.label()));
            let opts = ExrWriteOptions {
                compression: comp,
                half_float: true,
                dwa_level: 45.0,
                tile_size: 0,
                generate_mipmaps: false,
                colorspace: Some("ACEScg".to_string()),
            };
            write_exr(&path, w, h, 3, &pixels, &opts).unwrap();
            let read = read_exr_display_window(&path).unwrap();
            assert_eq!((read.width, read.height, read.channels), (w, h, 3));
            assert_eq!(read.header.colorspace.as_deref(), Some("ACEScg"));
            assert_eq!(read.header.compression, comp.label().to_ascii_lowercase());
            // DWAA/DWAB are lossy DCT; lossless codecs match half precision closely.
            let tol = if matches!(comp, ExrCompression::Dwaa | ExrCompression::Dwab) {
                0.03
            } else {
                0.002
            };
            let mid = ((h / 2 * w + w / 2) * 3) as usize;
            assert!((read.pixels[mid] - pixels[mid]).abs() < tol, "comp={comp:?}");
            assert!((read.pixels[mid + 2] - 0.18).abs() < tol, "comp={comp:?}");
        }
    }

    #[test]
    fn ocio_bundled_config_bakes_display_view_and_lut3d() {
        let cfg = OcioConfig::bundled_default().expect("bundled ACES 1.3 config should load");
        let proc = cfg.processor("ACEScg", "sRGB - Display").unwrap();
        let mut mid_grey = [0.18f32, 0.18, 0.18];
        proc.apply_rgb_f32(&mut mid_grey).unwrap();
        // ACES 1.0 SDR Video tone-mapped mid-grey lands around ~0.35-0.45 in sRGB display
        assert!(mid_grey[0] > 0.25 && mid_grey[0] < 0.60, "mid_grey={mid_grey:?}");
        assert!((mid_grey[0] - mid_grey[1]).abs() < 1e-4);

        let lut = cfg.bake_viewport_lut3d("ACEScg", "sRGB - Display", 17).unwrap();
        assert_eq!(lut.rgba_data.len(), 17 * 17 * 17 * 4);
    }

    #[test]
    fn exr_mipmap_tiled_roundtrip() {
        let dir = TempDir::new().unwrap();
        let w = 64u32;
        let h = 64u32;
        let pixels = vec![0.42f32; (w * h * 3) as usize];
        let path = dir.path().join("mipmapped.exr");
        let opts = ExrWriteOptions {
            compression: ExrCompression::Dwaa,
            half_float: true,
            dwa_level: 45.0,
            tile_size: 32,
            generate_mipmaps: true,
            colorspace: Some("ACEScg".into()),
        };
        write_exr(&path, w, h, 3, &pixels, &opts).unwrap();
        let read = read_exr_display_window(&path).unwrap();
        assert_eq!((read.width, read.height, read.channels), (w, h, 3));
        assert!((read.pixels[0] - 0.42).abs() < 0.02);
    }
}
