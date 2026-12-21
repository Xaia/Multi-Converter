use std::sync::Arc;

use bytemuck::{Pod, Zeroable};
use eframe::wgpu;
use egui_wgpu::{Callback, CallbackResources, CallbackTrait, ScreenDescriptor};
use mc_native::BakedLut3D;

const SHADER_WGSL: &str = r#"
struct Uniforms {
    scale_x: f32,
    scale_y: f32,
    use_lut: f32,
    lut_size: f32,
};

@group(0) @binding(0) var<uniform> u: Uniforms;
@group(0) @binding(1) var frame_tex: texture_2d<f32>;
@group(0) @binding(2) var frame_sampler: sampler;
@group(0) @binding(3) var lut_tex: texture_3d<f32>;
@group(0) @binding(4) var lut_sampler: sampler;

struct VsOut {
    @builtin(position) pos: vec4<f32>,
    @location(0) uv: vec2<f32>,
};

@vertex
fn vs_main(@builtin(vertex_index) idx: u32) -> VsOut {
    var positions = array<vec2<f32>, 6>(
        vec2<f32>(-1.0, -1.0),
        vec2<f32>( 1.0, -1.0),
        vec2<f32>(-1.0,  1.0),
        vec2<f32>(-1.0,  1.0),
        vec2<f32>( 1.0, -1.0),
        vec2<f32>( 1.0,  1.0),
    );
    var uvs = array<vec2<f32>, 6>(
        vec2<f32>(0.0, 1.0),
        vec2<f32>(1.0, 1.0),
        vec2<f32>(0.0, 0.0),
        vec2<f32>(0.0, 0.0),
        vec2<f32>(1.0, 1.0),
        vec2<f32>(1.0, 0.0),
    );
    let p = positions[idx];
    var out: VsOut;
    out.pos = vec4<f32>(p.x * u.scale_x, p.y * u.scale_y, 0.0, 1.0);
    out.uv = uvs[idx];
    return out;
}

@fragment
fn fs_main(in: VsOut) -> @location(0) vec4<f32> {
    var c = textureSample(frame_tex, frame_sampler, in.uv);
    if (u.use_lut > 0.5) {
        let n = u.lut_size;
        let coord = (clamp(c.rgb, vec3<f32>(0.0), vec3<f32>(1.0)) * (n - 1.0) + 0.5) / n;
        let mapped = textureSample(lut_tex, lut_sampler, coord);
        c = vec4<f32>(mapped.rgb, 1.0);
    }
    return vec4<f32>(c.rgb, 1.0);
}
"#;

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct ViewportUniforms {
    scale_x: f32,
    scale_y: f32,
    use_lut: f32,
    lut_size: f32,
}

pub struct ViewportGpuResources {
    pipeline: wgpu::RenderPipeline,
    bind_group_layout: wgpu::BindGroupLayout,
    uniform_buf: wgpu::Buffer,
    sampler: wgpu::Sampler,
    frame_tex: wgpu::Texture,
    frame_view: wgpu::TextureView,
    frame_size: (u32, u32),
    last_frame_ptr: usize,
    lut_tex: wgpu::Texture,
    lut_view: wgpu::TextureView,
    lut_size: u32,
    last_lut_key: String,
    bind_group: wgpu::BindGroup,
}

