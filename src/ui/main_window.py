"""
Multi-Converter - Main Window
"""
import json
import os
import re
import shutil
import subprocess
import importlib
import platform
import stat
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, 
    QTabWidget, QStatusBar, QSplitter, QMenuBar,
    QFrame, QLabel, QPushButton, QProgressBar,
    QInputDialog, QMessageBox, QFileDialog, QApplication,
    QDialog, QDialogButtonBox, QLineEdit, QFormLayout, QScrollArea
)
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QObject
from PyQt6.QtGui import QAction, QMouseEvent

from .drop_area import DropArea
from .conversion_panel import ConversionPanel

from ..converters.video_converter import VideoConverter
from ..converters.image_converter import ImageConverter
from ..core.job_queue import JobQueue, JobType, JobStatus
from ..core.logger import get_logger, get_log_path
from ..core.color_detection import ColorSpaceDetector, DEFAULT_COLOR_DETECTION_SETTINGS

class DraggableTitleBar(QWidget):
    """Custom draggable title bar for borderless window - Wayland compatible."""
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self._parent = parent
        self._drag_pos = None
        self._is_dragging = False
        self.setFixedHeight(40)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setup_ui()
    
    def setup_ui(self):
        self.setStyleSheet("background: transparent;")
        
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 0, 8, 0)
        layout.setSpacing(0)
        
        # App title with gradient/styled text
        title = QLabel("MULTI")
        title.setStyleSheet("""
            color: #4a9eff;
            font-size: 13px;
            font-weight: 700;
            letter-spacing: 2px;
        """)
        layout.addWidget(title)
        
        title2 = QLabel("CONVERTER")
        title2.setStyleSheet("""
            color: #888;
            font-size: 13px;
            font-weight: 500;
            letter-spacing: 2px;
        """)
        layout.addWidget(title2)
        
        layout.addStretch()
        
        # Window controls - minimal style
        btn_base = """
            QPushButton {{
                background: transparent;
                border: none;
                color: #666;
                font-size: {size}px;
                min-width: 40px;
                min-height: 40px;
            }}
            QPushButton:hover {{
                color: #fff;
                background: {hover_bg};
            }}
        """
        
        min_btn = QPushButton("─")
        min_btn.setStyleSheet(btn_base.format(size=12, hover_bg="rgba(255,255,255,0.1)"))
        min_btn.clicked.connect(self._parent.showMinimized)
        layout.addWidget(min_btn)
        
        self.max_btn = QPushButton("□")
        self.max_btn.setStyleSheet(btn_base.format(size=11, hover_bg="rgba(255,255,255,0.1)"))
        self.max_btn.clicked.connect(self._toggle_max)
        layout.addWidget(self.max_btn)
        
        close_btn = QPushButton("×")
        close_btn.setStyleSheet(btn_base.format(size=18, hover_bg="#e81123"))
        close_btn.clicked.connect(self._parent.close)
        layout.addWidget(close_btn)
    
    def _toggle_max(self):
        if self._parent.isMaximized():
            self._parent.showNormal()
            self.max_btn.setText("□")
        else:
            self._parent.showMaximized()
            self.max_btn.setText("❐")
    
    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            self._is_dragging = True
            self._drag_pos = event.globalPosition().toPoint() - self._parent.frameGeometry().topLeft()
            # For Wayland: start interactive move if available
            if hasattr(self._parent.windowHandle(), 'startSystemMove'):
                self._parent.windowHandle().startSystemMove()
                self._is_dragging = False
        super().mousePressEvent(event)
    
    def mouseMoveEvent(self, event: QMouseEvent):
        # Fallback for X11/XWayland
        if self._is_dragging and self._drag_pos is not None:
            if event.buttons() & Qt.MouseButton.LeftButton:
                new_pos = event.globalPosition().toPoint() - self._drag_pos
                self._parent.move(new_pos)
        super().mouseMoveEvent(event)
    
    def mouseReleaseEvent(self, event: QMouseEvent):
        self._is_dragging = False
        self._drag_pos = None
        super().mouseReleaseEvent(event)
    
    def mouseDoubleClickEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            self._toggle_max()
        super().mouseDoubleClickEvent(event)


class ConversionSignals(QObject):
    """Signals for thread-safe UI updates."""
    progress_updated = pyqtSignal(float, str)
    job_completed = pyqtSignal(str, bool, str)  # filename, success, message
    queue_completed = pyqtSignal()


