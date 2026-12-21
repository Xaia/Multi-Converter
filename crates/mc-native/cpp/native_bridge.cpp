#include "native_bridge.h"
#include "mc-native/src/ffi.rs.h"

#include <algorithm>
#include <cmath>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <mutex>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#endif

#include <OpenColorIO/OpenColorIO.h>

#include <Imath/ImathBox.h>
#include <Imath/half.h>
#include <OpenEXR/ImfChannelList.h>
#include <OpenEXR/ImfChromaticitiesAttribute.h>
#include <OpenEXR/ImfCompression.h>
#include <OpenEXR/ImfFloatAttribute.h>
#include <OpenEXR/ImfFrameBuffer.h>
#include <OpenEXR/ImfHeader.h>
#include <OpenEXR/ImfInputFile.h>
#include <OpenEXR/ImfOutputFile.h>
#include <OpenEXR/ImfStandardAttributes.h>
#include <OpenEXR/ImfStdIO.h>
#include <OpenEXR/ImfStringAttribute.h>
#include <OpenEXR/ImfThreading.h>
#include <OpenEXR/ImfTiledOutputFile.h>
#include <OpenEXR/OpenEXRConfig.h>

namespace OCIO = OCIO_NAMESPACE;

namespace mc_native {

namespace {

void ensure_exr_threads_initialized() {
    static std::once_flag once;
    std::call_once(once, []() {
        unsigned int hw = std::thread::hardware_concurrency();
        if (hw > 0) {
            Imf::setGlobalThreadCount(static_cast<int>(hw));
        }
    });
}

std::filesystem::path utf8_to_fs_path(const std::string& utf8) {
#ifdef _WIN32
    if (utf8.empty()) {
        return {};
    }
    int wlen = MultiByteToWideChar(CP_UTF8, 0, utf8.data(), static_cast<int>(utf8.size()), nullptr, 0);
    if (wlen > 0) {
        std::wstring wide(static_cast<std::size_t>(wlen), L'\0');
        MultiByteToWideChar(CP_UTF8, 0, utf8.data(), static_cast<int>(utf8.size()), wide.data(), wlen);
        return std::filesystem::path(std::move(wide));
    }
#endif
    return std::filesystem::path(utf8);
}

std::string compression_to_string(Imf::Compression c) {
    switch (c) {
        case Imf::NO_COMPRESSION: return "none";
        case Imf::RLE_COMPRESSION: return "rle";
        case Imf::ZIPS_COMPRESSION: return "zips";
        case Imf::ZIP_COMPRESSION: return "zip";
        case Imf::PIZ_COMPRESSION: return "piz";
        case Imf::PXR24_COMPRESSION: return "pxr24";
        case Imf::B44_COMPRESSION: return "b44";
        case Imf::B44A_COMPRESSION: return "b44a";
        case Imf::DWAA_COMPRESSION: return "dwaa";
        case Imf::DWAB_COMPRESSION: return "dwab";
        default: return "unknown";
    }
}

Imf::Compression u8_to_compression(std::uint8_t code) {
    switch (code) {
        case 0: return Imf::DWAA_COMPRESSION;
        case 1: return Imf::DWAB_COMPRESSION;
        case 2: return Imf::ZIP_COMPRESSION;
        case 3: return Imf::PIZ_COMPRESSION;
        case 4: return Imf::RLE_COMPRESSION;
        case 5: return Imf::NO_COMPRESSION;
        default: return Imf::DWAA_COMPRESSION;
    }
}

struct SelectedChannels {
    std::vector<std::string> names;
    bool is_mono = false;
};

SelectedChannels pick_rgb_channels(const Imf::ChannelList& cl) {
    SelectedChannels sel;
    auto has = [&](const char* n) { return cl.findChannel(n) != nullptr; };

    if (has("R") && has("G") && has("B")) {
        sel.names = {"R", "G", "B"};
        if (has("A")) sel.names.push_back("A");
        return sel;
    }
    if (has("r") && has("g") && has("b")) {
        sel.names = {"r", "g", "b"};
        if (has("a")) sel.names.push_back("a");
        return sel;
    }
    if (has("Y")) {
        sel.names = {"Y"};
        sel.is_mono = true;
        return sel;
    }

    // Fallback: take up to 4 channels in order
    for (auto it = cl.begin(); it != cl.end() && sel.names.size() < 4; ++it) {
        sel.names.emplace_back(it.name());
    }
    if (sel.names.size() == 1) {
        sel.is_mono = true;
    }
    return sel;
}

ExrHeaderInfo extract_header_info(const Imf::Header& header) {
    ExrHeaderInfo info{};
    const Imath::Box2i dw = header.dataWindow();
    const Imath::Box2i disp = header.displayWindow();

    info.data_x = dw.min.x;
    info.data_y = dw.min.y;
    info.data_width = dw.max.x - dw.min.x + 1;
    info.data_height = dw.max.y - dw.min.y + 1;

    info.full_x = disp.min.x;
    info.full_y = disp.min.y;
    info.full_width = disp.max.x - disp.min.x + 1;
    info.full_height = disp.max.y - disp.min.y + 1;

    info.compression = rust::String(compression_to_string(header.compression()));

    if (const auto* cs_attr = header.findTypedAttribute<Imf::StringAttribute>("oiio:ColorSpace")) {
        info.colorspace = rust::String(cs_attr->value());
    }

    if (Imf::hasChromaticities(header)) {
        const Imf::Chromaticities& ch = Imf::chromaticities(header);
        info.has_chromaticities = true;
        info.chromaticities = {
            ch.red.x, ch.red.y,
            ch.green.x, ch.green.y,
            ch.blue.x, ch.blue.y,
            ch.white.x, ch.white.y
        };
    } else {
        info.has_chromaticities = false;
        info.chromaticities = {0, 0, 0, 0, 0, 0, 0, 0};
    }

    std::uint8_t max_bits = 16;
    const Imf::ChannelList& cl = header.channels();
    std::uint32_t ch_count = 0;
    for (auto it = cl.begin(); it != cl.end(); ++it) {
        info.channel_names.push_back(rust::String(it.name()));
        if (it.channel().type == Imf::FLOAT || it.channel().type == Imf::UINT) {
            max_bits = 32;
        }
        ++ch_count;
    }
    info.channels = ch_count;
    info.bit_depth_hint = max_bits;
    return info;
}

} // namespace

struct OcioConfigHandle::Impl {
    OCIO::ConstConfigRcPtr config;
};

OcioConfigHandle::OcioConfigHandle(std::unique_ptr<Impl> impl) : impl_(std::move(impl)) {}
OcioConfigHandle::~OcioConfigHandle() = default;

struct OcioCpuProcHandle::Impl {
    OCIO::ConstCPUProcessorRcPtr proc;
};

OcioCpuProcHandle::OcioCpuProcHandle(std::unique_ptr<Impl> impl) : impl_(std::move(impl)) {}
OcioCpuProcHandle::~OcioCpuProcHandle() = default;

rust::String ocio_version() {
    return rust::String(OCIO::GetVersion());
}

rust::Vec<OcioBuiltinConfigInfo> ocio_builtin_configs() {
    rust::Vec<OcioBuiltinConfigInfo> out;
    const auto& reg = OCIO::BuiltinConfigRegistry::Get();
    const std::size_t n = reg.getNumBuiltinConfigs();
    for (std::size_t i = 0; i < n; ++i) {
        OcioBuiltinConfigInfo info{};
        const char* name = reg.getBuiltinConfigName(i);
        const char* ui_name = reg.getBuiltinConfigUIName(i);
        info.name = rust::String(name ? name : "");
        info.ui_name = rust::String(ui_name ? ui_name : "");
        info.is_recommended = reg.isBuiltinConfigRecommended(i);
        out.push_back(std::move(info));
    }
    return out;
}

std::unique_ptr<OcioConfigHandle> ocio_config_from_file(rust::Str path) {
    std::string p(path.data(), path.size());
    OCIO::ConstConfigRcPtr cfg = OCIO::Config::CreateFromFile(p.c_str());
    if (!cfg) {
        throw std::runtime_error("OpenColorIO failed to load config: " + p);
    }
    auto impl = std::make_unique<OcioConfigHandle::Impl>();
    impl->config = std::move(cfg);
    return std::make_unique<OcioConfigHandle>(std::move(impl));
}

std::unique_ptr<OcioConfigHandle> ocio_config_from_builtin(rust::Str name) {
    std::string n(name.data(), name.size());
    OCIO::ConstConfigRcPtr cfg = OCIO::Config::CreateFromBuiltinConfig(n.c_str());
    if (!cfg) {
        throw std::runtime_error("OpenColorIO failed to load built-in config: " + n);
    }
    auto impl = std::make_unique<OcioConfigHandle::Impl>();
    impl->config = std::move(cfg);
    return std::make_unique<OcioConfigHandle>(std::move(impl));
}

std::unique_ptr<OcioConfigHandle> ocio_config_from_env() {
    OCIO::ConstConfigRcPtr cfg = OCIO::Config::CreateFromEnv();
    if (!cfg) {
        throw std::runtime_error("OpenColorIO failed to load config from environment");
    }
    auto impl = std::make_unique<OcioConfigHandle::Impl>();
    impl->config = std::move(cfg);
    return std::make_unique<OcioConfigHandle>(std::move(impl));
}

rust::String ocio_config_name(const OcioConfigHandle& cfg) {
    const char* name = cfg.impl().config->getName();
    return rust::String(name ? name : "");
}

rust::Vec<rust::String> ocio_config_colorspaces(const OcioConfigHandle& cfg) {
    rust::Vec<rust::String> out;
    const auto& c = cfg.impl().config;
    int n = c->getNumColorSpaces();
    for (int i = 0; i < n; ++i) {
        const char* name = c->getColorSpaceNameByIndex(i);
        if (name) out.push_back(rust::String(name));
    }
    return out;
}

rust::Vec<rust::String> ocio_config_scene_colorspaces(const OcioConfigHandle& cfg) {
    rust::Vec<rust::String> out;
    const auto& c = cfg.impl().config;
    int n = c->getNumColorSpaces(OCIO::SEARCH_REFERENCE_SPACE_SCENE, OCIO::COLORSPACE_ACTIVE);
    for (int i = 0; i < n; ++i) {
        const char* name = c->getColorSpaceNameByIndex(
            OCIO::SEARCH_REFERENCE_SPACE_SCENE,
            OCIO::COLORSPACE_ACTIVE,
            i
        );
        if (name) out.push_back(rust::String(name));
    }
    return out;
}

rust::Vec<rust::String> ocio_config_all_colorspaces(const OcioConfigHandle& cfg) {
    rust::Vec<rust::String> out;
    const auto& c = cfg.impl().config;
    int n = c->getNumColorSpaces(OCIO::SEARCH_REFERENCE_SPACE_ALL, OCIO::COLORSPACE_ALL);
    for (int i = 0; i < n; ++i) {
        const char* name = c->getColorSpaceNameByIndex(
            OCIO::SEARCH_REFERENCE_SPACE_ALL,
            OCIO::COLORSPACE_ALL,
            i
        );
        if (name) out.push_back(rust::String(name));
    }
    return out;
}

rust::Vec<rust::String> ocio_config_displays(const OcioConfigHandle& cfg) {
    rust::Vec<rust::String> out;
    const auto& c = cfg.impl().config;
    int n = c->getNumDisplays();
    for (int i = 0; i < n; ++i) {
        const char* name = c->getDisplay(i);
        if (name) out.push_back(rust::String(name));
    }
    return out;
}

rust::Vec<rust::String> ocio_config_views(const OcioConfigHandle& cfg, rust::Str display) {
    rust::Vec<rust::String> out;
    std::string d(display.data(), display.size());
    const auto& c = cfg.impl().config;
    int n = c->getNumViews(d.c_str());
    for (int i = 0; i < n; ++i) {
        const char* name = c->getView(d.c_str(), i);
        if (name) out.push_back(rust::String(name));
    }
    return out;
}

rust::String ocio_config_default_view(const OcioConfigHandle& cfg, rust::Str display) {
    std::string d(display.data(), display.size());
    const char* v = cfg.impl().config->getDefaultView(d.c_str());
    return rust::String(v ? v : "");
}

bool ocio_config_has_colorspace(const OcioConfigHandle& cfg, rust::Str name) {
    std::string n(name.data(), name.size());
    return cfg.impl().config->getColorSpace(n.c_str()) != nullptr;
}

rust::Vec<rust::String> ocio_config_aliases(const OcioConfigHandle& cfg, rust::Str name) {
    rust::Vec<rust::String> out;
    std::string n(name.data(), name.size());
    auto cs = cfg.impl().config->getColorSpace(n.c_str());
    if (!cs) return out;
    std::size_t count = cs->getNumAliases();
    for (std::size_t i = 0; i < count; ++i) {
        const char* a = cs->getAlias(i);
        if (a) out.push_back(rust::String(a));
    }
    return out;
}

bool ocio_config_is_scene_space(const OcioConfigHandle& cfg, rust::Str name) {
    std::string n(name.data(), name.size());
    auto cs = cfg.impl().config->getColorSpace(n.c_str());
    return cs && cs->getReferenceSpaceType() == OCIO::REFERENCE_SPACE_SCENE;
}

bool ocio_config_is_display_space(const OcioConfigHandle& cfg, rust::Str name) {
    std::string n(name.data(), name.size());
    auto cs = cfg.impl().config->getColorSpace(n.c_str());
    return cs && cs->getReferenceSpaceType() == OCIO::REFERENCE_SPACE_DISPLAY;
}

std::unique_ptr<OcioCpuProcHandle> ocio_create_processor_with_view(
    const OcioConfigHandle& cfg,
    rust::Str src,
    rust::Str dst,
    rust::Str view
) {
    std::string s(src.data(), src.size());
    std::string d(dst.data(), dst.size());
    std::string v(view.data(), view.size());
    const auto& c = cfg.impl().config;

    auto src_space = c->getColorSpace(s.c_str());
    auto dst_space = c->getColorSpace(d.c_str());
    if (!src_space || !dst_space) {
        throw std::runtime_error("OCIO colorspace not found: src='" + s + "', dst='" + d + "'");
    }

    auto is_display_device = [&](const std::string& name) -> bool {
        for (int i = 0; i < c->getNumDisplays(); ++i) {
            const char* disp = c->getDisplay(i);
            if (disp && name == disp) {
                return true;
            }
        }
        return false;
    };

    const std::string src_name = src_space->getName();
    const std::string dst_name = dst_space->getName();
    const bool src_is_scene = src_space->getReferenceSpaceType() == OCIO::REFERENCE_SPACE_SCENE;
    const bool dst_is_scene = dst_space->getReferenceSpaceType() == OCIO::REFERENCE_SPACE_SCENE;
    const bool src_is_display = src_space->getReferenceSpaceType() == OCIO::REFERENCE_SPACE_DISPLAY;
    const bool dst_is_display = dst_space->getReferenceSpaceType() == OCIO::REFERENCE_SPACE_DISPLAY;

    OCIO::ConstProcessorRcPtr proc;
    if (src_is_scene && dst_is_display && is_display_device(dst_name)) {
        const char* chosen_view = !v.empty() ? v.c_str() : c->getDefaultView(dst_name.c_str());
        proc = c->getProcessor(
            src_name.c_str(),
            dst_name.c_str(),
            chosen_view ? chosen_view : "",
            OCIO::TRANSFORM_DIR_FORWARD
        );
    } else if (src_is_display && dst_is_scene && is_display_device(src_name) && !v.empty()) {
        proc = c->getProcessor(
            dst_name.c_str(),
            src_name.c_str(),
            v.c_str(),
            OCIO::TRANSFORM_DIR_INVERSE
        );
    } else {
        proc = c->getProcessor(src_name.c_str(), dst_name.c_str());
    }

    auto impl = std::make_unique<OcioCpuProcHandle::Impl>();
    impl->proc = proc->getDefaultCPUProcessor();
    return std::make_unique<OcioCpuProcHandle>(std::move(impl));
}

std::unique_ptr<OcioCpuProcHandle> ocio_create_processor(
    const OcioConfigHandle& cfg,
    rust::Str src,
    rust::Str dst
) {
    return ocio_create_processor_with_view(cfg, src, dst, rust::Str(""));
}

std::unique_ptr<OcioCpuProcHandle> ocio_create_display_processor(
    const OcioConfigHandle& cfg,
    rust::Str src,
    rust::Str display,
    rust::Str view
) {
    std::string s(src.data(), src.size());
    std::string d(display.data(), display.size());
    std::string v(view.data(), view.size());
    const auto& c = cfg.impl().config;
    if (v.empty()) {
        const char* dv = c->getDefaultView(d.c_str());
        if (dv) v = dv;
    }
    auto proc = c->getProcessor(s.c_str(), d.c_str(), v.c_str(), OCIO::TRANSFORM_DIR_FORWARD);
    auto impl = std::make_unique<OcioCpuProcHandle::Impl>();
    impl->proc = proc->getDefaultCPUProcessor();
    return std::make_unique<OcioCpuProcHandle>(std::move(impl));
}

void ocio_apply_rgb_f32(const OcioCpuProcHandle& proc, rust::Slice<float> pixels) {
    if (pixels.empty()) return;
    if (pixels.size() % 3 != 0) {
        throw std::runtime_error("RGB float slice length must be a multiple of 3");
    }
    const std::size_t total_px = pixels.size() / 3;
    constexpr std::size_t chunk_px = 1 << 20; // 1M pixels per chunk keeps long width safe
    const auto& cpu = proc.impl().proc;
    for (std::size_t offset = 0; offset < total_px; offset += chunk_px) {
        long count = static_cast<long>(std::min(chunk_px, total_px - offset));
        OCIO::PackedImageDesc desc(pixels.data() + offset * 3, count, 1, 3);
        cpu->apply(desc);
    }
}

void ocio_apply_rgba_f32(const OcioCpuProcHandle& proc, rust::Slice<float> pixels) {
    if (pixels.empty()) return;
    if (pixels.size() % 4 != 0) {
        throw std::runtime_error("RGBA float slice length must be a multiple of 4");
    }
    const std::size_t total_px = pixels.size() / 4;
    constexpr std::size_t chunk_px = 1 << 20;
    const auto& cpu = proc.impl().proc;
    for (std::size_t offset = 0; offset < total_px; offset += chunk_px) {
        long count = static_cast<long>(std::min(chunk_px, total_px - offset));
        OCIO::PackedImageDesc desc(pixels.data() + offset * 4, count, 1, 4);
        cpu->apply(desc);
    }
}

rust::Vec<float> ocio_bake_lut3d(const OcioCpuProcHandle& proc, std::uint32_t edge_len) {
    if (edge_len < 2 || edge_len > 129) {
        throw std::runtime_error("3D LUT edge length must be between 2 and 129");
    }
    const std::size_t n = static_cast<std::size_t>(edge_len);
    const std::size_t total = n * n * n;
    rust::Vec<float> rgba;
    rgba.reserve(total * 4);
    const float inv = 1.0f / static_cast<float>(edge_len - 1);
    // Standard 3D texture memory layout: x=R (fastest), y=G, z=B (slowest)
    for (std::size_t b = 0; b < n; ++b) {
        const float bf = static_cast<float>(b) * inv;
        for (std::size_t g = 0; g < n; ++g) {
            const float gf = static_cast<float>(g) * inv;
            for (std::size_t r = 0; r < n; ++r) {
                rgba.push_back(static_cast<float>(r) * inv);
                rgba.push_back(gf);
                rgba.push_back(bf);
                rgba.push_back(1.0f);
            }
        }
    }
    OCIO::PackedImageDesc desc(rgba.data(), static_cast<long>(total), 1, 4);
    proc.impl().proc->apply(desc);
    return rgba;
}

// ---------------- OpenEXR ----------------

rust::String openexr_version() {
    return rust::String(OPENEXR_VERSION_STRING);
}

ExrHeaderInfo exr_read_header_info(rust::Str path) {
    ensure_exr_threads_initialized();
    std::string p(path.data(), path.size());
    std::ifstream ifs(utf8_to_fs_path(p), std::ios::binary);
    if (!ifs.is_open()) {
        throw std::runtime_error("Unable to open EXR for read: " + p);
    }
    Imf::StdIFStream istream(ifs, p.c_str());
    Imf::InputFile file(istream);
    return extract_header_info(file.header());
}

ExrReadOutput exr_read_display_window(rust::Str path) {
    ensure_exr_threads_initialized();
    std::string p(path.data(), path.size());
    std::ifstream ifs(utf8_to_fs_path(p), std::ios::binary);
    if (!ifs.is_open()) {
        throw std::runtime_error("Unable to open EXR for read: " + p);
    }
    Imf::StdIFStream istream(ifs, p.c_str());
    Imf::InputFile file(istream);
    const Imf::Header& header = file.header();

    const ExrHeaderInfo hinfo = extract_header_info(header);
    const Imath::Box2i dw = header.dataWindow();
    const Imath::Box2i disp = header.displayWindow();

    const int full_w = disp.max.x - disp.min.x + 1;
    const int full_h = disp.max.y - disp.min.y + 1;
    if (full_w <= 0 || full_h <= 0) {
        throw std::runtime_error("Invalid EXR displayWindow dimensions");
    }

    const SelectedChannels sel = pick_rgb_channels(header.channels());
    if (sel.names.empty()) {
        throw std::runtime_error("EXR file contains no readable channels");
    }
    const std::uint32_t out_ch = static_cast<std::uint32_t>(sel.names.size());

    ExrReadOutput out{};
    out.width = static_cast<std::uint32_t>(full_w);
    out.height = static_cast<std::uint32_t>(full_h);
    out.channels = out_ch;
    out.data_x = hinfo.data_x;
    out.data_y = hinfo.data_y;
    out.data_width = hinfo.data_width;
    out.data_height = hinfo.data_height;
    out.full_x = hinfo.full_x;
    out.full_y = hinfo.full_y;
    out.full_width = hinfo.full_width;
    out.full_height = hinfo.full_height;
    out.bit_depth_hint = hinfo.bit_depth_hint;
    out.colorspace = hinfo.colorspace;
    out.compression = hinfo.compression;
    out.has_chromaticities = hinfo.has_chromaticities;
    out.chromaticities = hinfo.chromaticities;
    out.channel_names = hinfo.channel_names;

    // Zero-initialized output buffer matching displayWindow (uncovered regions stay black 0.0).
    const std::size_t out_len = static_cast<std::size_t>(full_w) * static_cast<std::size_t>(full_h) * out_ch;
    out.pixels.reserve(out_len);
    for (std::size_t i = 0; i < out_len; ++i) {
        out.pixels.push_back(0.0f);
    }

    // Compute intersection of dataWindow and displayWindow.
    const int ov_x0 = std::max(dw.min.x, disp.min.x);
    const int ov_y0 = std::max(dw.min.y, disp.min.y);
    const int ov_x1 = std::min(dw.max.x, disp.max.x);
    const int ov_y1 = std::min(dw.max.y, disp.max.y);

    if (ov_x0 > ov_x1 || ov_y0 > ov_y1) {
        // Non-overlapping windows: return clean black displayWindow.
        return out;
    }

    const int dw_w = dw.max.x - dw.min.x + 1;
    const int ov_h = ov_y1 - ov_y0 + 1;
    const int ov_w = ov_x1 - ov_x0 + 1;

    // Read only the scanlines intersecting displayWindow (never copies overscan top/bottom).
    std::vector<float> tmp(static_cast<std::size_t>(dw_w) * static_cast<std::size_t>(ov_h) * out_ch, 0.0f);
    const std::size_t x_stride = sizeof(float) * out_ch;
    const std::size_t y_stride = x_stride * static_cast<std::size_t>(dw_w);

    Imf::FrameBuffer fb;
    for (std::uint32_t c = 0; c < out_ch; ++c) {
        // Pointer offset so that (dw.min.x, ov_y0) lands at tmp[0].
        char* base = reinterpret_cast<char*>(tmp.data() + c)
            - static_cast<std::ptrdiff_t>(dw.min.x) * static_cast<std::ptrdiff_t>(x_stride)
            - static_cast<std::ptrdiff_t>(ov_y0) * static_cast<std::ptrdiff_t>(y_stride);
        fb.insert(
            sel.names[c],
            Imf::Slice(Imf::FLOAT, base, x_stride, y_stride, 1, 1, 0.0)
        );
    }

    file.setFrameBuffer(fb);
    file.readPixels(ov_y0, ov_y1);

    // Copy the exact intersection rectangle into the displayWindow output buffer.
    const std::size_t copy_floats = static_cast<std::size_t>(ov_w) * out_ch;
    const std::size_t src_x_off = static_cast<std::size_t>(ov_x0 - dw.min.x) * out_ch;
    const std::size_t dst_x_off = static_cast<std::size_t>(ov_x0 - disp.min.x) * out_ch;
    const std::size_t src_row_floats = static_cast<std::size_t>(dw_w) * out_ch;
    const std::size_t dst_row_floats = static_cast<std::size_t>(full_w) * out_ch;

    for (int y = ov_y0; y <= ov_y1; ++y) {
        const std::size_t sy = static_cast<std::size_t>(y - ov_y0);
        const std::size_t dy = static_cast<std::size_t>(y - disp.min.y);
        const float* src_ptr = tmp.data() + sy * src_row_floats + src_x_off;
        float* dst_ptr = out.pixels.data() + dy * dst_row_floats + dst_x_off;
        std::memcpy(dst_ptr, src_ptr, copy_floats * sizeof(float));
    }

    return out;
}

void exr_write(rust::Str path, const ExrWriteParams& params, rust::Slice<const float> pixels) {
    exr_write_with_windows(
        path,
        params,
        0,
        0,
        0,
        0,
        static_cast<std::int32_t>(params.width),
        static_cast<std::int32_t>(params.height),
        pixels
    );
}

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
) {
    ensure_exr_threads_initialized();
    if (params.width == 0 || params.height == 0 || params.channels == 0 || params.channels > 4) {
        throw std::runtime_error("Invalid EXR write dimensions or channel count");
    }
    const std::size_t expected =
        static_cast<std::size_t>(params.width)
        * static_cast<std::size_t>(params.height)
        * static_cast<std::size_t>(params.channels);
    if (pixels.size() != expected) {
        throw std::runtime_error("EXR pixel buffer size does not match width * height * channels");
    }

    const int w = static_cast<int>(params.width);
    const int h = static_cast<int>(params.height);
    const Imf::Compression comp = u8_to_compression(params.compression);

    Imath::Box2i display_win(
        Imath::V2i(full_x, full_y),
        Imath::V2i(full_x + full_width - 1, full_y + full_height - 1)
    );
    Imath::Box2i data_win(
        Imath::V2i(data_x, data_y),
        Imath::V2i(data_x + w - 1, data_y + h - 1)
    );
    Imf::Header header(display_win, data_win);
    header.compression() = comp;

    if (comp == Imf::DWAA_COMPRESSION || comp == Imf::DWAB_COMPRESSION) {
        float level = params.dwa_level > 0.0f ? params.dwa_level : 45.0f;
        header.insert("dwaCompressionLevel", Imf::FloatAttribute(level));
    }

    if (!params.colorspace.empty()) {
        std::string cs(params.colorspace.data(), params.colorspace.size());
        if (cs.rfind("Raw", 0) != 0) {
            header.insert("oiio:ColorSpace", Imf::StringAttribute(cs));
        }
    }

    std::vector<const char*> ch_names;
    if (params.channels == 1) {
        ch_names = {"Y"};
    } else if (params.channels == 3) {
        ch_names = {"R", "G", "B"};
    } else if (params.channels == 4) {
        ch_names = {"R", "G", "B", "A"};
    } else {
        ch_names = {"R", "G"};
    }

    const Imf::PixelType ptype = params.half_float ? Imf::HALF : Imf::FLOAT;
    for (const char* name : ch_names) {
        header.channels().insert(name, Imf::Channel(ptype));
    }

    std::vector<Imath::half> half_buf;
    Imf::FrameBuffer fb;

    if (params.half_float) {
        half_buf.resize(expected);
        for (std::size_t i = 0; i < expected; ++i) {
            half_buf[i] = Imath::half(pixels[i]);
        }
        const std::size_t x_stride = sizeof(Imath::half) * params.channels;
        const std::size_t y_stride = x_stride * params.width;
        for (std::uint32_t c = 0; c < params.channels; ++c) {
            char* base = reinterpret_cast<char*>(half_buf.data() + c)
                - static_cast<std::ptrdiff_t>(data_x) * static_cast<std::ptrdiff_t>(x_stride)
                - static_cast<std::ptrdiff_t>(data_y) * static_cast<std::ptrdiff_t>(y_stride);
            fb.insert(ch_names[c], Imf::Slice(Imf::HALF, base, x_stride, y_stride));
        }
    } else {
        const std::size_t x_stride = sizeof(float) * params.channels;
        const std::size_t y_stride = x_stride * params.width;
        for (std::uint32_t c = 0; c < params.channels; ++c) {
            char* base = reinterpret_cast<char*>(const_cast<float*>(pixels.data() + c))
                - static_cast<std::ptrdiff_t>(data_x) * static_cast<std::ptrdiff_t>(x_stride)
                - static_cast<std::ptrdiff_t>(data_y) * static_cast<std::ptrdiff_t>(y_stride);
            fb.insert(ch_names[c], Imf::Slice(Imf::FLOAT, base, x_stride, y_stride));
        }
    }

    std::string out_path(path.data(), path.size());
    std::ofstream ofs(utf8_to_fs_path(out_path), std::ios::binary | std::ios::trunc);
    if (!ofs.is_open()) {
        throw std::runtime_error("Unable to open EXR for write: " + out_path);
    }
    Imf::StdOFStream ostream(ofs, out_path.c_str());

    if (params.generate_mipmaps) {
        const unsigned int tile_sz = params.tile_size > 0 ? params.tile_size : 64;
        header.setTileDescription(Imf::TileDescription(tile_sz, tile_sz, Imf::MIPMAP_LEVELS, Imf::ROUND_DOWN));
        Imf::TiledOutputFile out(ostream, header);

        std::vector<float> cur_f32(pixels.begin(), pixels.end());
        int cur_w = w;
        int cur_h = h;
        const int num_levels = out.numLevels();
        for (int level = 0; level < num_levels; ++level) {
            const int lw = out.levelWidth(level);
            const int lh = out.levelHeight(level);
            if (level > 0) {
                std::vector<float> next_f32(static_cast<std::size_t>(lw) * lh * params.channels, 0.0f);
                for (int y = 0; y < lh; ++y) {
                    const int sy0 = std::min(y * 2, cur_h - 1);
                    const int sy1 = std::min(sy0 + 1, cur_h - 1);
                    for (int x = 0; x < lw; ++x) {
                        const int sx0 = std::min(x * 2, cur_w - 1);
                        const int sx1 = std::min(sx0 + 1, cur_w - 1);
                        const std::size_t dst_idx = (static_cast<std::size_t>(y) * lw + x) * params.channels;
                        const std::size_t i00 = (static_cast<std::size_t>(sy0) * cur_w + sx0) * params.channels;
                        const std::size_t i10 = (static_cast<std::size_t>(sy0) * cur_w + sx1) * params.channels;
                        const std::size_t i01 = (static_cast<std::size_t>(sy1) * cur_w + sx0) * params.channels;
                        const std::size_t i11 = (static_cast<std::size_t>(sy1) * cur_w + sx1) * params.channels;
                        for (std::uint32_t c = 0; c < params.channels; ++c) {
                            next_f32[dst_idx + c] = 0.25f * (cur_f32[i00 + c] + cur_f32[i10 + c] + cur_f32[i01 + c] + cur_f32[i11 + c]);
                        }
                    }
                }
                cur_f32.swap(next_f32);
                cur_w = lw;
                cur_h = lh;
            }

            const std::size_t lvl_count = static_cast<std::size_t>(lw) * lh * params.channels;
            Imf::FrameBuffer lfb;
            std::vector<Imath::half> lvl_half;
            if (params.half_float) {
                lvl_half.resize(lvl_count);
                for (std::size_t i = 0; i < lvl_count; ++i) {
                    lvl_half[i] = Imath::half(cur_f32[i]);
                }
                const std::size_t x_stride = sizeof(Imath::half) * params.channels;
                const std::size_t y_stride = x_stride * static_cast<std::size_t>(lw);
                for (std::uint32_t c = 0; c < params.channels; ++c) {
                    char* base = reinterpret_cast<char*>(lvl_half.data() + c)
                        - static_cast<std::ptrdiff_t>(data_x) * static_cast<std::ptrdiff_t>(x_stride)
                        - static_cast<std::ptrdiff_t>(data_y) * static_cast<std::ptrdiff_t>(y_stride);
                    lfb.insert(ch_names[c], Imf::Slice(Imf::HALF, base, x_stride, y_stride));
                }
            } else {
                const std::size_t x_stride = sizeof(float) * params.channels;
                const std::size_t y_stride = x_stride * static_cast<std::size_t>(lw);
                for (std::uint32_t c = 0; c < params.channels; ++c) {
                    char* base = reinterpret_cast<char*>(cur_f32.data() + c)
                        - static_cast<std::ptrdiff_t>(data_x) * static_cast<std::ptrdiff_t>(x_stride)
                        - static_cast<std::ptrdiff_t>(data_y) * static_cast<std::ptrdiff_t>(y_stride);
                    lfb.insert(ch_names[c], Imf::Slice(Imf::FLOAT, base, x_stride, y_stride));
                }
            }
            out.setFrameBuffer(lfb);
            out.writeTiles(0, out.numXTiles(level) - 1, 0, out.numYTiles(level) - 1, level);
        }
    } else if (params.tile_size > 0) {
        header.setTileDescription(Imf::TileDescription(params.tile_size, params.tile_size, Imf::ONE_LEVEL));
        Imf::TiledOutputFile out(ostream, header);
        out.setFrameBuffer(fb);
        out.writeTiles(0, out.numXTiles() - 1, 0, out.numYTiles() - 1);
    } else {
        Imf::OutputFile out(ostream, header);
        out.setFrameBuffer(fb);
        out.writePixels(h);
    }
}

} // namespace mc_native