impl ViewportGpuResources {
    pub fn new(device: &wgpu::Device, queue: &wgpu::Queue, target_format: wgpu::TextureFormat) -> Self {
        let shader = device.create_shader_module(wgpu::ShaderModuleDescriptor {
            label: Some("mc_viewport_shader"),
            source: wgpu::ShaderSource::Wgsl(SHADER_WGSL.into()),
        });

        let bind_group_layout = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("mc_viewport_bgl"),
            entries: &[
                wgpu::BindGroupLayoutEntry {
                    binding: 0,
                    visibility: wgpu::ShaderStages::VERTEX_FRAGMENT,
                    ty: wgpu::BindingType::Buffer {
                        ty: wgpu::BufferBindingType::Uniform,
                        has_dynamic_offset: false,
                        min_binding_size: None,
                    },
                    count: None,
                },
                wgpu::BindGroupLayoutEntry {
                    binding: 1,
                    visibility: wgpu::ShaderStages::FRAGMENT,
                    ty: wgpu::BindingType::Texture {
                        sample_type: wgpu::TextureSampleType::Float { filterable: true },
                        view_dimension: wgpu::TextureViewDimension::D2,
                        multisampled: false,
                    },
                    count: None,
                },
                wgpu::BindGroupLayoutEntry {
                    binding: 2,
                    visibility: wgpu::ShaderStages::FRAGMENT,
                    ty: wgpu::BindingType::Sampler(wgpu::SamplerBindingType::Filtering),
                    count: None,
                },
                wgpu::BindGroupLayoutEntry {
                    binding: 3,
                    visibility: wgpu::ShaderStages::FRAGMENT,
                    ty: wgpu::BindingType::Texture {
                        sample_type: wgpu::TextureSampleType::Float { filterable: true },
                        view_dimension: wgpu::TextureViewDimension::D3,
                        multisampled: false,
                    },
                    count: None,
                },
                wgpu::BindGroupLayoutEntry {
                    binding: 4,
                    visibility: wgpu::ShaderStages::FRAGMENT,
                    ty: wgpu::BindingType::Sampler(wgpu::SamplerBindingType::Filtering),
                    count: None,
                },
            ],
        });

        let pipeline_layout = device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor {
            label: Some("mc_viewport_pl"),
            bind_group_layouts: &[&bind_group_layout],
            push_constant_ranges: &[],
        });

        let pipeline = device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
            label: Some("mc_viewport_pipeline"),
            layout: Some(&pipeline_layout),
            vertex: wgpu::VertexState {
                module: &shader,
                entry_point: Some("vs_main"),
                buffers: &[],
                compilation_options: Default::default(),
            },
            fragment: Some(wgpu::FragmentState {
                module: &shader,
                entry_point: Some("fs_main"),
                targets: &[Some(wgpu::ColorTargetState {
                    format: target_format,
                    blend: Some(wgpu::BlendState::REPLACE),
                    write_mask: wgpu::ColorWrites::ALL,
                })],
                compilation_options: Default::default(),
            }),
            primitive: wgpu::PrimitiveState::default(),
            depth_stencil: None,
            multisample: wgpu::MultisampleState::default(),
            multiview: None,
            cache: None,
        });

        let uniform_buf = device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("mc_viewport_uniforms"),
            size: std::mem::size_of::<ViewportUniforms>() as u64,
            usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST,
            mapped_at_creation: false,
        });

        let sampler = device.create_sampler(&wgpu::SamplerDescriptor {
            label: Some("mc_viewport_sampler"),
            mag_filter: wgpu::FilterMode::Linear,
            min_filter: wgpu::FilterMode::Linear,
            mipmap_filter: wgpu::FilterMode::Nearest,
            address_mode_u: wgpu::AddressMode::ClampToEdge,
            address_mode_v: wgpu::AddressMode::ClampToEdge,
            address_mode_w: wgpu::AddressMode::ClampToEdge,
            ..Default::default()
        });

        let (frame_tex, frame_view) = create_frame_texture(device, 2, 2);
        let (lut_tex, lut_view) = create_identity_lut_texture(device, queue, 2);
        let bind_group =
            make_bind_group(device, &bind_group_layout, &uniform_buf, &frame_view, &sampler, &lut_view);

        Self {
            pipeline,
            bind_group_layout,
            uniform_buf,
            sampler,
            frame_tex,
            frame_view,
            frame_size: (2, 2),
            last_frame_ptr: 0,
            lut_tex,
            lut_view,
            lut_size: 2,
            last_lut_key: String::new(),
            bind_group,
        }
    }
}

