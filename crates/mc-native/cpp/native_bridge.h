#pragma once

#include <cstdint>
#include <memory>
#include <string>

#include "rust/cxx.h"

namespace mc_native {

struct ExrReadOutput;
struct ExrHeaderInfo;
struct ExrWriteParams;
struct OcioBuiltinConfigInfo;

class OcioConfigHandle {
public:
    struct Impl;
    explicit OcioConfigHandle(std::unique_ptr<Impl> impl);
    ~OcioConfigHandle();
    const Impl& impl() const { return *impl_; }

private:
    std::unique_ptr<Impl> impl_;
};

class OcioCpuProcHandle {
public:
    struct Impl;
    explicit OcioCpuProcHandle(std::unique_ptr<Impl> impl);
    ~OcioCpuProcHandle();
    const Impl& impl() const { return *impl_; }

private:
    std::unique_ptr<Impl> impl_;
};

// OpenColorIO
rust::String ocio_version();
rust::Vec<OcioBuiltinConfigInfo> ocio_builtin_configs();
std::unique_ptr<OcioConfigHandle> ocio_config_from_file(rust::Str path);
std::unique_ptr<OcioConfigHandle> ocio_config_from_builtin(rust::Str name);
std::unique_ptr<OcioConfigHandle> ocio_config_from_env();
rust::String ocio_config_name(const OcioConfigHandle& cfg);
rust::Vec<rust::String> ocio_config_colorspaces(const OcioConfigHandle& cfg);
rust::Vec<rust::String> ocio_config_scene_colorspaces(const OcioConfigHandle& cfg);
rust::Vec<rust::String> ocio_config_all_colorspaces(const OcioConfigHandle& cfg);
rust::Vec<rust::String> ocio_config_displays(const OcioConfigHandle& cfg);
rust::Vec<rust::String> ocio_config_views(const OcioConfigHandle& cfg, rust::Str display);
rust::String ocio_config_default_view(const OcioConfigHandle& cfg, rust::Str display);
bool ocio_config_has_colorspace(const OcioConfigHandle& cfg, rust::Str name);
rust::Vec<rust::String> ocio_config_aliases(const OcioConfigHandle& cfg, rust::Str name);
bool ocio_config_is_scene_space(const OcioConfigHandle& cfg, rust::Str name);
bool ocio_config_is_display_space(const OcioConfigHandle& cfg, rust::Str name);
std::unique_ptr<OcioCpuProcHandle> ocio_create_processor(
    const OcioConfigHandle& cfg,
    rust::Str src,
    rust::Str dst
);
std::unique_ptr<OcioCpuProcHandle> ocio_create_processor_with_view(
    const OcioConfigHandle& cfg,
    rust::Str src,
    rust::Str dst,
    rust::Str view
);
std::unique_ptr<OcioCpuProcHandle> ocio_create_display_processor(
    const OcioConfigHandle& cfg,
    rust::Str src,
    rust::Str display,
    rust::Str view
);
void ocio_apply_rgb_f32(const OcioCpuProcHandle& proc, rust::Slice<float> pixels);
void ocio_apply_rgba_f32(const OcioCpuProcHandle& proc, rust::Slice<float> pixels);
rust::Vec<float> ocio_bake_lut3d(const OcioCpuProcHandle& proc, std::uint32_t edge_len);

// OpenEXR
rust::String openexr_version();
ExrHeaderInfo exr_read_header_info(rust::Str path);
ExrReadOutput exr_read_display_window(rust::Str path);
void exr_write(rust::Str path, const ExrWriteParams& params, rust::Slice<const float> pixels);
void exr_write_with_windows(
    rust::Str path,
    const ExrWriteParams& params,
    std::int32_t data_x,
    std::int32_t data_y,
    std::int32_t full_x,
    std::int32_t full_y,
    std::int32_t full_width,
    std::int32_t full_height,
    rust::Slice<const float> pixels
);

} // namespace mc_native
