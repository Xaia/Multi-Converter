use mc_core::image_io::{write_image_f32, FloatImage, WriteImageOptions};
use mc_core::settings::{BitDepth, ImageFormat};
use mc_native::ExrCompression;
use tempfile::tempdir;

fn parse_png_chunks(bytes: &[u8]) -> Vec<([u8; 4], Vec<u8>)> {
    assert_eq!(&bytes[..8], b"\x89PNG\r\n\x1a\n");
    let mut chunks = Vec::new();
    let mut pos = 8usize;
    while pos + 12 <= bytes.len() {
        let len = u32::from_be_bytes(bytes[pos..pos + 4].try_into().unwrap()) as usize;
        let kind: [u8; 4] = bytes[pos + 4..pos + 8].try_into().unwrap();
        let data = bytes[pos + 8..pos + 8 + len].to_vec();
        chunks.push((kind, data));
        pos += 12 + len;
    }
    chunks
}

#[test]
fn png_hdr_cicp_pq_and_hlg_tags() {
    let dir = tempdir().unwrap();
    let img = FloatImage {
        width: 8,
        height: 8,
        channels: 3,
        data: vec![0.5f32; 8 * 8 * 3],
        header_hint: Default::default(),
    };

    let pq_path = dir.path().join("hdr_pq.png");
    let mut opts = WriteImageOptions {
        format: ImageFormat::Png,
        bit_depth: BitDepth::U16,
        exr_compression: ExrCompression::Dwaa,
        exr_dwa_level: 45.0,
        exr_tile_size: 0,
        exr_generate_mipmaps: false,
        jpeg_quality: 95,
        output_colorspace: "Rec.2100-PQ - Display".into(),
        png_hdr_tagging: true,
        png_hdr_preset: "BT.2100 PQ (BT.2020 primaries, full range)".into(),
        png_strip_conflicts: true,
    };
    write_image_f32(&pq_path, &img, &opts).unwrap();

    let pq_bytes = std::fs::read(&pq_path).unwrap();
    let pq_chunks = parse_png_chunks(&pq_bytes);
    let cicp = pq_chunks
        .iter()
        .find(|(k, _)| k == b"cICP")
        .expect("cICP chunk must be present");
    assert_eq!(cicp.1, vec![9, 16, 0, 1]);
    assert!(
        !pq_chunks
            .iter()
            .any(|(k, _)| k == b"sRGB" || k == b"gAMA" || k == b"cHRM" || k == b"iCCP"),
        "Conflicting chunks must be stripped"
    );

    let hlg_path = dir.path().join("hdr_hlg.png");
    opts.png_hdr_preset = "BT.2100 HLG (BT.2020 primaries, full range)".into();
    write_image_f32(&hlg_path, &img, &opts).unwrap();
    let hlg_bytes = std::fs::read(&hlg_path).unwrap();
    let hlg_chunks = parse_png_chunks(&hlg_bytes);
    let cicp_hlg = hlg_chunks
        .iter()
        .find(|(k, _)| k == b"cICP")
        .expect("cICP chunk must be present for HLG");
    assert_eq!(cicp_hlg.1, vec![9, 18, 0, 1]);
}
