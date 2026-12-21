#[cxx::bridge(namespace = "mc_native")]
pub mod ffi {
    #[derive(Debug, Clone)]
    pub struct ExrHeaderInfo {
        pub data_x: i32,
        pub data_y: i32,
        pub data_width: i32,
        pub data_height: i32,
        pub full_x: i32,
        pub full_y: i32,
        pub full_width: i32,
        pub full_height: i32,
        pub channels: u32,
        pub bit_depth_hint: u8,
        pub colorspace: String,
        pub compression: String,
        pub has_chromaticities: bool,
        pub chromaticities: [f32; 8],
        pub channel_names: Vec<String>,
    }

    #[derive(Debug, Clone)]
    pub struct ExrReadOutput {
        pub width: u32,
        pub height: u32,
        pub channels: u32,
        pub data_x: i32,
        pub data_y: i32,
        pub data_width: i32,
        pub data_height: i32,
        pub full_x: i32,
        pub full_y: i32,
        pub full_width: i32,
        pub full_height: i32,
        pub bit_depth_hint: u8,
        pub colorspace: String,
        pub compression: String,
        pub has_chromaticities: bool,
        pub chromaticities: [f32; 8],
        pub channel_names: Vec<String>,
        pub pixels: Vec<f32>,
    }

    #[derive(Debug, Clone)]
    pub struct OcioBuiltinConfigInfo {
        pub name: String,
        pub ui_name: String,
        pub is_recommended: bool,
    }

    #[derive(Debug, Clone)]
    pub struct ExrWriteParams {
        pub width: u32,
        pub height: u32,
        pub channels: u32,
        /// 0=DWAA, 1=DWAB, 2=ZIP, 3=PIZ, 4=RLE, 5=None
        pub compression: u8,
        pub half_float: bool,
        pub dwa_level: f32,
        pub tile_size: u32,
        pub generate_mipmaps: bool,
        pub colorspace: String,
    }

    unsafe extern "C++" {
        include!("native_bridge.h");

        type OcioConfigHandle;
        type OcioCpuProcHandle;

        fn ocio_version() -> String;
        fn ocio_builtin_configs() -> Vec<OcioBuiltinConfigInfo>;
        fn ocio_config_from_file(path: &str) -> Result<UniquePtr<OcioConfigHandle>>;
        fn ocio_config_from_builtin(name: &str) -> Result<UniquePtr<OcioConfigHandle>>;
        fn ocio_config_from_env() -> Result<UniquePtr<OcioConfigHandle>>;
        fn ocio_config_name(cfg: &OcioConfigHandle) -> String;
        fn ocio_config_colorspaces(cfg: &OcioConfigHandle) -> Vec<String>;
        fn ocio_config_scene_colorspaces(cfg: &OcioConfigHandle) -> Vec<String>;
        fn ocio_config_all_colorspaces(cfg: &OcioConfigHandle) -> Vec<String>;
        fn ocio_config_displays(cfg: &OcioConfigHandle) -> Vec<String>;
        fn ocio_config_views(cfg: &OcioConfigHandle, display: &str) -> Vec<String>;
        fn ocio_config_default_view(cfg: &OcioConfigHandle, display: &str) -> String;
        fn ocio_config_has_colorspace(cfg: &OcioConfigHandle, name: &str) -> bool;
        fn ocio_config_aliases(cfg: &OcioConfigHandle, name: &str) -> Vec<String>;
        fn ocio_config_is_scene_space(cfg: &OcioConfigHandle, name: &str) -> bool;
        fn ocio_config_is_display_space(cfg: &OcioConfigHandle, name: &str) -> bool;
        #[allow(dead_code)]
        fn ocio_create_processor(
            cfg: &OcioConfigHandle,
            src: &str,
            dst: &str,
        ) -> Result<UniquePtr<OcioCpuProcHandle>>;
        fn ocio_create_processor_with_view(
            cfg: &OcioConfigHandle,
            src: &str,
            dst: &str,
            view: &str,
        ) -> Result<UniquePtr<OcioCpuProcHandle>>;
        fn ocio_create_display_processor(
            cfg: &OcioConfigHandle,
            src: &str,
            display: &str,
            view: &str,
        ) -> Result<UniquePtr<OcioCpuProcHandle>>;
        fn ocio_apply_rgb_f32(proc: &OcioCpuProcHandle, pixels: &mut [f32]) -> Result<()>;
        fn ocio_apply_rgba_f32(proc: &OcioCpuProcHandle, pixels: &mut [f32]) -> Result<()>;
        fn ocio_bake_lut3d(proc: &OcioCpuProcHandle, edge_len: u32) -> Result<Vec<f32>>;

        fn openexr_version() -> String;
        fn exr_read_header_info(path: &str) -> Result<ExrHeaderInfo>;
        fn exr_read_display_window(path: &str) -> Result<ExrReadOutput>;
        fn exr_write(path: &str, params: &ExrWriteParams, pixels: &[f32]) -> Result<()>;
        fn exr_write_with_windows(
            path: &str,
            params: &ExrWriteParams,
            data_x: i32,
            data_y: i32,
            full_x: i32,
            full_y: i32,
            full_width: i32,
            full_height: i32,
            pixels: &[f32],
        ) -> Result<()>;
    }
}

// OpenColorIO ConstConfigRcPtr and ConstCPUProcessorRcPtr are immutable and thread-safe.
unsafe impl Send for ffi::OcioConfigHandle {}
unsafe impl Sync for ffi::OcioConfigHandle {}
unsafe impl Send for ffi::OcioCpuProcHandle {}
unsafe impl Sync for ffi::OcioCpuProcHandle {}
