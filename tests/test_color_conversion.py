"""Color regressions, including actual MP4 pixels and playback metadata."""
import copy
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import PyOpenColorIO as ocio
import OpenImageIO as oiio

from src.converters.image_converter import ImageConverter
from src.core.color_detection import ColorSpaceDetector


FFMPEG = os.environ.get("MULTI_CONVERTER_TEST_FFMPEG") or shutil.which("ffmpeg")
FFPROBE = str(Path(FFMPEG).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")) if FFMPEG else None


class ColorConversionTests(unittest.TestCase):
    def setUp(self):
        self.converter = ImageConverter()

    def test_acescg_filename_wins_over_metadata(self):
        with patch.object(self.converter, "get_image_info", return_value={
            "extra_attribs": {"oiio:ColorSpace": "ACES2065-1"},
        }):
            self.assertEqual(self.converter.detect_colorspace("reference_ACEScg.exr"), "ACEScg")
        self.assertEqual(
            self.converter.detect_colorspace("reference_acescg.exr", {
                "colorspace_overrides": {"reference_acescg.exr": "Raw"},
            }), "Raw",
        )

    def test_ui_detection_uses_same_filename_rule(self):
        detector = ColorSpaceDetector()
        with patch.object(detector, "_get_bit_depth", return_value=16):
            result = detector.detect("reference_ACEScg_display.exr", {
                "custom_suffix_map_16": "_display=Raw",
            })
        self.assertEqual(result.colorspace, "ACEScg")

    def test_chromaticities_are_matched_instead_of_assumed_ap0(self):
        cases = [
            ((.713, .293, .165, .830, .128, .044, .32168, .33767), "ACEScg"),
            ((.7347, .2653, 0, 1, .0001, -.077, .32168, .33767), "ACES2065-1"),
            ((.64, .33, .30, .60, .15, .06, .3127, .3290), "Linear Rec.709 (sRGB)"),
            ((.68, .32, .265, .69, .15, .06, .3127, .3290), "Linear Rec.709 (sRGB)"),
        ]
        for coordinates, expected in cases:
            with self.subTest(expected=expected, coordinates=coordinates), patch.object(
                self.converter, "get_image_info", return_value={
                    "extra_attribs": {"chromaticities": str(coordinates)},
                },
            ), patch.object(self.converter._detector, "_get_bit_depth", return_value=None):
                self.assertEqual(self.converter.detect_colorspace("reference.exr"), expected)

    def test_display_view_is_baked_when_config_default_is_untonemapped(self):
        config = copy.deepcopy(self.converter.ocio_config)
        config.setDefaultViewTransformName("Un-tone-mapped")
        self.converter.ocio_config = config
        original = np.array([[[.18, .18, .18], [.3, .2, .1]]], dtype=np.float32)
        expected = original.copy()
        config.getProcessor(
            "ACEScg", "sRGB - Display", "ACES 1.0 - SDR Video", ocio.TRANSFORM_DIR_FORWARD,
        ).getDefaultCPUProcessor().applyRGB(expected.reshape(-1, 3))
        actual = self.converter.apply_colorspace_transform(original.copy(), "ACEScg", "sRGB - Display")
        np.testing.assert_allclose(actual, expected, atol=1e-6)

    def test_missing_ocio_does_not_silently_export_unconverted_pixels(self):
        self.converter.ocio_config = None
        pixels = np.ones((1, 1, 3), dtype=np.float32)
        with self.assertRaisesRegex(RuntimeError, "OpenColorIO"):
            self.converter.apply_colorspace_transform(pixels, "ACEScg", "sRGB - Display")
        self.assertIs(self.converter.apply_colorspace_transform(pixels, "Raw", "sRGB - Display"), pixels)


@unittest.skipUnless(FFMPEG and FFPROBE and Path(FFPROBE).is_file(), "Set MULTI_CONVERTER_TEST_FFMPEG to run MP4 regressions")
class EncodedColorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.converter = ImageConverter()
        # Broad constant patches isolate color conversion from chroma edges.
        self.colors = np.array([
            [0, 0, 0], [.18, .18, .18], [.3, .2, .1],
            [.1, .3, .2], [.05, .1, .4], [1, 1, 1],
        ], dtype=np.float32)
        pixels = np.repeat(np.repeat(self.colors[None, :, :], 64, axis=1), 64, axis=0)
        self.source = self.folder / "chart_acescg.exr"
        buf = oiio.ImageBuf(oiio.ImageSpec(pixels.shape[1], pixels.shape[0], 3, oiio.FLOAT))
        buf.set_pixels(oiio.ROI.All, pixels)
        self.assertTrue(buf.write(str(self.source)))

    def settings(self, **changes):
        settings = {
            "input_colorspace": "Auto-detect", "output_colorspace": "sRGB - Display",
            "output_path": str(self.folder), "sequence_files": [str(self.source)],
            "ffmpeg_path": FFMPEG, "sequence_video_crf": 0,
            "sequence_video_preset": "ultrafast", "suffix": "video",
        }
        settings.update(changes)
        return settings

    def test_prepared_frames_preserve_16_bit_display_values(self):
        prepared = self.folder / "prepared.png"
        self.assertIsNone(self.converter._prepare_frame_for_video(str(self.source), str(prepared), self.settings()))
        buf = oiio.ImageBuf(str(prepared))
        self.assertEqual(buf.spec().format, oiio.TypeDesc(oiio.UINT16))
        actual = buf.get_pixels(oiio.FLOAT)[32, 32::64, :3]
        expected = self.colors.copy()
        self.converter.ocio_config.getProcessor(
            "ACEScg", "sRGB - Display", "ACES 1.0 - SDR Video", ocio.TRANSFORM_DIR_FORWARD,
        ).getDefaultCPUProcessor().applyRGB(expected)
        np.testing.assert_allclose(actual, np.clip(expected, 0, 1), atol=1 / 65535)

    def test_mp4_matches_ocio_rgb_and_signals_its_encoding(self):
        for output, transfer, codec in [
            ("sRGB - Display", "iec61966-2-1", "H.264 (libx264)"),
            ("Rec.1886 Rec.709 - Display", "bt709", "H.264 (libx264)"),
            ("sRGB - Display", "iec61966-2-1", "H.265 (libx265)"),
        ]:
            for resize in [{}, {"image_scale_percent": 50}, {
                "sequence_video_resolution": "Custom", "sequence_video_custom_width": 384,
                "sequence_video_custom_height": 128, "sequence_video_scaling_mode": "Fit",
            }]:
                with self.subTest(output=output, resize=resize, codec=codec):
                    result = self.converter.convert_sequence_to_video(str(self.source), self.settings(
                        output_colorspace=output, sequence_video_codec=codec,
                        metadata_policy="Strip", **resize,
                    ))
                    self.assertTrue(result["success"], result.get("error"))
                    probe = subprocess.run([
                        FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_streams",
                        "-of", "json", result["output_path"],
                    ], capture_output=True, text=True, check=True)
                    stream = json.loads(probe.stdout)["streams"][0]
                    for field, expected in {
                        "color_space": "bt709", "color_primaries": "bt709",
                        "color_transfer": transfer, "color_range": "tv",
                    }.items():
                        self.assertEqual(stream[field], expected)
                    decoded = subprocess.run([
                        FFMPEG, "-v", "error", "-i", result["output_path"], "-frames:v", "1",
                        "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
                    ], capture_output=True, check=True)
                    rgb = np.frombuffer(decoded.stdout, dtype=np.uint8).reshape(stream["height"], stream["width"], 3)
                    xs = ((np.arange(6) + .5) * stream["width"] / 6).astype(int)
                    actual = rgb[stream["height"] // 2, xs].astype(float)
                    expected = self.colors.copy()
                    self.converter.ocio_config.getProcessor(
                        "ACEScg", output, "ACES 1.0 - SDR Video", ocio.TRANSFORM_DIR_FORWARD,
                    ).getDefaultCPUProcessor().applyRGB(expected)
                    expected = np.clip(expected, 0, 1) * 255
                    # Allow RGB/limited-range YCbCr integer rounding at 8 bits.
                    np.testing.assert_allclose(actual, expected, atol=3)

    def test_unsupported_video_display_does_not_get_sdr_tags(self):
        result = self.converter.convert_sequence_to_video(str(self.source), self.settings(
            output_colorspace="Rec.2100-PQ - Display",
        ))
        self.assertFalse(result["success"])
        self.assertIn("MP4 output supports", result["error"])
        self.assertFalse(list(self.folder.glob("*.mp4")))


if __name__ == "__main__":
    unittest.main()