fn create_frame_texture(device: &wgpu::Device, w: u32, h: u32) -> (wgpu::Texture, wgpu::TextureView) {
    let tex = device.create_texture(&wgpu::TextureDescriptor {
        label: Some("mc_viewport_frame"),
        size: wgpu::Extent3d {
            width: w.max(1),
            height: h.max(1),
            depth_or_array_layers: 1,
        },
        mip_level_count: 1,
        sample_count: 1,
        dimension: wgpu::TextureDimension::D2,
        format: wgpu::TextureFormat::Rgba8Unorm,
        usage: wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::COPY_DST,
        view_formats: &[],
    });
    let view = tex.create_view(&Default::default());
    (tex, view)
}

fn create_identity_lut_texture(
    device: &wgpu::Device,
    queue: &wgpu::Queue,
    edge: u32,
) -> (wgpu::Texture, wgpu::TextureView) {
    let n = edge.max(2);
    let mut data = Vec::with_capacity((n * n * n * 4) as usize);
    for b in 0..n {
        for g in 0..n {
            for r in 0..n {
                data.push(((r * 255) / (n - 1)) as u8);
                data.push(((g * 255) / (n - 1)) as u8);
                data.push(((b * 255) / (n - 1)) as u8);
                data.push(255);
            }
        }
    }
    create_lut_texture_from_rgba8(device, queue, n, &data)
}

fn create_lut_texture_from_rgba8(
    device: &wgpu::Device,
    queue: &wgpu::Queue,
    edge: u32,
    rgba8: &[u8],
) -> (wgpu::Texture, wgpu::TextureView) {
    let tex = device.create_texture(&wgpu::TextureDescriptor {
        label: Some("mc_viewport_lut3d"),
        size: wgpu::Extent3d {
            width: edge,
            height: edge,
            depth_or_array_layers: edge,
        },
        mip_level_count: 1,
        sample_count: 1,
        dimension: wgpu::TextureDimension::D3,
        format: wgpu::TextureFormat::Rgba8Unorm,
        usage: wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::COPY_DST,
        view_formats: &[],
    });
    queue.write_texture(
        wgpu::TexelCopyTextureInfo {
            texture: &tex,
            mip_level: 0,
            origin: wgpu::Origin3d::ZERO,
            aspect: wgpu::TextureAspect::All,
        },
        rgba8,
        wgpu::TexelCopyBufferLayout {
            offset: 0,
            bytes_per_row: Some(edge * 4),
            rows_per_image: Some(edge),
        },
        wgpu::Extent3d {
            width: edge,
            height: edge,
            depth_or_array_layers: edge,
        },
    );
    let view = tex.create_view(&Default::default());
    (tex, view)
}

fn make_bind_group(
    device: &wgpu::Device,
    layout: &wgpu::BindGroupLayout,
    uniform_buf: &wgpu::Buffer,
    frame_view: &wgpu::TextureView,
    sampler: &wgpu::Sampler,
    lut_view: &wgpu::TextureView,
) -> wgpu::BindGroup {
    device.create_bind_group(&wgpu::BindGroupDescriptor {
        label: Some("mc_viewport_bg"),
        layout,
        entries: &[
            wgpu::BindGroupEntry {
                binding: 0,
                resource: uniform_buf.as_entire_binding(),
            },
            wgpu::BindGroupEntry {
                binding: 1,
                resource: wgpu::BindingResource::TextureView(frame_view),
            },
            wgpu::BindGroupEntry {
                binding: 2,
                resource: wgpu::BindingResource::Sampler(sampler),
            },
            wgpu::BindGroupEntry {
                binding: 3,
                resource: wgpu::BindingResource::TextureView(lut_view),
            },
            wgpu::BindGroupEntry {
                binding: 4,
                resource: wgpu::BindingResource::Sampler(sampler),
            },
        ],
    })
}

pub struct ViewportPaintCallback {
    pub frame_width: u32,
    pub frame_height: u32,
    pub rgba: Arc<Vec<u8>>,
    pub rect_aspect: f32,
    pub lut_key: String,
    pub lut: Option<Arc<BakedLut3D>>,
}

