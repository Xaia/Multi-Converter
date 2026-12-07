"""Regression tests for EXR dataWindow vs displayWindow handling across conversions."""
import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np
import OpenImageIO as oiio

from src.converters.image_converter import ImageConverter
from src.converters.video_converter import VideoConverter
from src.core.preview_color import PreviewColorProcessor


def _make_distinct_frame(width: int, height: int) -> np.ndarray:
    """Create a synthetic ACEScg float32 frame with distinct non-repeating rows."""
    yy, xx = np.mgrid[0:height, 0:width]
    frame = np.zeros((height, width, 3), dtype=np.float32)
    frame[..., 0] = 0.25 + 0.20 * np.sin(yy * 0.45 + xx * 0.03)
    frame[..., 1] = 0.25 + 0.20 * np.cos(yy * 0.37 - xx * 0.04)
    frame[..., 2] = 0.25 + 0.20 * np.sin(yy * 0.53 + xx * 0.05)
    return frame


def _write_exr(
    path: Path,
    pixels: np.ndarray,
    *,
    x: int = 0,
    y: int = 0,
    full_x: int = 0,
    full_y: int = 0,
    full_width: int | None = None,
    full_height: int | None = None,
    pixel_type=oiio.HALF,
):
    height, width, channels = pixels.shape
    spec = oiio.ImageSpec(width, height, channels, pixel_type)
    spec.x = x
    spec.y = y
    spec.full_x = full_x
    spec.full_y = full_y
    spec.full_width = width if full_width is None else full_width
    spec.full_height = height if full_height is None else full_height
    spec.attribute("oiio:ColorSpace", "ACEScg")
    buf = oiio.ImageBuf(spec)
    buf.set_pixels(buf.roi, pixels)
    ok = buf.write(str(path))
    if not ok or buf.has_error:
        raise RuntimeError(buf.geterror() or f"Failed to write {path}")


def _min_edge_row_diff(pixels: np.ndarray, edge_rows: int = 24) -> tuple[float, float]:
    """Return min row-to-row MAE across the top and bottom edge bands."""
    top_mae = np.abs(pixels[1 : edge_rows + 1] - pixels[0:edge_rows]).mean(axis=(1, 2))
    bot_mae = np.abs(pixels[-edge_rows:] - pixels[-edge_rows - 1 : -1]).mean(axis=(1, 2))
    return float(top_mae.min()), float(bot_mae.min())


class ExrDisplayWindowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        self.image_converter = ImageConverter()
        self.video_converter = VideoConverter()

    def test_overscan_exr_to_jpg_and_back_to_exr_crops_stretched_edges(self):
        width, height, overscan = 320, 180, 32
        visible = _make_distinct_frame(width, height)
        # Simulate Nuke / lens-distortion overscan with edge-repeated top/bottom pixels.
        overscan_pixels = np.pad(visible, ((overscan, overscan), (0, 0), (0, 0)), mode="edge")
        src_exr = self.dir / "shot_001.1001.exr"
        _write_exr(
            src_exr,
            overscan_pixels,
            x=0,
            y=-overscan,
            full_x=0,
            full_y=0,
            full_width=width,
            full_height=height,
        )

        # EXR -> JPG
        jpg_result = self.image_converter.convert(
            str(src_exr),
            {
                "format": "JPEG",
                "bit_depth": "8-bit",
                "input_colorspace": "ACEScg",
                "output_colorspace": "sRGB - Display",
                "output_path": str(self.dir),
                "suffix": "_jpg",
                "jpeg_quality": 95,
            },
        )
        self.assertTrue(jpg_result["success"], jpg_result.get("error"))
        jpg_buf = oiio.ImageBuf(jpg_result["output_path"])
        jpg_spec = jpg_buf.spec()
        self.assertEqual((jpg_spec.width, jpg_spec.height), (width, height))
        jpg_pixels = jpg_buf.get_pixels(oiio.FLOAT)
        top_min, bot_min = _min_edge_row_diff(jpg_pixels)
        self.assertGreater(top_min, 0.02)
        self.assertGreater(bot_min, 0.02)

        # JPG -> EXR (back)
        back_result = self.image_converter.convert(
            jpg_result["output_path"],
            {
                "format": "EXR",
                "bit_depth": "16-bit Half Float",
                "compression": "ZIP",
                "input_colorspace": "sRGB - Display",
                "output_colorspace": "ACEScg",
                "output_path": str(self.dir),
                "suffix": "_back",
            },
        )
        self.assertTrue(back_result["success"], back_result.get("error"))
        back_buf = oiio.ImageBuf(back_result["output_path"])
        back_spec = back_buf.spec()
        self.assertEqual((back_spec.width, back_spec.height), (width, height))
        self.assertEqual((back_spec.full_width, back_spec.full_height), (width, height))
        self.assertEqual((back_spec.x, back_spec.y), (0, 0))
        top_min, bot_min = _min_edge_row_diff(back_buf.get_pixels(oiio.FLOAT))
        self.assertGreater(top_min, 0.02)
        self.assertGreater(bot_min, 0.02)

    def test_positive_full_origin_overscan_exr_to_jpg(self):
        width, height, ov_x, ov_y = 320, 180, 16, 24
        visible = _make_distinct_frame(width, height)
        padded = np.pad(visible, ((ov_y, ov_y), (ov_x, ov_x), (0, 0)), mode="edge")
        src_exr = self.dir / "pos_origin.exr"
        _write_exr(
            src_exr,
            padded,
            x=0,
            y=0,
            full_x=ov_x,
            full_y=ov_y,
            full_width=width,
            full_height=height,
        )

        res = self.image_converter.convert(
            str(src_exr),
            {
                "format": "JPEG",
                "bit_depth": "8-bit",
                "input_colorspace": "ACEScg",
                "output_colorspace": "sRGB - Display",
                "output_path": str(self.dir),
                "suffix": "_pos",
            },
        )
        self.assertTrue(res["success"], res.get("error"))
        out_buf = oiio.ImageBuf(res["output_path"])
        self.assertEqual((out_buf.spec().width, out_buf.spec().height), (width, height))
        top_min, bot_min = _min_edge_row_diff(out_buf.get_pixels(oiio.FLOAT))
        self.assertGreater(top_min, 0.02)
        self.assertGreater(bot_min, 0.02)

    def test_cropped_data_window_exr_pads_to_display_window_with_black(self):
        width, height, bar = 320, 180, 24
        active = _make_distinct_frame(width, height - 2 * bar)
        src_exr = self.dir / "cropped_bbox.exr"
        _write_exr(
            src_exr,
            active,
            x=0,
            y=bar,
            full_x=0,
            full_y=0,
            full_width=width,
            full_height=height,
        )

        res = self.image_converter.convert(
            str(src_exr),
            {
                "format": "PNG",
                "bit_depth": "8-bit",
                "input_colorspace": "ACEScg",
                "output_colorspace": "sRGB - Display",
                "output_path": str(self.dir),
                "suffix": "_png",
            },
        )
        self.assertTrue(res["success"], res.get("error"))
        out_buf = oiio.ImageBuf(res["output_path"])
        self.assertEqual((out_buf.spec().width, out_buf.spec().height), (width, height))
        pix = out_buf.get_pixels(oiio.FLOAT)
        # Missing top/bottom rows outside dataWindow must be black, not stretched edge pixels.
        self.assertLess(float(pix[:bar].max()), 0.01)
        self.assertLess(float(pix[-bar:].max()), 0.01)
        self.assertGreater(float(pix[bar:-bar].mean()), 0.1)

    def test_overscan_exr_to_exr_normalizes_display_window_and_preserves_hdr(self):
        width, height, overscan = 128, 64, 16
        visible = np.zeros((height, width, 3), dtype=np.float32)
        visible[..., 0] = 8.5
        visible[..., 1] = -0.02
        visible[..., 2] = 0.18
        overscan_pixels = np.pad(visible, ((overscan, overscan), (0, 0), (0, 0)), mode="constant", constant_values=99.0)
        src_exr = self.dir / "hdr_overscan.exr"
        _write_exr(
            src_exr,
            overscan_pixels,
            x=0,
            y=-overscan,
            full_x=0,
            full_y=0,
            full_width=width,
            full_height=height,
            pixel_type=oiio.FLOAT,
        )

        res = self.image_converter.convert(
            str(src_exr),
            {
                "format": "EXR",
                "bit_depth": "32-bit Float",
                "compression": "ZIP",
                "input_colorspace": "Raw",
                "output_colorspace": "Raw (No Conversion)",
                "output_path": str(self.dir),
                "suffix": "_clean",
            },
        )
        self.assertTrue(res["success"], res.get("error"))
        out_buf = oiio.ImageBuf(res["output_path"])
        spec = out_buf.spec()
        self.assertEqual((spec.x, spec.y, spec.width, spec.height), (0, 0, width, height))
        self.assertEqual((spec.full_x, spec.full_y, spec.full_width, spec.full_height), (0, 0, width, height))
        pix = out_buf.get_pixels(oiio.FLOAT)
        self.assertAlmostEqual(float(pix[0, 0, 0]), 8.5, places=3)
        self.assertAlmostEqual(float(pix[0, 0, 1]), -0.02, places=3)
        self.assertAlmostEqual(float(pix[0, 0, 2]), 0.18, places=3)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not available")
    def test_overscan_exr_sequence_to_mp4_and_back_to_exr(self):
        width, height, overscan = 320, 180, 32
        frames = []
        for frame_num in (1001, 1002):
            visible = _make_distinct_frame(width, height)
            overscan_pixels = np.pad(visible, ((overscan, overscan), (0, 0), (0, 0)), mode="edge")
            frame_path = self.dir / f"plate.{frame_num}.exr"
            _write_exr(
                frame_path,
                overscan_pixels,
                x=0,
                y=-overscan,
                full_x=0,
                full_y=0,
                full_width=width,
                full_height=height,
            )
            frames.append(str(frame_path))

        # EXR sequence -> MP4
        mp4_res = self.image_converter.convert_sequence_to_video(
            frames[0],
            {
                "sequence_files": frames,
                "sequence_name": "plate",
                "output_path": str(self.dir),
                "input_colorspace": "ACEScg",
                "output_colorspace": "sRGB - Display",
                "sequence_video_fps": "24",
                "sequence_video_crf": 16,
            },
        )
        self.assertTrue(mp4_res["success"], mp4_res.get("error"))
        info = self.video_converter.get_media_info(mp4_res["output_path"])
        video_stream = next(s for s in info["streams"] if s.get("codec_type") == "video")
        self.assertEqual((video_stream["width"], video_stream["height"]), (width, height))

        # MP4 -> EXR sequence (back)
        back_dir = self.dir / "mp4_to_exr"
        exr_res = self.video_converter.convert(
            mp4_res["output_path"],
            {
                "output_mode": "Image Sequence",
                "sequence_format": "EXR",
                "sequence_colorspace": "ACEScg",
                "sequence_range_mode": "Full Clip",
                "output_path": str(back_dir),
                "suffix": "_back",
            },
        )
        self.assertTrue(exr_res["success"], exr_res.get("error"))
        out_exrs = sorted(back_dir.glob("*.exr"))
        self.assertGreaterEqual(len(out_exrs), 1)
        back_buf = oiio.ImageBuf(str(out_exrs[0]))
        back_spec = back_buf.spec()
        self.assertEqual((back_spec.width, back_spec.height), (width, height))
        top_min, bot_min = _min_edge_row_diff(back_buf.get_pixels(oiio.FLOAT))
        self.assertGreater(top_min, 0.02)
        self.assertGreater(bot_min, 0.02)

    def test_preview_color_processor_respects_display_window(self):
        width, height, overscan = 320, 180, 24
        visible = _make_distinct_frame(width, height)
        overscan_pixels = np.pad(visible, ((overscan, overscan), (0, 0), (0, 0)), mode="edge")
        src_exr = self.dir / "preview_ov.exr"
        _write_exr(
            src_exr,
            overscan_pixels,
            x=0,
            y=-overscan,
            full_x=0,
            full_y=0,
            full_width=width,
            full_height=height,
        )
        out_jpg = self.dir / "preview_out.jpg"
        processor = PreviewColorProcessor()
        ok = processor.apply_display_transform(
            str(src_exr),
            str(out_jpg),
            input_colorspace="ACEScg",
            display_colorspace="sRGB - Display",
        )
        self.assertTrue(ok)
        out_buf = oiio.ImageBuf(str(out_jpg))
        self.assertEqual((out_buf.spec().width, out_buf.spec().height), (width, height))
        top_min, bot_min = _min_edge_row_diff(out_buf.get_pixels(oiio.FLOAT))
        self.assertGreater(top_min, 0.02)
        self.assertGreater(bot_min, 0.02)


if __name__ == "__main__":
    unittest.main()
