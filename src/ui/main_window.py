"""
Multi-Converter - Main Window
"""
import json
import os
import time
from pathlib import Path

from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, 
    QTabWidget, QStatusBar, QSplitter,
    QFrame, QLabel, QPushButton, QProgressBar,
    QInputDialog, QMessageBox, QFileDialog, QApplication,
    QDialog, QDialogButtonBox, QLineEdit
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
    
    def __init__(self):
        super().__init__()
        
        # Make window borderless
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        
        self.setWindowTitle("Multi-Converter")
        self.setMinimumSize(1100, 750)
        self.resize(1300, 850)
        
        # Apply modern stylesheet
        self._apply_modern_style()
        
        # Conversion timing
        self._conversion_start_time = None
        self._failed_jobs = []
        self._logger = get_logger(__name__)
        self._detector = ColorSpaceDetector()
        self.app_settings = self._load_settings()
        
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
        menubar = self.menuBar()
        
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
        if current_tab == 0:
            settings = self.video_panel.get_settings()
            job_type = JobType.VIDEO
        else:
            settings = self.image_panel.get_settings()
            settings["color_detection"] = self.app_settings.get("color_detection", {})
            settings["colorspace_overrides"] = self.drop_area.get_colorspace_overrides()
            job_type = JobType.IMAGE
        
        # Clear previous jobs and add new ones
        self.job_queue.clear_all()
        self.job_queue.add_jobs(files, job_type, settings)
        
        # Start processing
        self.job_queue.start()
        self.statusbar.showMessage(f"Converting {len(files)} file(s)...")
    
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
        defaults = {"color_detection": DEFAULT_COLOR_DETECTION_SETTINGS}
        try:
            if self.SETTINGS_FILE.exists():
                with open(self.SETTINGS_FILE, "r") as f:
                    data = json.load(f)
                defaults.update(data)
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

    def _detect_colorspace_for_file(self, path: str):
        """Detect colorspace for a file for list indicator."""
        ext = Path(path).suffix.lower()
        is_video = ext in [".mp4", ".mov", ".avi", ".mkv", ".webm"]
        result = self._detector.detect(path, settings=self.app_settings, is_video=is_video)
        color = self._detector.get_colorspace_color(result.colorspace)
        return result.colorspace, color

    def open_settings(self):
        """Open the settings dialog."""
        dialog = SettingsDialog(self.app_settings.get("color_detection", {}), self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.app_settings["color_detection"] = dialog.get_settings()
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
    
    def _apply_image_settings(self, settings: dict):
        """Apply image settings from a preset."""
        panel = self.image_panel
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
    
    def _refresh_presets_menu(self):
        """Refresh the presets menu with saved presets."""
        # Find presets menu
        menubar = self.menuBar()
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
        ]
        for name, settings in presets:
            action = menu.addAction(name)
            action.triggered.connect(lambda checked, s=settings: self._apply_video_settings(s))
    
    def _add_builtin_image_presets(self, menu):
        """Add built-in image presets to menu."""
        presets = [
            ("JPG → ACES EXR", {"format": "EXR", "input_colorspace": "sRGB - Texture", "output_colorspace": "ACEScg", "bit_depth": "16-bit Half Float"}),
            ("EXR → sRGB JPG", {"format": "JPEG", "input_colorspace": "ACEScg", "output_colorspace": "sRGB - Display"}),
            ("TIFF → ACES EXR", {"format": "EXR", "input_colorspace": "sRGB - Texture", "output_colorspace": "ACEScg", "bit_depth": "16-bit Half Float"}),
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

    def __init__(self, color_settings: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(520)
        self._settings = color_settings.copy()

        layout = QVBoxLayout(self)

        header = QLabel("Color Space Auto-Detection")
        header.setStyleSheet("font-size: 14px; font-weight: 600; color: #e5e7eb;")
        layout.addWidget(header)

        help_text = QLabel(
            "Add custom suffix mappings per bit depth. Format: suffix=Color Space, suffix2=Color Space\n"
            "Example: _srgb=sRGB - Texture, _rec709=sRGB - Display"
        )
        help_text.setStyleSheet("color: #9ca3af; font-size: 11px;")
        layout.addWidget(help_text)

        layout.addWidget(QLabel("8-bit suffix map"))
        self.suffix_8 = QLineEdit(self._settings.get("custom_suffix_map_8", ""))
        self.suffix_8.setPlaceholderText("_srgb=sRGB - Texture, _rec709=sRGB - Display")
        layout.addWidget(self.suffix_8)

        layout.addWidget(QLabel("16-bit suffix map"))
        self.suffix_16 = QLineEdit(self._settings.get("custom_suffix_map_16", ""))
        self.suffix_16.setPlaceholderText("_lin=Linear Rec.709 (sRGB), _raw=Raw")
        layout.addWidget(self.suffix_16)

        layout.addWidget(QLabel("32-bit suffix map"))
        self.suffix_32 = QLineEdit(self._settings.get("custom_suffix_map_32", ""))
        self.suffix_32.setPlaceholderText("_acescg=ACEScg, _raw=Raw")
        layout.addWidget(self.suffix_32)

        pattern_header = QLabel("Filename Suffix Patterns")
        pattern_header.setStyleSheet("margin-top: 6px; font-weight: 600; color: #e5e7eb;")
        layout.addWidget(pattern_header)

        patterns = self._settings.get("patterns", {})
        self.raw_suffix = QLineEdit(patterns.get("raw", "_raw"))
        self.lin_suffix = QLineEdit(patterns.get("lin_srgb", "_lin_srgb"))
        self.aces_suffix = QLineEdit(patterns.get("acescg", "_acescg"))
        self.srgb_suffix = QLineEdit(patterns.get("srgb_texture", "_srgb_texture"))
        for label, widget in [
            ("raw", self.raw_suffix),
            ("lin_srgb", self.lin_suffix),
            ("acescg", self.aces_suffix),
            ("srgb_texture", self.srgb_suffix),
        ]:
            layout.addWidget(QLabel(label))
            layout.addWidget(widget)

        custom_header = QLabel("Custom Substrings (comma-separated)")
        custom_header.setStyleSheet("margin-top: 6px; font-weight: 600; color: #e5e7eb;")
        layout.addWidget(custom_header)
        custom = self._settings.get("custom_patterns", {})
        self.raw_custom = QLineEdit(", ".join(custom.get("raw", [])))
        self.lin_custom = QLineEdit(", ".join(custom.get("lin_srgb", [])))
        self.aces_custom = QLineEdit(", ".join(custom.get("acescg", [])))
        self.srgb_custom = QLineEdit(", ".join(custom.get("srgb_texture", [])))
        for label, widget in [
            ("raw", self.raw_custom),
            ("lin_srgb", self.lin_custom),
            ("acescg", self.aces_custom),
            ("srgb_texture", self.srgb_custom),
        ]:
            layout.addWidget(QLabel(label))
            layout.addWidget(widget)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_settings(self) -> dict:
        def split_csv(value: str) -> list:
            return [v.strip() for v in value.split(",") if v.strip()]

        return {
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
        }