impl CallbackTrait for ViewportPaintCallback {
    fn prepare(
        &self,
        device: &wgpu::Device,
        queue: &wgpu::Queue,
        _screen_descriptor: &ScreenDescriptor,
        _egui_encoder: &mut wgpu::CommandEncoder,
        resources: &mut CallbackResources,
    ) -> Vec<wgpu::CommandBuffer> {
        let Some(res) = resources.get_mut::<ViewportGpuResources>() else {
            return Vec::new();
        };

        let mut rebuild_bg = false;
        let ptr = Arc::as_ptr(&self.rgba) as usize;
        if res.frame_size != (self.frame_width, self.frame_height) {
            let (tex, view) = create_frame_texture(device, self.frame_width, self.frame_height);
            res.frame_tex = tex;
            res.frame_view = view;
            res.frame_size = (self.frame_width, self.frame_height);
            res.last_frame_ptr = 0;
            rebuild_bg = true;
        }
        if res.last_frame_ptr != ptr
            && self.rgba.len() == (self.frame_width as usize) * (self.frame_height as usize) * 4
        {
            queue.write_texture(
                wgpu::TexelCopyTextureInfo {
                    texture: &res.frame_tex,
                    mip_level: 0,
                    origin: wgpu::Origin3d::ZERO,
                    aspect: wgpu::TextureAspect::All,
                },
                &self.rgba,
                wgpu::TexelCopyBufferLayout {
                    offset: 0,
                    bytes_per_row: Some(self.frame_width * 4),
                    rows_per_image: Some(self.frame_height),
                },
                wgpu::Extent3d {
                    width: self.frame_width,
                    height: self.frame_height,
                    depth_or_array_layers: 1,
                },
            );
            res.last_frame_ptr = ptr;
        }

        if let Some(lut) = &self.lut {
            if res.last_lut_key != self.lut_key {
                let rgba8: Vec<u8> = lut
                    .rgba_data
                    .iter()
                    .map(|&v| {
                        let c = if v.is_finite() { v.clamp(0.0, 1.0) } else { 0.0 };
                        (c * 255.0 + 0.5) as u8
                    })
                    .collect();
                let (tex, view) = create_lut_texture_from_rgba8(device, queue, lut.edge_len, &rgba8);
                res.lut_tex = tex;
                res.lut_view = view;
                res.lut_size = lut.edge_len;
                res.last_lut_key = self.lut_key.clone();
                rebuild_bg = true;
            }
        }

        if rebuild_bg {
            res.bind_group = make_bind_group(
                device,
                &res.bind_group_layout,
                &res.uniform_buf,
                &res.frame_view,
                &res.sampler,
                &res.lut_view,
            );
        }

        let frame_aspect = (self.frame_width.max(1) as f32) / (self.frame_height.max(1) as f32);
        let (scale_x, scale_y) = if frame_aspect > self.rect_aspect {
            (1.0, self.rect_aspect / frame_aspect)
        } else {
            (frame_aspect / self.rect_aspect.max(0.001), 1.0)
        };

        let uniforms = ViewportUniforms {
            scale_x,
            scale_y,
            use_lut: if self.lut.is_some() { 1.0 } else { 0.0 },
            lut_size: res.lut_size as f32,
        };
        queue.write_buffer(&res.uniform_buf, 0, bytemuck::bytes_of(&uniforms));

        Vec::new()
    }

    fn paint(
        &self,
        _info: egui::PaintCallbackInfo,
        render_pass: &mut wgpu::RenderPass<'static>,
        resources: &CallbackResources,
    ) {
        if let Some(res) = resources.get::<ViewportGpuResources>() {
            render_pass.set_pipeline(&res.pipeline);
            render_pass.set_bind_group(0, &res.bind_group, &[]);
            render_pass.draw(0..6, 0..1);
        }
    }
}

pub fn viewport_paint_callback(
    rect: egui::Rect,
    frame_width: u32,
    frame_height: u32,
    rgba: Arc<Vec<u8>>,
    lut_key: String,
    lut: Option<Arc<BakedLut3D>>,
) -> egui::PaintCallback {
    let rect_aspect = (rect.width().max(1.0)) / (rect.height().max(1.0));
    Callback::new_paint_callback(
        rect,
        ViewportPaintCallback {
            frame_width,
            frame_height,
            rgba,
            rect_aspect,
            lut_key,
            lut,
        },
    )
}
