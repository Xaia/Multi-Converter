"""Exercise sequence recognition through the Qt drop/import flow."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
import OpenImageIO as oiio

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from src.ui.main_window import MainWindow
from PyQt6.QtCore import QMimeData, QPointF, Qt, QUrl
from PyQt6.QtGui import QDropEvent
from PyQt6.QtWidgets import QApplication


class SequenceImportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.frames = [self.folder / f"sh1010_layout_v004.{frame}.jpg" for frame in range(1001, 1004)]
        for frame in self.frames:
            Image.new("RGB", (16, 16)).save(frame)
        with (
            patch.object(MainWindow, "SETTINGS_FILE", self.folder / "settings.json"),
            patch.object(MainWindow, "PRESETS_DIR", self.folder / "presets"),
            patch.object(MainWindow, "_run_startup_checks"),
        ):
            self.window = MainWindow()
        self.addCleanup(self.window.close)

    def drop(self, path):
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path))])
        event = QDropEvent(
            QPointF(20, 20), Qt.DropAction.CopyAction, mime,
            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
        )
        self.window.drop_area.dropEvent(event)

    def make_exr(self, name):
        path = self.folder / name
        buf = oiio.ImageBuf(oiio.ImageSpec(1, 1, 3, oiio.FLOAT))
        buf.setpixel(0, 0, (.18, .18, .18))
        self.assertTrue(buf.write(str(path)))
        return path

    def assert_sequence_mode(self):
        self.assertEqual(self.window.tab_widget.currentIndex(), 1)
        self.assertEqual(self.window.image_panel.get_settings()["image_output_mode"], "Video (Sequence -> MP4)")
        self.assertIn("3 frames (1001–1003)", self.window.drop_area.sequence_label.text())
        self.assertFalse(self.window.drop_area.sequence_label.isHidden())

    def test_folder_drop_selects_sequence_conversion(self):
        self.drop(self.folder)
        self.assert_sequence_mode()
        self.assertEqual(len(self.window.drop_area.get_files()), 3)

    def test_one_middle_frame_finds_siblings(self):
        self.drop(self.frames[1])
        self.assert_sequence_mode()
        groups = self.window._group_image_sequences(self.window.drop_area.get_files())
        self.assertEqual(groups, [{"name": "sh1010_layout_v004", "files": list(map(str, self.frames))}])

    def test_unrelated_stills_do_not_select_sequence_mode(self):
        for name in ("poster.jpg", "reference.jpg", "isolated.1001.jpg"):
            path = self.folder / name
            Image.new("RGB", (16, 16)).save(path)
            self.drop(path)
        self.assertEqual(self.window.tab_widget.currentIndex(), 1)
        self.assertEqual(self.window.image_panel.get_settings()["image_output_mode"], "Image Files")
        self.assertTrue(self.window.drop_area.sequence_label.isHidden())

    def test_manual_mode_survives_removal_and_clear_resets_summary(self):
        self.drop(self.folder)
        self.window.image_panel.image_output_mode_combo.setCurrentText("Image Files")
        self.window.drop_area.file_list.item(0).setSelected(True)
        self.window.drop_area.remove_selected()
        self.assertEqual(self.window.image_panel.get_settings()["image_output_mode"], "Image Files")
        self.window.drop_area.clear_files()
        self.assertTrue(self.window.drop_area.sequence_label.isHidden())

    def test_edit_tab_is_preserved(self):
        self.window.tab_widget.setCurrentIndex(2)
        self.drop(self.frames[0])
        self.assertEqual(self.window.tab_widget.currentIndex(), 2)

    def test_single_frame_expansion_ignores_directories(self):
        (self.folder / "sh1010_layout_v004.1004.jpg").mkdir()
        self.drop(self.frames[0])
        self.assert_sequence_mode()

    def test_single_exr_selects_jpeg_and_aces_display(self):
        path = self.make_exr("reference_acescg.exr")
        self.drop(path)
        settings = self.window.image_panel.get_settings()
        self.assertEqual(self.window.tab_widget.currentIndex(), 1)
        self.assertEqual(settings["image_output_mode"], "Image Files")
        self.assertEqual(settings["format"], "JPEG")
        self.assertEqual(settings["input_colorspace"], "Auto-detect")
        self.assertEqual(settings["output_colorspace"], "sRGB - Display")

    def test_photo_selects_png_without_rendering_the_view_again(self):
        path = self.folder / "reference.jpg"
        Image.new("RGB", (16, 16)).save(path)
        self.drop(path)
        settings = self.window.image_panel.get_settings()
        self.assertEqual(self.window.tab_widget.currentIndex(), 1)
        self.assertEqual(settings["image_output_mode"], "Image Files")
        self.assertEqual(settings["format"], "PNG")
        self.assertEqual(settings["output_colorspace"], "sRGB - Texture")

    def test_data_map_is_not_color_converted(self):
        path = self.folder / "material_roughness.png"
        Image.new("RGB", (16, 16)).save(path)
        self.drop(path)
        self.assertEqual(self.window.image_panel.get_settings()["output_colorspace"], "Raw (No Conversion)")

    def test_exr_data_map_keeps_float_output(self):
        path = self.make_exr("material_normal.exr")
        self.drop(path)
        settings = self.window.image_panel.get_settings()
        self.assertEqual(settings["format"], "EXR")
        self.assertEqual(settings["output_colorspace"], "Raw (No Conversion)")
        self.assertEqual(settings["bit_depth"], "16-bit Half Float")

    def test_video_selects_video_tab(self):
        self.window.tab_widget.setCurrentIndex(1)
        self.window.video_panel.video_output_mode_combo.setCurrentText("Image Sequence")
        path = self.folder / "clip.mp4"
        path.touch()
        with patch.object(self.window.video_converter, "get_media_info", return_value={}):
            self.drop(path)
        self.assertEqual(self.window.tab_widget.currentIndex(), 0)
        self.assertEqual(self.window.video_panel.get_settings()["output_mode"], "Video File")

    def test_more_stills_preserve_manual_output_settings(self):
        first = self.folder / "reference.jpg"
        second = self.folder / "other.jpg"
        for path in (first, second):
            Image.new("RGB", (16, 16)).save(path)
        self.drop(first)
        self.window.image_panel.image_format_combo.setCurrentText("TIFF")
        self.window.image_panel.output_colorspace_combo.setCurrentText("ACEScg")
        self.drop(second)
        self.assertEqual(self.window.image_panel.get_settings()["format"], "TIFF")
        self.assertEqual(self.window.image_panel.get_settings()["output_colorspace"], "ACEScg")

    def test_more_sequence_frames_preserve_manual_mode(self):
        self.drop(self.frames[0])
        self.window.image_panel.image_output_mode_combo.setCurrentText("Image Files")
        self.drop(self.frames[1])
        self.assertEqual(self.window.image_panel.get_settings()["image_output_mode"], "Image Files")

    def test_mixed_media_do_not_guess_a_workflow(self):
        still = self.folder / "reference.jpg"
        video = self.folder / "clip.mp4"
        Image.new("RGB", (16, 16)).save(still)
        video.touch()
        self.window.tab_widget.setCurrentIndex(1)
        with patch.object(self.window.video_converter, "get_media_info", return_value={}):
            self.window.drop_area.add_files([str(still), str(video)])
        self.assertEqual(self.window.tab_widget.currentIndex(), 1)

    def test_clear_allows_new_automatic_setup(self):
        self.drop(self.folder)
        self.window.image_panel.image_output_mode_combo.setCurrentText("Image Files")
        self.window.drop_area.clear_files()
        self.drop(self.frames[0])
        self.assert_sequence_mode()


if __name__ == "__main__":
    unittest.main()