class MainWindow(QMainWindow):
    """Main application window."""
    
    # Presets directory
    PRESETS_DIR = Path.home() / ".config" / "multi-converter" / "presets"
    SETTINGS_FILE = Path.home() / ".config" / "multi-converter" / "settings.json"
    IMAGE_EXTENSIONS = {".exr", ".jpg", ".jpeg", ".png", ".tiff", ".tif"}
    VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".webm"}
    
    def __init__(self):
        super().__init__()
        
        # Make window borderless
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        
        self.setWindowTitle("Multi-Converter")
        self.setMinimumSize(1100, 750)
        self.resize(1300, 1190)
        
        # Apply modern stylesheet
        self._apply_modern_style()
        
        # Conversion timing
        self._conversion_start_time = None
        self._failed_jobs = []
        self._logger = get_logger(__name__)
        self._detector = ColorSpaceDetector()
        self.app_settings = self._load_settings()
        self._media_probe_cache = {}
        
        # Ensure presets directory exists
        self.PRESETS_DIR.mkdir(parents=True, exist_ok=True)
        
        # Initialize everything
        self._init_converters()
    
    def _apply_modern_style(self):
        """Apply modern flat design stylesheet."""
        self.setStyleSheet("""
            QMainWindow, QWidget {
                background-color: #141414;
                color: #e0e0e0;
                font-family: 'Segoe UI', 'SF Pro Display', -apple-system, sans-serif;
            }
            
            QFrame {
                background-color: transparent;
                border: none;
                border-radius: 12px;
            }
            
            QTabWidget::pane {
                border: none;
                background: transparent;
                border-radius: 12px;
            }
            
            QTabBar::tab {
                background: #1e1e1e;
                color: #666;
                padding: 12px 28px;
                margin-right: 4px;
                border: none;
                border-radius: 8px;
                font-weight: 500;
                font-size: 13px;
            }
            
            QTabBar::tab:selected {
                color: #fff;
                background: #2a2a2a;
            }
            
            QTabBar::tab:hover:!selected {
                color: #aaa;
                background: #252525;
            }
            
            QLabel {
                color: #ccc;
            }
            
            QProgressBar {
                background: #2a2a2a;
                border: none;
                border-radius: 3px;
                height: 6px;
                text-align: center;
            }
            
            QProgressBar::chunk {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #4a9eff, stop:1 #10b981);
                border-radius: 3px;
            }
            
            QScrollArea {
                border: none;
                background: transparent;
            }
            
            QScrollBar:vertical {
                background: transparent;
                width: 8px;
                margin: 0;
            }
            
            QScrollBar::handle:vertical {
                background: #404040;
                border-radius: 4px;
                min-height: 40px;
            }
            
            QScrollBar::handle:vertical:hover {
                background: #505050;
            }
            
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0;
            }
            
            QStatusBar {
                background: #1a1a1a;
                color: #666;
                border-top: 1px solid #252525;
                font-size: 12px;
            }
            
            QMenuBar {
                background: transparent;
                color: #888;
                border: none;
                padding: 4px 8px;
            }
            
            QMenuBar::item {
                padding: 6px 12px;
                border-radius: 4px;
            }
            
            QMenuBar::item:selected {
                background: #2a2a2a;
                color: #fff;
            }
            
            QMenu {
                background: #1e1e1e;
                border: 1px solid #333;
                border-radius: 8px;
                padding: 8px;
            }
            
            QMenu::item {
                padding: 8px 24px;
                border-radius: 4px;
            }
            
            QMenu::item:selected {
                background: #2a2a2a;
            }
        """)
    
    def _init_converters(self):
        """Initialize converters and job queue."""
        # Initialize converters and job queue
        self.video_converter = VideoConverter()
        self.image_converter = ImageConverter()
        self.job_queue = JobQueue(max_workers=2)
        self.job_queue.set_video_converter(self.video_converter)
        self.job_queue.set_image_converter(self.image_converter)
        
        # Signals for thread-safe updates
        self.signals = ConversionSignals()
        self.signals.progress_updated.connect(self._on_progress_updated)
        self.signals.job_completed.connect(self._on_job_completed)
        self.signals.queue_completed.connect(self._on_queue_completed)
        
        # Set up job queue callbacks
        self.job_queue.on_job_progress(self._emit_progress)
        self.job_queue.on_job_completed(lambda job: self._emit_job_complete(job, True))
        self.job_queue.on_job_failed(lambda job: self._emit_job_complete(job, False))
        self.job_queue.on_queue_completed(lambda: self.signals.queue_completed.emit())
        
        self.setup_ui()
        self.setup_menubar()
        self.setup_statusbar()
        
        # Connect Add Files button from drop area
        self.drop_area.add_files_btn.clicked.connect(self.open_files)
        self.drop_area.set_colorspace_detector(self._detect_colorspace_for_file)
        self.drop_area.files_changed.connect(self._on_input_files_changed)
        self.tab_widget.currentChanged.connect(self._on_tab_changed)
        self.video_panel.video_output_mode_combo.currentTextChanged.connect(self._refresh_video_sequence_frame_defaults)
        self.video_panel.fps_combo.currentTextChanged.connect(self._refresh_video_sequence_frame_defaults)
        self.video_panel.sequence_range_mode_combo.currentTextChanged.connect(self._refresh_video_sequence_frame_defaults)
        self.video_panel.sequence_start_time_spin.valueChanged.connect(self._refresh_video_sequence_frame_defaults)
        self.video_panel.sequence_end_time_spin.valueChanged.connect(self._refresh_video_sequence_frame_defaults)
        self.video_panel.sequence_start_frame_spin.valueChanged.connect(self._refresh_video_sequence_frame_defaults)
        self._apply_tool_paths_from_settings()
        self._refresh_video_sequence_frame_defaults()
    
    def setup_ui(self):
        """Set up the main UI layout."""
        # Central widget
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        
        # Outer layout to include title bar
        outer_layout = QVBoxLayout(central_widget)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)
        
        # Custom title bar
        self.title_bar = self._create_title_bar()
        outer_layout.addWidget(self.title_bar)

        # Custom in-content menu bar (flipped below MULTICONVER title bar)
        self.top_menu_bar = QMenuBar()
        self.top_menu_bar.setNativeMenuBar(False)
        self.top_menu_bar.setStyleSheet("""
            QMenuBar {
                background: transparent;
                color: #888;
                border: none;
                padding: 2px 10px 8px 10px;
            }
            QMenuBar::item {
                padding: 6px 12px;
                border-radius: 4px;
            }
            QMenuBar::item:selected {
                background: #2a2a2a;
                color: #fff;
            }
        """)
        outer_layout.addWidget(self.top_menu_bar)
        
        # Content area
        content_widget = QWidget()
        main_layout = QHBoxLayout(content_widget)
        main_layout.setContentsMargins(10, 10, 10, 10)
        main_layout.setSpacing(10)
        
        outer_layout.addWidget(content_widget, 1)
        
        # Left panel - Drop area and file list
        left_panel = QFrame()
        left_panel.setFrameStyle(QFrame.Shape.StyledPanel)
        left_panel.setMinimumWidth(400)
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 0, 0)
        
        # Drop area
        self.drop_area = DropArea()
        left_layout.addWidget(self.drop_area)
        
        # Right panel - Conversion options
        right_panel = QFrame()
        right_panel.setFrameStyle(QFrame.Shape.StyledPanel)
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(0, 0, 0, 0)
        
        # Tab widget for Video/Image conversion
        self.tab_widget = QTabWidget()
        
        # Video conversion panel
        self.video_panel = ConversionPanel(mode="video")
        self.tab_widget.addTab(self.video_panel, "Video")
        
        # Image conversion panel
        self.image_panel = ConversionPanel(mode="image")
        self.tab_widget.addTab(self.image_panel, "Image")
        
        right_layout.addWidget(self.tab_widget)
        
        # Convert button and progress
        bottom_frame = QFrame()
        bottom_frame.setStyleSheet("QFrame { border: none; background: transparent; }")
        bottom_layout = QVBoxLayout(bottom_frame)
        bottom_layout.setSpacing(12)
        
        # Button row with Convert and Stop
        button_row = QHBoxLayout()
        button_row.setSpacing(10)
        
        self.convert_btn = QPushButton("Convert")
        self.convert_btn.setMinimumHeight(48)
        self.convert_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.convert_btn.setStyleSheet("""
            QPushButton {
                background: #4a9eff;
                color: white;
                font-size: 15px;
                font-weight: 600;
                border: none;
                border-radius: 8px;
                padding: 0 32px;
            }
            QPushButton:hover {
                background: #5aabff;
            }
            QPushButton:pressed {
                background: #3a8eef;
            }
            QPushButton:disabled {
                background: #404040;
                color: #666;
            }
        """)
        self.convert_btn.clicked.connect(self.start_conversion)
        button_row.addWidget(self.convert_btn, 3)
        
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setMinimumHeight(48)
        self.stop_btn.setEnabled(False)
        self.stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_btn.setStyleSheet("""
            QPushButton {
                background: #e84855;
                color: white;
                font-size: 15px;
                font-weight: 600;
                border: none;
                border-radius: 8px;
                padding: 0 24px;
            }
            QPushButton:hover {
                background: #f05965;
            }
            QPushButton:pressed {
                background: #d83845;
            }
            QPushButton:disabled {
                background: #404040;
                color: #666;
            }
        """)
        self.stop_btn.clicked.connect(self.stop_conversion)
        button_row.addWidget(self.stop_btn, 1)
        
        bottom_layout.addLayout(button_row)
        
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(6)
        bottom_layout.addWidget(self.progress_bar)
        
        # Done label (shows elapsed time after completion)
        self.done_label = QLabel("")
        self.done_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.done_label.setStyleSheet("color: #4ade80; font-size: 13px; font-weight: 500;")
        self.done_label.setVisible(False)
        bottom_layout.addWidget(self.done_label)
        
        # Save preset button
        self.save_preset_btn = QPushButton("Save as Preset")
        self.save_preset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_preset_btn.setStyleSheet("""
            QPushButton {
                background: transparent;
                color: #888;
                padding: 10px;
                border: 1px solid #404040;
                border-radius: 6px;
                font-size: 13px;
            }
            QPushButton:hover {
                background: #333;
                color: #ccc;
                border-color: #505050;
            }
        """)
        self.save_preset_btn.clicked.connect(self.save_preset)
        bottom_layout.addWidget(self.save_preset_btn)
        
        right_layout.addWidget(bottom_frame)
        
        # Splitter for resizable panels
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(left_panel)
        splitter.addWidget(right_panel)
        splitter.setSizes([500, 700])
        
        main_layout.addWidget(splitter)
    
    def setup_menubar(self):
        """Set up the menu bar."""
        self.menuBar().hide()
        menubar = self.top_menu_bar
        menubar.clear()
        
        # File menu
        file_menu = menubar.addMenu("File")
        
        open_action = QAction("Open Files...", self)
        open_action.setShortcut("Ctrl+O")
        open_action.triggered.connect(self.open_files)
        file_menu.addAction(open_action)
        
        open_folder_action = QAction("Open Folder...", self)
        open_folder_action.setShortcut("Ctrl+Shift+O")
        open_folder_action.triggered.connect(self.open_folder)
        file_menu.addAction(open_folder_action)
        
        file_menu.addSeparator()
        
        exit_action = QAction("Exit", self)
        exit_action.setShortcut("Ctrl+Q")
        exit_action.triggered.connect(self.close)
        file_menu.addAction(exit_action)
        
        # Edit menu
        edit_menu = menubar.addMenu("Edit")
        
        clear_action = QAction("Clear All", self)
        clear_action.triggered.connect(self.clear_files)
        edit_menu.addAction(clear_action)

        settings_action = QAction("Settings...", self)
        settings_action.triggered.connect(self.open_settings)
        edit_menu.addAction(settings_action)
        
        # Presets menu - will be populated by _refresh_presets_menu
        presets_menu = menubar.addMenu("Presets")
        self._refresh_presets_menu()
        
        # Help menu
        help_menu = menubar.addMenu("Help")
        
        about_action = QAction("About", self)
        about_action.triggered.connect(self.show_about)
        help_menu.addAction(about_action)
    
    def setup_statusbar(self):
        """Set up the status bar."""
        self.statusbar = QStatusBar()
        self.setStatusBar(self.statusbar)
        self.statusbar.showMessage("Ready - Drop files to convert")
    
    def open_files(self):
        """Open file dialog to select files."""
        from PyQt6.QtWidgets import QFileDialog
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Files",
            "",
            "All Supported Files (*.mp4 *.mov *.avi *.mkv *.webm *.exr *.jpg *.jpeg *.png *.tiff *.tif);;Video Files (*.mp4 *.mov *.avi *.mkv *.webm);;Image Files (*.exr *.jpg *.jpeg *.png *.tiff *.tif);;All Files (*)"
        )
        if files:
            self.drop_area.add_files(files)
            self.statusbar.showMessage(f"Added {len(files)} file(s)")
    
    def open_folder(self):
        """Open folder dialog."""
        from PyQt6.QtWidgets import QFileDialog
        folder = QFileDialog.getExistingDirectory(self, "Select Folder")
        if folder:
            import os
            files = []
            extensions = ('.mp4', '.mov', '.avi', '.mkv', '.webm', '.exr', '.jpg', '.jpeg', '.png', '.tiff', '.tif')
            for f in os.listdir(folder):
                if f.lower().endswith(extensions):
                    files.append(os.path.join(folder, f))
            if files:
                self.drop_area.add_files(files)
                self.statusbar.showMessage(f"Added {len(files)} file(s) from folder")
    
    def clear_files(self):
        """Clear all files from the list."""
        self.drop_area.clear_files()
        self.statusbar.showMessage("Cleared all files")
    
    def stop_conversion(self):
        """Stop the conversion process."""
        self.job_queue.stop()
        self.stop_btn.setEnabled(False)
        self.convert_btn.setEnabled(True)
        self.convert_btn.setText("Convert")
        self.progress_bar.setVisible(False)
        self.statusbar.showMessage("Conversion stopped by user")

    def _set_conversion_idle(self, message: str):
        """Return conversion UI controls to idle state with a status message."""
        self.stop_btn.setEnabled(False)
        self.convert_btn.setEnabled(True)
        self.convert_btn.setText("Convert")
        self.progress_bar.setVisible(False)
        self.done_label.setVisible(False)
        self.statusbar.showMessage(message)

    def _group_image_sequences(self, files: list) -> list:
        """Group input image files into sequence batches."""
        groups = {}
        for file_path in files:
            path = Path(file_path)
            if path.suffix.lower() not in self.IMAGE_EXTENSIONS:
                continue

            match = re.match(r"^(.*?)(\d+)$", path.stem)
            if match:
                prefix, digits = match.groups()
                key = (str(path.parent), prefix, path.suffix.lower(), len(digits))
            else:
                key = (str(path.parent), path.stem, path.suffix.lower(), None)

            groups.setdefault(key, set()).add(str(path))

        sequence_groups = []
        for (folder, prefix, ext, padding), grouped_paths in groups.items():
            resolved_paths = set(grouped_paths)

            # If only one numbered frame was selected, auto-pick matching siblings.
            if padding is not None and len(grouped_paths) == 1:
                pattern = re.compile(rf"^{re.escape(prefix)}(\d{{{padding}}}){re.escape(ext)}$", re.IGNORECASE)
                try:
                    for filename in os.listdir(folder):
                        if pattern.match(filename):
                            resolved_paths.add(str(Path(folder) / filename))
                except Exception:
                    pass

            ordered_paths = sorted(
                resolved_paths,
                key=lambda p: (
                    re.sub(r"\d+$", "", Path(p).stem).lower(),
                    int(re.search(r"(\d+)$", Path(p).stem).group(1)) if re.search(r"(\d+)$", Path(p).stem) else Path(p).stem.lower(),
                ),
            )

            if not ordered_paths:
                continue

            sequence_name = prefix.rstrip("._-") if padding is not None else Path(ordered_paths[0]).stem
            if not sequence_name:
                sequence_name = Path(ordered_paths[0]).stem

            sequence_groups.append({"name": sequence_name, "files": ordered_paths})

        sequence_groups.sort(key=lambda g: g["files"][0].lower())
        return sequence_groups

    def _on_input_files_changed(self, _files: list):
        """Refresh frame-number defaults when the input selection changes."""
        self._refresh_video_sequence_frame_defaults()

    def _on_tab_changed(self, _index: int):
        """Refresh frame-number defaults when switching tabs."""
        self._refresh_video_sequence_frame_defaults()

    @staticmethod
    def _parse_ffprobe_rate(rate_value: str) -> float:
        """Parse ffprobe fps rate values such as '24000/1001' or '24'."""
        if not rate_value:
            return 0.0
        try:
            if "/" in rate_value:
                num_str, den_str = rate_value.split("/", 1)
                num = float(num_str)
                den = float(den_str)
                if den == 0:
                    return 0.0
                return num / den
            return float(rate_value)
        except Exception:
            return 0.0

    def _get_first_input_video(self) -> str | None:
        """Return the first selected video file path, if any."""
        for file_path in self.drop_area.get_files():
            if Path(file_path).suffix.lower() in self.VIDEO_EXTENSIONS:
                return file_path
        return None

    def _get_cached_media_info(self, input_path: str) -> dict:
        """Fetch media info with a simple per-session cache."""
        if input_path in self._media_probe_cache:
            return self._media_probe_cache[input_path]
        info = self.video_converter.get_media_info(input_path)
        self._media_probe_cache[input_path] = info
        return info

    @staticmethod
    def _extract_video_stream(media_info: dict) -> dict:
        """Get the first video stream from ffprobe output."""
        streams = media_info.get("streams", [])
        for stream in streams:
            if stream.get("codec_type") == "video":
                return stream
        return {}

    def _get_clip_duration_seconds(self, media_info: dict) -> float:
        """Get clip duration in seconds from ffprobe output."""
        try:
            duration = float(media_info.get("format", {}).get("duration", 0) or 0)
            if duration > 0:
                return duration
        except Exception:
            pass

        stream = self._extract_video_stream(media_info)
        try:
            duration = float(stream.get("duration", 0) or 0)
            if duration > 0:
                return duration
        except Exception:
            pass
        return 0.0

    def _get_effective_output_fps(self, media_info: dict) -> float:
        """Resolve fps from panel setting, falling back to source fps."""
        selected_fps = self.video_panel.fps_combo.currentText()
        if selected_fps != "Original":
            try:
                fps_value = float(selected_fps)
                if fps_value > 0:
                    return fps_value
            except Exception:
                pass

        stream = self._extract_video_stream(media_info)
        fps_value = self._parse_ffprobe_rate(stream.get("avg_frame_rate", ""))
        if fps_value <= 0:
            fps_value = self._parse_ffprobe_rate(stream.get("r_frame_rate", ""))
        if fps_value <= 0:
            fps_value = 24.0
        return fps_value

    def _refresh_video_sequence_frame_defaults(self, *_):
        """Keep sequence frame numbering aligned to clip length and fps."""
        if not hasattr(self, "video_panel"):
            return
        if self.video_panel.video_output_mode_combo.currentText() != "Image Sequence":
            return

        start_frame = max(1, self.video_panel.sequence_start_frame_spin.value())
        if start_frame != self.video_panel.sequence_start_frame_spin.value():
            self.video_panel.sequence_start_frame_spin.blockSignals(True)
            self.video_panel.sequence_start_frame_spin.setValue(start_frame)
            self.video_panel.sequence_start_frame_spin.blockSignals(False)

        first_video = self._get_first_input_video()
        if not first_video:
            self.video_panel.sequence_end_frame_spin.setValue(start_frame)
            return

        media_info = self._get_cached_media_info(first_video)
        if media_info.get("error"):
            self.video_panel.sequence_end_frame_spin.setValue(start_frame)
            return

        duration = self._get_clip_duration_seconds(media_info)
        if duration <= 0:
            self.video_panel.sequence_end_frame_spin.setValue(start_frame)
            return

        clip_duration = duration
        if self.video_panel.sequence_range_mode_combo.currentText() == "Time Range (seconds)":
            start_time = self.video_panel.sequence_start_time_spin.value()
            end_time = self.video_panel.sequence_end_time_spin.value()
            if end_time <= start_time:
                clip_duration = 0.0
            else:
                max_available = max(0.0, duration - max(0.0, start_time))
                clip_duration = min(end_time - start_time, max_available)

        fps_value = self._get_effective_output_fps(media_info)
        frame_count = max(1, int(round(max(0.0, clip_duration) * fps_value)))
        end_frame = start_frame + frame_count - 1
        end_frame = min(end_frame, self.video_panel.sequence_end_frame_spin.maximum())

        self.video_panel.sequence_end_frame_spin.blockSignals(True)
        self.video_panel.sequence_end_frame_spin.setValue(end_frame)
        self.video_panel.sequence_end_frame_spin.blockSignals(False)
    
    def start_conversion(self):
        """Start the conversion process."""
        files = self.drop_area.get_files()
        if not files:
            self.statusbar.showMessage("No files to convert")
            return
        
        self._conversion_start_time = time.time()
        self._failed_jobs = []
        self._logger.info("Starting conversion of %s file(s)", len(files))
        self.done_label.setVisible(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        self.convert_btn.setEnabled(False)
        self.convert_btn.setText("Converting...")
        self.stop_btn.setEnabled(True)
        self.statusbar.showMessage("Converting...")
        
        # Get settings from active tab
        current_tab = self.tab_widget.currentIndex()
        tool_paths = self.app_settings.get("tool_paths", {})
        if current_tab == 0:
            settings = self.video_panel.get_settings()
            job_type = JobType.VIDEO
        else:
            settings = self.image_panel.get_settings()
            settings["color_detection"] = self.app_settings.get("color_detection", {})
            settings["colorspace_overrides"] = self.drop_area.get_colorspace_overrides()
            if not settings.get("oiio_python_path"):
                settings["oiio_python_path"] = tool_paths.get("oiio_python_path", "")
            if settings.get("ocio_config") != "Custom..." and tool_paths.get("ocio_config_path"):
                settings["ocio_config"] = "Custom..."
                settings["ocio_config_path"] = tool_paths.get("ocio_config_path", "")
            settings["ffmpeg_path"] = tool_paths.get("ffmpeg_path") or self.video_converter.ffmpeg_path
            job_type = JobType.IMAGE
        
        # Clear previous jobs and add new ones
        self.job_queue.clear_all()
        if (
            current_tab == 1
            and settings.get("image_output_mode") == "Video (Sequence -> MP4)"
        ):
            sequence_groups = self._group_image_sequences(files)
            if not sequence_groups:
                self._set_conversion_idle("No image sequences found in selection")
                return

            for group in sequence_groups:
                group_settings = settings.copy()
                group_settings["sequence_files"] = group["files"]
                group_settings["sequence_name"] = group["name"]
                self.job_queue.add_job(group["files"][0], job_type, group_settings)

            target_count = len(sequence_groups)
            target_label = "sequence(s)"
        else:
            self.job_queue.add_jobs(files, job_type, settings)
            target_count = len(files)
            target_label = "file(s)"
        
        # Start processing
        self.job_queue.start()
        self.statusbar.showMessage(f"Converting {target_count} {target_label}...")
    
    def _emit_progress(self, job):
        """Emit progress signal (called from worker thread)."""
        overall = self.job_queue.get_overall_progress()
        self.signals.progress_updated.emit(overall, job.status_message)
    
    def _emit_job_complete(self, job, success):
        """Emit job complete signal (called from worker thread)."""
        import os
        filename = os.path.basename(job.input_path)
        message = job.status_message if success else (job.error or "Unknown error")
        self.signals.job_completed.emit(filename, success, message)
    
    def _on_progress_updated(self, progress, message):
        """Handle progress update (main thread)."""
        self.progress_bar.setValue(int(progress))
        self.statusbar.showMessage(message)
    
    def _on_job_completed(self, filename, success, message):
        """Handle job completion (main thread)."""
        if success:
            self.statusbar.showMessage(f"✓ Completed: {filename}")
        else:
            self._failed_jobs.append((filename, message))
            self.statusbar.showMessage(f"✗ Failed: {filename} - {message}")
    
    def _on_queue_completed(self):
        """Handle queue completion (main thread)."""
        self.progress_bar.setValue(100)
        self.convert_btn.setEnabled(True)
        self.convert_btn.setText("Convert")
        self.stop_btn.setEnabled(False)
        
        # Calculate elapsed time
        if self._conversion_start_time:
            elapsed = time.time() - self._conversion_start_time
            elapsed_str = self._format_elapsed_time(elapsed)
            self.done_label.setText(f"✓ Done: {elapsed_str}")
            self.done_label.setVisible(True)
        
        stats = self.job_queue.get_stats()
        self._logger.info(
            "Queue completed: %s completed, %s failed",
            stats.completed_jobs,
            stats.failed_jobs,
        )
        self.statusbar.showMessage(
            f"Done! {stats.completed_jobs} completed, {stats.failed_jobs} failed"
        )

        if self._failed_jobs:
            log_path = get_log_path()
            error_lines = "\n".join(
                f"• {name}: {msg}" for name, msg in self._failed_jobs[:5]
            )
            more = "" if len(self._failed_jobs) <= 5 else f"\n...and {len(self._failed_jobs) - 5} more"
            QMessageBox.warning(
                self,
                "Conversion Errors",
                "Some files failed to convert:\n\n"
                f"{error_lines}{more}\n\n"
                f"See the log for details:\n{log_path}"
            )
    
    def _format_elapsed_time(self, seconds: float) -> str:
        """Format elapsed time into human-readable string."""
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)
        
        if hours > 0:
            return f"{hours}h {minutes}m {secs}s"
        elif minutes > 0:
            return f"{minutes}m {secs}s"
        else:
            return f"{secs}s"

    def _load_settings(self) -> dict:
        """Load application settings from disk."""
        defaults = {
            "color_detection": DEFAULT_COLOR_DETECTION_SETTINGS,
            "tool_paths": {
                "ffmpeg_path": "",
                "ffprobe_path": "",
                "ocio_config_path": "",
                "oiio_python_path": "",
            },
        }
        try:
            if self.SETTINGS_FILE.exists():
                with open(self.SETTINGS_FILE, "r") as f:
                    data = json.load(f)
                defaults.update(data)
                defaults["color_detection"] = {
                    **DEFAULT_COLOR_DETECTION_SETTINGS,
                    **data.get("color_detection", {}),
                }
                defaults["tool_paths"] = {
                    **defaults["tool_paths"],
                    **data.get("tool_paths", {}),
                }
        except Exception as e:
            self._logger.error("Failed to load settings: %s", e)
        return defaults

    def _save_settings(self):
        """Save application settings to disk."""
        try:
            self.SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
            with open(self.SETTINGS_FILE, "w") as f:
                json.dump(self.app_settings, f, indent=2)
        except Exception as e:
            self._logger.error("Failed to save settings: %s", e)

    def _apply_tool_paths_from_settings(self):
        """Apply configured FFmpeg/OCIO/OIIO paths to converter instances."""
        tool_paths = self.app_settings.get("tool_paths", {})
        self._media_probe_cache.clear()

        ffmpeg_path = tool_paths.get("ffmpeg_path", "").strip()
        ffprobe_path = tool_paths.get("ffprobe_path", "").strip()
        self.video_converter.ffmpeg_path = ffmpeg_path or "ffmpeg"
        self.image_converter.ffmpeg_path = ffmpeg_path or "ffmpeg"

        if ffprobe_path:
            self.video_converter.ffprobe_path = ffprobe_path
        elif ffmpeg_path:
            ffmpeg_candidate = Path(ffmpeg_path)
            sibling_name = "ffprobe.exe" if ffmpeg_candidate.name.lower().endswith(".exe") else "ffprobe"
            sibling = ffmpeg_candidate.with_name(sibling_name)
            self.video_converter.ffprobe_path = str(sibling) if sibling.exists() else "ffprobe"
        else:
            self.video_converter.ffprobe_path = "ffprobe"

        ocio_config_path = tool_paths.get("ocio_config_path", "").strip()
        if ocio_config_path and Path(ocio_config_path).exists():
            os.environ["OCIO"] = ocio_config_path
            self.image_converter._init_ocio()

        self._refresh_video_sequence_frame_defaults()

    def _detect_colorspace_for_file(self, path: str):
        """Detect colorspace for a file for list indicator."""
        ext = Path(path).suffix.lower()
        is_video = ext in [".mp4", ".mov", ".avi", ".mkv", ".webm"]
        result = self._detector.detect(path, settings=self.app_settings, is_video=is_video)
        color = self._detector.get_colorspace_color(result.colorspace)
        return result.colorspace, color

    def open_settings(self):
        """Open the settings dialog."""
        dialog = SettingsDialog(
            color_settings=self.app_settings.get("color_detection", {}),
            tool_paths=self.app_settings.get("tool_paths", {}),
            parent=self,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            updated = dialog.get_settings()
            self.app_settings["color_detection"] = updated.get("color_detection", {})
            self.app_settings["tool_paths"] = updated.get("tool_paths", {})
            self._apply_tool_paths_from_settings()
            self._save_settings()
            self.drop_area.refresh_colorspace_indicators()
            self.statusbar.showMessage("Settings saved")
    
    def show_about(self):
        """Show about dialog."""
        QMessageBox.about(
            self,
            "About Multi-Converter",
            "Multi-Converter v0.1.0\n\n"
            "A modern video and image conversion tool.\n\n"
            "Features:\n"
            "• Video: MP4, WebM, H.264/H.265/VP9/AV1\n"
            "• Image: EXR, JPG, TIFF with ACES support\n"
            "• Color management via OpenColorIO"
        )
    
    def _create_title_bar(self) -> QWidget:
        """Create custom draggable title bar for borderless window."""
        return DraggableTitleBar(self)
    
    def save_preset(self):
        """Save current settings as a preset."""
        current_tab = self.tab_widget.currentIndex()
        preset_type = "video" if current_tab == 0 else "image"
        
        name, ok = QInputDialog.getText(
            self, "Save Preset", 
            f"Enter preset name for {preset_type} settings:"
        )
        
        if ok and name:
            # Get current settings
            if current_tab == 0:
                settings = self.video_panel.get_settings()
            else:
                settings = self.image_panel.get_settings()
            
            # Remove output path from preset (user-specific)
            settings.pop("output_path", None)
            
            preset_data = {
                "name": name,
                "type": preset_type,
                "settings": settings
            }
            
            # Save to file
            preset_file = self.PRESETS_DIR / f"{preset_type}_{name.lower().replace(' ', '_')}.json"
            with open(preset_file, 'w') as f:
                json.dump(preset_data, f, indent=2)
            
            self.statusbar.showMessage(f"Preset '{name}' saved!")
            
            # Refresh presets menu
            self._refresh_presets_menu()
    
    def load_preset(self, preset_file: Path):
        """Load a preset from file."""
        try:
            with open(preset_file, 'r') as f:
                preset_data = json.load(f)
            
            preset_type = preset_data.get("type", "video")
            settings = preset_data.get("settings", {})
            
            if preset_type == "video":
                self.tab_widget.setCurrentIndex(0)
                self._apply_video_settings(settings)
            else:
                self.tab_widget.setCurrentIndex(1)
                self._apply_image_settings(settings)
            
            self.statusbar.showMessage(f"Loaded preset: {preset_data.get('name', 'Unknown')}")
        except Exception as e:
            self.statusbar.showMessage(f"Failed to load preset: {e}")
    
    def _apply_video_settings(self, settings: dict):
        """Apply video settings from a preset."""
        panel = self.video_panel
        if "output_mode" in settings:
            panel.video_output_mode_combo.setCurrentText(settings["output_mode"])
        if "container" in settings:
            panel.container_combo.setCurrentText(settings["container"])
        if "codec" in settings:
            panel.codec_combo.setCurrentText(settings["codec"])
        if "audio_codec" in settings:
            panel.audio_codec_combo.setCurrentText(settings["audio_codec"])
        if "quality_mode" in settings:
            panel.quality_mode_combo.setCurrentText(settings["quality_mode"])
        if "crf" in settings:
            panel.crf_slider.setValue(settings["crf"])
        if "bitrate" in settings:
            panel.bitrate_spin.setValue(settings["bitrate"])
        if "preset" in settings:
            panel.preset_combo.setCurrentText(settings["preset"])
        if "resolution" in settings:
            panel.resolution_combo.setCurrentText(settings["resolution"])
        if "fps" in settings:
            panel.fps_combo.setCurrentText(settings["fps"])
        if "hw_accel" in settings:
            panel.hw_accel_combo.setCurrentText(settings["hw_accel"])
        if "sequence_format" in settings:
            panel.sequence_format_combo.setCurrentText(settings["sequence_format"])
        if "sequence_colorspace" in settings:
            panel.sequence_colorspace_combo.setCurrentText(settings["sequence_colorspace"])
        if "sequence_range_mode" in settings:
            panel.sequence_range_mode_combo.setCurrentText(settings["sequence_range_mode"])
        if "sequence_start_frame" in settings:
            panel.sequence_start_frame_spin.setValue(int(settings["sequence_start_frame"]))
        if "sequence_end_frame" in settings:
            panel.sequence_end_frame_spin.setValue(int(settings["sequence_end_frame"]))
        if "sequence_start_time" in settings:
            panel.sequence_start_time_spin.setValue(float(settings["sequence_start_time"]))
        if "sequence_end_time" in settings:
            panel.sequence_end_time_spin.setValue(float(settings["sequence_end_time"]))
        if "sequence_start_number" in settings and "sequence_start_frame" not in settings:
            panel.sequence_start_frame_spin.setValue(int(settings["sequence_start_number"]))
        if "suffix" in settings:
            panel.suffix_edit.setText(settings["suffix"])
        self._refresh_video_sequence_frame_defaults()
    
    def _apply_image_settings(self, settings: dict):
        """Apply image settings from a preset."""
        panel = self.image_panel
        if "image_output_mode" in settings and hasattr(panel, "image_output_mode_combo"):
            panel.image_output_mode_combo.setCurrentText(settings["image_output_mode"])
        if "format" in settings:
            panel.image_format_combo.setCurrentText(settings["format"])
        if "bit_depth" in settings:
            panel.bit_depth_combo.setCurrentText(settings["bit_depth"])
        if "compression" in settings:
            panel.compression_combo.setCurrentText(settings["compression"])
        if "input_colorspace" in settings:
            panel.input_colorspace_combo.setCurrentText(settings["input_colorspace"])
        if "output_colorspace" in settings:
            panel.output_colorspace_combo.setCurrentText(settings["output_colorspace"])
        if "ocio_config" in settings:
            panel.ocio_config_combo.setCurrentText(settings["ocio_config"])
        if "ocio_config_path" in settings and hasattr(panel, "ocio_config_path"):
            panel.ocio_config_path.setText(settings["ocio_config_path"])
            if settings.get("ocio_config_path"):
                panel.ocio_config_combo.setCurrentText("Custom...")
        if "oiio_python_path" in settings and hasattr(panel, "oiio_python_path"):
            panel.oiio_python_path.setText(settings["oiio_python_path"])
        if "sequence_video_fps" in settings and hasattr(panel, "sequence_video_fps_combo"):
            panel.sequence_video_fps_combo.setCurrentText(str(settings["sequence_video_fps"]))
        if "sequence_video_codec" in settings and hasattr(panel, "sequence_video_codec_combo"):
            panel.sequence_video_codec_combo.setCurrentText(settings["sequence_video_codec"])
        if "sequence_video_preset" in settings and hasattr(panel, "sequence_video_preset_combo"):
            panel.sequence_video_preset_combo.setCurrentText(settings["sequence_video_preset"])
        if "sequence_video_crf" in settings and hasattr(panel, "sequence_video_crf_slider"):
            panel.sequence_video_crf_slider.setValue(int(settings["sequence_video_crf"]))
        if "png_hdr_tagging" in settings and hasattr(panel, "png_hdr_check"):
            panel.png_hdr_check.setChecked(bool(settings["png_hdr_tagging"]))
        if "png_hdr_preset" in settings and hasattr(panel, "png_hdr_preset_combo"):
            panel.png_hdr_preset_combo.setCurrentText(settings["png_hdr_preset"])
        if "png_strip_conflicts" in settings and hasattr(panel, "png_strip_conflicts_check"):
            panel.png_strip_conflicts_check.setChecked(bool(settings["png_strip_conflicts"]))
    
    def _refresh_presets_menu(self):
        """Refresh the presets menu with saved presets."""
        # Find presets menu
        menubar = self.top_menu_bar if hasattr(self, "top_menu_bar") else self.menuBar()
        for action in menubar.actions():
            if action.text() == "Presets":
                presets_menu = action.menu()
                presets_menu.clear()
                
                # Built-in presets
                video_menu = presets_menu.addMenu("Video")
                self._add_builtin_video_presets(video_menu)
                
                image_menu = presets_menu.addMenu("Image")
                self._add_builtin_image_presets(image_menu)
                
                presets_menu.addSeparator()
                
                # User presets
                user_menu = presets_menu.addMenu("My Presets")
                self._load_user_presets(user_menu)
                break
    
    def _add_builtin_video_presets(self, menu):
        """Add built-in video presets to menu."""
        presets = [
            ("YouTube 1080p", {"container": "MP4", "codec": "H.264 (libx264)", "audio_codec": "AAC", "resolution": "1080p (1920x1080)", "crf": 18, "preset": "slow"}),
            ("YouTube 4K", {"container": "MP4", "codec": "H.264 (libx264)", "audio_codec": "AAC", "resolution": "4K (3840x2160)", "crf": 18, "preset": "slow"}),
            ("Web VP9", {"container": "WebM", "codec": "VP9", "audio_codec": "Opus", "crf": 30, "resolution": "Original"}),
            ("High Quality Archive", {"container": "MKV", "codec": "H.265 (libx265)", "audio_codec": "Copy", "crf": 18, "preset": "slow"}),
            ("MOV -> EXR (ACEScg)", {"output_mode": "Image Sequence", "sequence_format": "EXR", "sequence_colorspace": "ACEScg", "sequence_range_mode": "Full Clip", "suffix": "_acescg"}),
            ("MP4 -> EXR (ACEScg)", {"output_mode": "Image Sequence", "sequence_format": "EXR", "sequence_colorspace": "ACEScg", "sequence_range_mode": "Full Clip", "suffix": "_acescg"}),
        ]
        for name, settings in presets:
            action = menu.addAction(name)
            action.triggered.connect(lambda checked, s=settings: self._apply_video_settings(s))
    
    def _add_builtin_image_presets(self, menu):
        """Add built-in image presets to menu."""
        presets = [
            ("EXR (ACEScg) -> JPG", {"format": "JPEG", "input_colorspace": "ACEScg", "output_colorspace": "sRGB - Display", "bit_depth": "8-bit"}),
        ]
        for name, settings in presets:
            action = menu.addAction(name)
            action.triggered.connect(lambda checked, s=settings: self._apply_image_settings(s))
    
    def _load_user_presets(self, menu):
        """Load user presets from disk."""
        if not self.PRESETS_DIR.exists():
            menu.addAction("(No saved presets)").setEnabled(False)
            return
        
        preset_files = list(self.PRESETS_DIR.glob("*.json"))
        if not preset_files:
            menu.addAction("(No saved presets)").setEnabled(False)
            return
        
        for preset_file in sorted(preset_files):
            try:
                with open(preset_file, 'r') as f:
                    data = json.load(f)
                name = data.get("name", preset_file.stem)
                action = menu.addAction(f"{name}")
                action.triggered.connect(lambda checked, pf=preset_file: self.load_preset(pf))
            except Exception:
                pass


class SettingsDialog(QDialog):
    """Application settings dialog."""
    TOOLS_ROOT = Path.home() / ".config" / "multi-converter" / "tools"
    FFMPEG_INSTALL_DIR = TOOLS_ROOT / "ffmpeg-auto"
    DOWNLOAD_USER_AGENT = "Multi-Converter/0.1"

    def __init__(self, color_settings: dict, tool_paths: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumSize(900, 740)
        self._color_settings = color_settings.copy()
        self._tool_paths = tool_paths.copy()
        self._build_ui()
        self.update_tool_statuses()

    def _build_ui(self):
        self.setStyleSheet("""
            QDialog {
                background: #141414;
                color: #d6d6d6;
            }
            QFrame {
                background: transparent;
                border: none;
            }
            QLabel {
                color: #cfd3db;
                font-size: 12px;
            }
            QLabel#settingsHeader {
                color: #f3f4f6;
                font-size: 19px;
                font-weight: 700;
            }
            QLabel#settingsSub {
                color: #9ca3af;
                font-size: 12px;
            }
            QLabel#sectionTitle {
                color: #f3f4f6;
                font-size: 14px;
                font-weight: 600;
            }
            QLabel#sectionHint {
                color: #98a2b3;
                font-size: 11px;
            }
            QLabel#subsectionTitle {
                color: #bcc3cf;
                font-size: 11px;
                font-weight: 600;
                letter-spacing: 0.3px;
            }
            QLabel#formLabel {
                color: #b3bac6;
                font-size: 12px;
                font-weight: 500;
            }
            QLineEdit {
                background: #242424;
                border: 1px solid #343434;
                border-radius: 8px;
                padding: 9px 12px;
                color: #e5e7eb;
                min-height: 22px;
            }
            QLineEdit:focus {
                border-color: #4a9eff;
            }
            QPushButton {
                background: #2a2a2a;
                border: none;
                border-radius: 8px;
                color: #d1d5db;
                padding: 9px 14px;
                min-height: 22px;
            }
            QPushButton:hover {
                background: #343434;
                color: #fff;
            }
            QDialogButtonBox QPushButton {
                min-width: 96px;
            }
            QScrollArea {
                border: none;
                background: transparent;
            }
            QScrollBar:vertical {
                background: transparent;
                width: 8px;
                margin: 0;
            }
            QScrollBar::handle:vertical {
                background: #3f3f3f;
                border-radius: 4px;
                min-height: 40px;
            }
            QScrollBar::handle:vertical:hover {
                background: #525252;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0;
            }
        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(10)

        header = QLabel("Application Settings")
        header.setObjectName("settingsHeader")
        root.addWidget(header)

        sub = QLabel("Configure conversion tools and color-detection behavior.")
        sub.setObjectName("settingsSub")
        root.addWidget(sub)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 8, 4, 8)
        content_layout.setSpacing(22)

        tool_frame = QFrame()
        tool_layout = QVBoxLayout(tool_frame)
        tool_layout.setContentsMargins(0, 0, 0, 0)
        tool_layout.setSpacing(10)

        tool_title = QLabel("Tool Paths")
        tool_title.setObjectName("sectionTitle")
        tool_layout.addWidget(tool_title)

        tool_hint = QLabel("Configure executable/config paths and verify availability.")
        tool_hint.setObjectName("sectionHint")
        tool_layout.addWidget(tool_hint)

        tool_form = self._new_form_layout()
        tool_layout.addLayout(tool_form)

        (
            self.ffmpeg_path_edit,
            self.ffmpeg_status_dot,
            self.ffmpeg_status_label,
        ) = self._build_path_row(
            tool_form,
            "FFmpeg",
            "Path to ffmpeg executable (or leave blank to use PATH)",
            self._tool_paths.get("ffmpeg_path", ""),
            self._browse_ffmpeg,
            label_width=150,
        )
        (
            self.ocio_path_edit,
            self.ocio_status_dot,
            self.ocio_status_label,
        ) = self._build_path_row(
            tool_form,
            "OCIO Config",
            "/path/to/config.ocio (optional)",
            self._tool_paths.get("ocio_config_path", ""),
            self._browse_ocio_config,
            label_width=150,
        )
        (
            self.oiio_path_edit,
            self.oiio_status_dot,
            self.oiio_status_label,
        ) = self._build_path_row(
            tool_form,
            "OpenImageIO",
            "Folder containing OpenImageIO Python module (optional)",
            self._tool_paths.get("oiio_python_path", ""),
            self._browse_oiio_path,
            label_width=150,
        )

        tools_row = QHBoxLayout()
        tools_row.setContentsMargins(0, 2, 0, 0)
        tools_row.setSpacing(8)

        self.download_ffmpeg_btn = QPushButton("Download FFmpeg + FFprobe")
        self.download_ffmpeg_btn.clicked.connect(self._download_ffmpeg_bundle)
        tools_row.addWidget(self.download_ffmpeg_btn)

        tools_hint = QLabel(f"Portable install in {self.FFMPEG_INSTALL_DIR}")
        tools_hint.setObjectName("sectionHint")
        tools_row.addWidget(tools_hint, 1)
        tool_layout.addLayout(tools_row)

        refresh_row = QHBoxLayout()
        refresh_row.setContentsMargins(0, 2, 0, 0)
        refresh_row.addStretch()
        self.refresh_tools_btn = QPushButton("Recheck Availability")
        self.refresh_tools_btn.clicked.connect(self.update_tool_statuses)
        refresh_row.addWidget(self.refresh_tools_btn)
        tool_layout.addLayout(refresh_row)

        content_layout.addWidget(tool_frame)

        color_frame = QFrame()
        color_layout = QVBoxLayout(color_frame)
        color_layout.setContentsMargins(0, 0, 0, 0)
        color_layout.setSpacing(10)

        color_title = QLabel("Color Space Auto-Detection")
        color_title.setObjectName("sectionTitle")
        color_layout.addWidget(color_title)

        help_text = QLabel(
            "Custom suffix maps format: suffix=Color Space, suffix2=Color Space\n"
            "Example: _srgb=sRGB - Texture, _rec709=sRGB - Display"
        )
        help_text.setObjectName("sectionHint")
        color_layout.addWidget(help_text)

        suffix_title = QLabel("SUFFIX MAPS")
        suffix_title.setObjectName("subsectionTitle")
        color_layout.addWidget(suffix_title)

        suffix_form = self._new_form_layout()
        color_layout.addLayout(suffix_form)

        self.suffix_8 = QLineEdit(self._color_settings.get("custom_suffix_map_8", ""))
        self.suffix_8.setPlaceholderText("_srgb=sRGB - Texture, _rec709=sRGB - Display")
        suffix_form.addRow(self._make_form_label("8-bit suffix map"), self.suffix_8)

        self.suffix_16 = QLineEdit(self._color_settings.get("custom_suffix_map_16", ""))
        self.suffix_16.setPlaceholderText("_lin=Linear Rec.709 (sRGB), _raw=Raw")
        suffix_form.addRow(self._make_form_label("16-bit suffix map"), self.suffix_16)

        self.suffix_32 = QLineEdit(self._color_settings.get("custom_suffix_map_32", ""))
        self.suffix_32.setPlaceholderText("_acescg=ACEScg, _raw=Raw")
        suffix_form.addRow(self._make_form_label("32-bit suffix map"), self.suffix_32)

        patterns_title = QLabel("AUTO PATTERN TOKENS")
        patterns_title.setObjectName("subsectionTitle")
        color_layout.addWidget(patterns_title)

        pattern_form = self._new_form_layout()
        color_layout.addLayout(pattern_form)

        patterns = self._color_settings.get("patterns", {})
        self.raw_suffix = QLineEdit(patterns.get("raw", "_raw"))
        self.lin_suffix = QLineEdit(patterns.get("lin_srgb", "_lin_srgb"))
        self.aces_suffix = QLineEdit(patterns.get("acescg", "_acescg"))
        self.srgb_suffix = QLineEdit(patterns.get("srgb_texture", "_srgb_texture"))

        pattern_form.addRow(self._make_form_label("Pattern raw"), self.raw_suffix)
        pattern_form.addRow(self._make_form_label("Pattern lin_srgb"), self.lin_suffix)
        pattern_form.addRow(self._make_form_label("Pattern acescg"), self.aces_suffix)
        pattern_form.addRow(self._make_form_label("Pattern srgb_texture"), self.srgb_suffix)

        custom_title = QLabel("CUSTOM TOKEN LISTS (comma-separated)")
        custom_title.setObjectName("subsectionTitle")
        color_layout.addWidget(custom_title)

        custom_form = self._new_form_layout()
        color_layout.addLayout(custom_form)

        custom = self._color_settings.get("custom_patterns", {})
        self.raw_custom = QLineEdit(", ".join(custom.get("raw", [])))
        self.lin_custom = QLineEdit(", ".join(custom.get("lin_srgb", [])))
        self.aces_custom = QLineEdit(", ".join(custom.get("acescg", [])))
        self.srgb_custom = QLineEdit(", ".join(custom.get("srgb_texture", [])))

        custom_form.addRow(self._make_form_label("Custom raw"), self.raw_custom)
        custom_form.addRow(self._make_form_label("Custom lin_srgb"), self.lin_custom)
        custom_form.addRow(self._make_form_label("Custom acescg"), self.aces_custom)
        custom_form.addRow(self._make_form_label("Custom srgb_texture"), self.srgb_custom)

        content_layout.addWidget(color_frame)
        content_layout.addStretch()

        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self.ffmpeg_path_edit.textChanged.connect(self.update_tool_statuses)
        self.ocio_path_edit.textChanged.connect(self.update_tool_statuses)
        self.oiio_path_edit.textChanged.connect(self.update_tool_statuses)

    def _new_form_layout(self) -> QFormLayout:
        """Create a consistent clean form layout."""
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setFormAlignment(Qt.AlignmentFlag.AlignTop)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(11)
        form.setContentsMargins(0, 0, 0, 0)
        return form

    def _make_form_label(self, text: str, width: int = 180) -> QLabel:
        """Create a fixed-width form label for cleaner alignment."""
        label = QLabel(text)
        label.setObjectName("formLabel")
        label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        label.setFixedWidth(width)
        return label

    def _build_path_row(
        self,
        form_layout,
        label_text,
        placeholder,
        initial_value,
        browse_callback,
        label_width: int = 180,
    ):
        edit = QLineEdit(initial_value)
        edit.setPlaceholderText(placeholder)

        browse_btn = QPushButton("Browse")
        browse_btn.setFixedWidth(88)
        browse_btn.clicked.connect(browse_callback)

        status_dot = QLabel("●")
        status_dot.setStyleSheet("color: #6b7280; font-size: 14px;")
        status_text = QLabel("Checking...")
        status_text.setStyleSheet("color: #9ca3af; font-size: 11px;")
        status_text.setMinimumWidth(108)

        row_widget = QWidget()
        row_layout = QHBoxLayout(row_widget)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(8)
        row_layout.addWidget(edit, 1)
        row_layout.addWidget(browse_btn)
        row_layout.addWidget(status_dot)
        row_layout.addWidget(status_text)

        form_layout.addRow(self._make_form_label(label_text, width=label_width), row_widget)
        return edit, status_dot, status_text

    def _set_status(self, dot: QLabel, text_label: QLabel, ok: bool, message: str):
        dot.setStyleSheet(f"color: {'#22c55e' if ok else '#ef4444'}; font-size: 14px;")
        text_label.setText(message)
        text_label.setStyleSheet(f"color: {'#86efac' if ok else '#fca5a5'}; font-size: 11px;")

    def _check_ffmpeg(self, value: str) -> tuple[bool, str]:
        candidate = value.strip() or (shutil.which("ffmpeg") or "")
        if not candidate:
            return False, "Not found"

        try:
            result = subprocess.run(
                [candidate, "-version"],
                capture_output=True,
                text=True,
                timeout=4,
            )
            if result.returncode != 0:
                return False, "Not executable"
            return True, "Available"
        except Exception:
            return False, "Not executable"

    def _check_ocio(self, value: str) -> tuple[bool, str]:
        path = value.strip()
        try:
            ocio_module = importlib.import_module("PyOpenColorIO")
        except Exception:
            return False, "PyOpenColorIO missing"

        if path:
            if not Path(path).exists():
                return False, "Config missing"
            try:
                ocio_module.Config.CreateFromFile(path)
                return True, "Config loaded"
            except Exception:
                return False, "Invalid config"

        try:
            ocio_module.GetCurrentConfig()
            return True, "System config"
        except Exception:
            return False, "No system config"

    def _check_oiio(self, value: str) -> tuple[bool, str]:
        path = value.strip()
        added_path = False
        try:
            if path:
                p = Path(path)
                if not p.exists() or not p.is_dir():
                    return False, "Folder missing"
                if path not in sys.path:
                    sys.path.insert(0, path)
                    added_path = True

            importlib.import_module("OpenImageIO")
            return True, "Module available"
        except Exception:
            return False, "Module not found"
        finally:
            if added_path and path in sys.path:
                sys.path.remove(path)

    def update_tool_statuses(self):
        ffmpeg_ok, ffmpeg_msg = self._check_ffmpeg(self.ffmpeg_path_edit.text())
        self._set_status(self.ffmpeg_status_dot, self.ffmpeg_status_label, ffmpeg_ok, ffmpeg_msg)

        ocio_ok, ocio_msg = self._check_ocio(self.ocio_path_edit.text())
        self._set_status(self.ocio_status_dot, self.ocio_status_label, ocio_ok, ocio_msg)

        oiio_ok, oiio_msg = self._check_oiio(self.oiio_path_edit.text())
        self._set_status(self.oiio_status_dot, self.oiio_status_label, oiio_ok, oiio_msg)

    def _browse_ffmpeg(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select FFmpeg Executable")
        if path:
            self.ffmpeg_path_edit.setText(path)

    def _browse_ocio_config(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select OCIO Config", "", "OCIO Config (*.ocio);;All Files (*)"
        )
        if path:
            self.ocio_path_edit.setText(path)

    def _browse_oiio_path(self):
        folder = QFileDialog.getExistingDirectory(self, "Select OpenImageIO Module Folder")
        if folder:
            self.oiio_path_edit.setText(folder)

    def _get_ffmpeg_download_plan(self) -> dict:
        """Return download plan for current OS/arch."""
        os_name = sys.platform
        machine = platform.machine().lower()
        is_x64 = machine in {"x86_64", "amd64"}

        if os_name.startswith("win"):
            if not is_x64:
                raise RuntimeError("Automatic FFmpeg download currently supports 64-bit Windows only.")
            return {
                "mode": "archive",
                "url": "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
                "archive_name": "ffmpeg-release-essentials.zip",
                "ffmpeg_names": ["ffmpeg.exe"],
                "ffprobe_names": ["ffprobe.exe"],
            }

        if os_name.startswith("linux"):
            if not is_x64:
                raise RuntimeError("Automatic FFmpeg download currently supports x86_64 Linux only.")
            return {
                "mode": "archive",
                "url": "https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-amd64-static.tar.xz",
                "archive_name": "ffmpeg-release-amd64-static.tar.xz",
                "ffmpeg_names": ["ffmpeg"],
                "ffprobe_names": ["ffprobe"],
            }

        if os_name == "darwin":
            return {
                "mode": "split_zip",
                "items": [
                    {"label": "FFmpeg", "url": "https://evermeet.cx/ffmpeg/getrelease/ffmpeg/zip", "names": ["ffmpeg"]},
                    {"label": "FFprobe", "url": "https://evermeet.cx/ffmpeg/getrelease/ffprobe/zip", "names": ["ffprobe"]},
                ],
            }

        raise RuntimeError(f"Automatic FFmpeg download is not supported on this platform ({os_name}).")

    def _download_to_file(self, url: str, destination: Path, stage_label: str):
        """Download a URL to a local file while updating UI status."""
        request = urllib.request.Request(url, headers={"User-Agent": self.DOWNLOAD_USER_AGENT})
        chunk_size = 1024 * 256

        with urllib.request.urlopen(request, timeout=60) as response:
            total_header = response.headers.get("Content-Length", "")
            total_bytes = int(total_header) if total_header.isdigit() else 0
            downloaded_bytes = 0

            with open(destination, "wb") as output_file:
                while True:
                    chunk = response.read(chunk_size)
                    if not chunk:
                        break
                    output_file.write(chunk)
                    downloaded_bytes += len(chunk)

                    if total_bytes > 0:
                        progress = min(100.0, (downloaded_bytes / total_bytes) * 100.0)
                        self.ffmpeg_status_label.setText(f"{stage_label} ({progress:.0f}%)")
                    else:
                        downloaded_mb = downloaded_bytes / (1024 * 1024)
                        self.ffmpeg_status_label.setText(f"{stage_label} ({downloaded_mb:.1f} MB)")
                    QApplication.processEvents()

    def _safe_extract_zip(self, archive_path: Path, destination: Path):
        """Extract a ZIP archive with path traversal protection."""
        destination.mkdir(parents=True, exist_ok=True)
        destination_root = destination.resolve()
        with zipfile.ZipFile(archive_path) as zip_file:
            for member in zip_file.infolist():
                member_path = (destination / member.filename).resolve()
                if not member_path.is_relative_to(destination_root):
                    raise RuntimeError("Invalid archive contents.")
            zip_file.extractall(destination)

    def _safe_extract_tar(self, archive_path: Path, destination: Path):
        """Extract a TAR archive with path traversal protection."""
        destination.mkdir(parents=True, exist_ok=True)
        destination_root = destination.resolve()
        with tarfile.open(archive_path, "r:*") as tar_file:
            for member in tar_file.getmembers():
                member_path = (destination / member.name).resolve()
                if not member_path.is_relative_to(destination_root):
                    raise RuntimeError("Invalid archive contents.")
            tar_file.extractall(destination)

    def _extract_archive(self, archive_path: Path, destination: Path):
        """Extract ZIP/TAR archives."""
        archive_name = archive_path.name.lower()
        if archive_name.endswith(".zip"):
            self._safe_extract_zip(archive_path, destination)
            return
        if archive_name.endswith((".tar", ".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.bz2")):
            self._safe_extract_tar(archive_path, destination)
            return
        raise RuntimeError(f"Unsupported archive format: {archive_path.name}")

    @staticmethod
    def _find_binary_file(search_root: Path, candidate_names: list[str]) -> Path | None:
        """Find a binary by filename, case-insensitive."""
        lower_names = {name.lower() for name in candidate_names}
        for path in search_root.rglob("*"):
            if path.is_file() and path.name.lower() in lower_names:
                return path
        return None

    @staticmethod
    def _make_executable(path: Path):
        """Ensure binary is executable on non-Windows systems."""
        if os.name == "nt":
            return
        mode = path.stat().st_mode
        path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    def _install_ffmpeg_toolchain(self) -> tuple[Path, Path]:
        """Download and install FFmpeg + FFprobe into the app tools directory."""
        plan = self._get_ffmpeg_download_plan()
        install_dir = self.FFMPEG_INSTALL_DIR
        bin_dir = install_dir / "bin"

        if install_dir.exists():
            shutil.rmtree(install_dir, ignore_errors=True)
        bin_dir.mkdir(parents=True, exist_ok=True)

        ffmpeg_src = None
        ffprobe_src = None

        with tempfile.TemporaryDirectory(prefix="multi_converter_ffmpeg_") as tmp_dir_str:
            tmp_dir = Path(tmp_dir_str)
            extracted_root = tmp_dir / "extracted"
            extracted_root.mkdir(parents=True, exist_ok=True)

            if plan["mode"] == "archive":
                archive_path = tmp_dir / plan["archive_name"]
                self._download_to_file(plan["url"], archive_path, "Downloading FFmpeg package")
                self.ffmpeg_status_label.setText("Extracting package...")
                QApplication.processEvents()
                self._extract_archive(archive_path, extracted_root)
                ffmpeg_src = self._find_binary_file(extracted_root, plan["ffmpeg_names"])
                ffprobe_src = self._find_binary_file(extracted_root, plan["ffprobe_names"])
            else:
                for index, item in enumerate(plan["items"], start=1):
                    archive_path = tmp_dir / f"tool_{index}.zip"
                    self._download_to_file(item["url"], archive_path, f"Downloading {item['label']}")
                    item_extract_dir = extracted_root / item["label"].lower()
                    item_extract_dir.mkdir(parents=True, exist_ok=True)
                    self.ffmpeg_status_label.setText(f"Extracting {item['label']}...")
                    QApplication.processEvents()
                    self._extract_archive(archive_path, item_extract_dir)
                    candidate = self._find_binary_file(item_extract_dir, item["names"])
                    if item["label"] == "FFmpeg":
                        ffmpeg_src = candidate
                    elif item["label"] == "FFprobe":
                        ffprobe_src = candidate

            if not ffmpeg_src or not ffprobe_src:
                raise RuntimeError("Downloaded package did not contain FFmpeg and FFprobe binaries.")

            ffmpeg_name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
            ffprobe_name = "ffprobe.exe" if os.name == "nt" else "ffprobe"
            ffmpeg_dst = bin_dir / ffmpeg_name
            ffprobe_dst = bin_dir / ffprobe_name

            shutil.copy2(ffmpeg_src, ffmpeg_dst)
            shutil.copy2(ffprobe_src, ffprobe_dst)
            self._make_executable(ffmpeg_dst)
            self._make_executable(ffprobe_dst)
            return ffmpeg_dst, ffprobe_dst

    def _download_ffmpeg_bundle(self):
        """Download portable FFmpeg and update path fields."""
        reply = QMessageBox.question(
            self,
            "Download FFmpeg",
            "Download portable FFmpeg + FFprobe into your user config folder?\n\n"
            f"Location: {self.FFMPEG_INSTALL_DIR}\n\n"
            "This keeps binaries out of the final packaged app.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self.download_ffmpeg_btn.setEnabled(False)
        self.refresh_tools_btn.setEnabled(False)
        self.download_ffmpeg_btn.setText("Downloading...")
        self.ffmpeg_status_dot.setStyleSheet("color: #f59e0b; font-size: 14px;")
        self.ffmpeg_status_label.setText("Preparing download...")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents()

        try:
            ffmpeg_path, ffprobe_path = self._install_ffmpeg_toolchain()
            self._tool_paths["ffprobe_path"] = str(ffprobe_path)
            self.ffmpeg_path_edit.setText(str(ffmpeg_path))
            self.ffmpeg_status_label.setText("Installed")
            self.update_tool_statuses()
            QMessageBox.information(
                self,
                "FFmpeg Installed",
                "FFmpeg and FFprobe were downloaded successfully and wired into Settings.",
            )
        except Exception as exc:
            self.ffmpeg_status_dot.setStyleSheet("color: #ef4444; font-size: 14px;")
            self.ffmpeg_status_label.setText("Download failed")
            QMessageBox.critical(
                self,
                "Download Failed",
                f"Could not download/install FFmpeg:\n{exc}",
            )
        finally:
            QApplication.restoreOverrideCursor()
            self.download_ffmpeg_btn.setEnabled(True)
            self.refresh_tools_btn.setEnabled(True)
            self.download_ffmpeg_btn.setText("Download FFmpeg + FFprobe")
            self.update_tool_statuses()

    def get_settings(self) -> dict:
        def split_csv(value: str) -> list:
            return [v.strip() for v in value.split(",") if v.strip()]

        return {
            "tool_paths": {
                "ffmpeg_path": self.ffmpeg_path_edit.text().strip(),
                "ffprobe_path": self._tool_paths.get("ffprobe_path", "").strip(),
                "ocio_config_path": self.ocio_path_edit.text().strip(),
                "oiio_python_path": self.oiio_path_edit.text().strip(),
            },
            "color_detection": {
                "custom_suffix_map_8": self.suffix_8.text().strip(),
                "custom_suffix_map_16": self.suffix_16.text().strip(),
                "custom_suffix_map_32": self.suffix_32.text().strip(),
                "patterns": {
                    "raw": self.raw_suffix.text().strip() or "_raw",
                    "lin_srgb": self.lin_suffix.text().strip() or "_lin_srgb",
                    "acescg": self.aces_suffix.text().strip() or "_acescg",
                    "srgb_texture": self.srgb_suffix.text().strip() or "_srgb_texture",
                },
                "custom_patterns": {
                    "raw": split_csv(self.raw_custom.text()),
                    "lin_srgb": split_csv(self.lin_custom.text()),
                    "acescg": split_csv(self.aces_custom.text()),
                    "srgb_texture": split_csv(self.srgb_custom.text()),
                },
            },
        }
