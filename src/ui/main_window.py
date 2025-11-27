"""
Multi-Converter - Main Window
"""
import json
import os
import time
from pathlib import Path

from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, 
    QTabWidget, QStatusBar, QToolBar, QSplitter,
    QFrame, QLabel, QPushButton, QProgressBar,
    QInputDialog, QMessageBox, QFileDialog, QApplication
)
from PyQt6.QtCore import Qt, QSize, QTimer, pyqtSignal, QObject, QPoint, QEvent
from PyQt6.QtGui import QAction, QIcon

from .drop_area import DropArea
from .conversion_panel import ConversionPanel

from ..converters.video_converter import VideoConverter
from ..converters.image_converter import ImageConverter
from ..core.job_queue import JobQueue, JobType, JobStatus


class ConversionSignals(QObject):
    """Signals for thread-safe UI updates."""
    progress_updated = pyqtSignal(float, str)
    job_completed = pyqtSignal(str, bool, str)  # filename, success, message
    queue_completed = pyqtSignal()


class MainWindow(QMainWindow):
    """Main application window."""
    
    # Presets directory
    PRESETS_DIR = Path.home() / ".config" / "multi-converter" / "presets"
    
    def __init__(self):
        super().__init__()
        
        # Make window borderless
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        
        self.setWindowTitle("Multi-Converter")
        self.setMinimumSize(1200, 800)
        self.resize(1400, 900)
        
        # For dragging borderless window
        self._drag_active = False
        self._drag_start_pos = None
        self._drag_window_pos = None
        
        # Install event filter on application to catch all mouse events
        QApplication.instance().installEventFilter(self)
        
        # Conversion timing
        self._conversion_start_time = None
        
        # Ensure presets directory exists
        self.PRESETS_DIR.mkdir(parents=True, exist_ok=True)
        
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
        self.setup_toolbar()
        self.setup_statusbar()
    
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
        bottom_layout = QVBoxLayout(bottom_frame)
        
        # Button row with Convert and Stop
        button_row = QHBoxLayout()
        
        self.convert_btn = QPushButton("Convert")
        self.convert_btn.setMinimumHeight(50)
        self.convert_btn.setStyleSheet("""
            QPushButton {
                background-color: #4285f4;
                color: white;
                font-size: 16px;
                font-weight: bold;
                border-radius: 8px;
            }
            QPushButton:hover {
                background-color: #5294ff;
            }
            QPushButton:pressed {
                background-color: #3275e4;
            }
            QPushButton:disabled {
                background-color: #555555;
            }
        """)
        self.convert_btn.clicked.connect(self.start_conversion)
        button_row.addWidget(self.convert_btn, 3)
        
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setMinimumHeight(50)
        self.stop_btn.setEnabled(False)
        self.stop_btn.setStyleSheet("""
            QPushButton {
                background-color: #dc3545;
                color: white;
                font-size: 16px;
                font-weight: bold;
                border-radius: 8px;
            }
            QPushButton:hover {
                background-color: #e4606d;
            }
            QPushButton:pressed {
                background-color: #c82333;
            }
            QPushButton:disabled {
                background-color: #555555;
                color: #888888;
            }
        """)
        self.stop_btn.clicked.connect(self.stop_conversion)
        button_row.addWidget(self.stop_btn, 1)
        
        bottom_layout.addLayout(button_row)
        
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        bottom_layout.addWidget(self.progress_bar)
        
        # Done label (shows elapsed time after completion)
        self.done_label = QLabel("")
        self.done_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.done_label.setStyleSheet("color: #4CAF50; font-size: 14px; font-weight: bold;")
        self.done_label.setVisible(False)
        bottom_layout.addWidget(self.done_label)
        
        # Save preset button
        self.save_preset_btn = QPushButton("💾 Save Current Settings as Preset")
        self.save_preset_btn.setStyleSheet("""
            QPushButton {
                background-color: #444;
                color: #ddd;
                padding: 8px;
                border-radius: 4px;
            }
            QPushButton:hover {
                background-color: #555;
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
        
        # Presets menu - will be populated by _refresh_presets_menu
        presets_menu = menubar.addMenu("Presets")
        self._refresh_presets_menu()
        
        # Help menu
        help_menu = menubar.addMenu("Help")
        
        about_action = QAction("About", self)
        about_action.triggered.connect(self.show_about)
        help_menu.addAction(about_action)
    
    def setup_toolbar(self):
        """Set up the toolbar."""
        toolbar = QToolBar("Main Toolbar")
        toolbar.setIconSize(QSize(24, 24))
        toolbar.setMovable(False)
        self.addToolBar(toolbar)
        
        # Add files button
        add_btn = QPushButton("Add Files")
        add_btn.clicked.connect(self.open_files)
        toolbar.addWidget(add_btn)
        
        toolbar.addSeparator()
        
        # Clear button
        clear_btn = QPushButton("Clear")
        clear_btn.clicked.connect(self.clear_files)
        toolbar.addWidget(clear_btn)
    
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
        self.statusbar.showMessage(
            f"Done! {stats.completed_jobs} completed, {stats.failed_jobs} failed"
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
        """Create custom title bar for borderless window."""
        title_bar = QWidget()
        title_bar.setFixedHeight(40)
        title_bar.setStyleSheet("""
            QWidget {
                background-color: #1a1a1a;
                border-bottom: 1px solid #333;
            }
        """)
        
        layout = QHBoxLayout(title_bar)
        layout.setContentsMargins(10, 0, 10, 0)
        layout.setSpacing(10)
        
        # App icon/title
        title_label = QLabel("🎬 Multi-Converter")
        title_label.setStyleSheet("color: #ddd; font-size: 14px; font-weight: bold; border: none;")
        layout.addWidget(title_label)
        
        layout.addStretch()
        
        # Window control buttons
        btn_style = """
            QPushButton {
                background-color: transparent;
                color: #aaa;
                border: none;
                font-size: 16px;
                padding: 8px 12px;
            }
            QPushButton:hover {
                background-color: #333;
            }
        """
        close_btn_style = """
            QPushButton {
                background-color: transparent;
                color: #aaa;
                border: none;
                font-size: 16px;
                padding: 8px 12px;
            }
            QPushButton:hover {
                background-color: #dc3545;
                color: white;
            }
        """
        
        min_btn = QPushButton("─")
        min_btn.setStyleSheet(btn_style)
        min_btn.setFixedSize(40, 30)
        min_btn.clicked.connect(self.showMinimized)
        layout.addWidget(min_btn)
        
        max_btn = QPushButton("□")
        max_btn.setStyleSheet(btn_style)
        max_btn.setFixedSize(40, 30)
        max_btn.clicked.connect(self._toggle_maximize)
        layout.addWidget(max_btn)
        
        close_btn = QPushButton("✕")
        close_btn.setStyleSheet(close_btn_style)
        close_btn.setFixedSize(40, 30)
        close_btn.clicked.connect(self.close)
        layout.addWidget(close_btn)
        
        return title_bar
    
    def _toggle_maximize(self):
        """Toggle between maximized and normal window state."""
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()
    
    def eventFilter(self, obj, event):
        """Global event filter to handle window dragging."""
        # Right-click anywhere to drag
        if event.type() == QEvent.Type.MouseButtonPress:
            if event.button() == Qt.MouseButton.RightButton:
                self._drag_active = True
                self._drag_start_pos = event.globalPosition().toPoint()
                self._drag_window_pos = self.pos()
                return False  # Don't consume, let context menus work too
            # Left-click on title bar area (y < 40)
            elif event.button() == Qt.MouseButton.LeftButton:
                # Map to window coordinates
                local_pos = self.mapFromGlobal(event.globalPosition().toPoint())
                if local_pos.y() < 50 and local_pos.y() >= 0 and local_pos.x() >= 0 and local_pos.x() < self.width():
                    self._drag_active = True
                    self._drag_start_pos = event.globalPosition().toPoint()
                    self._drag_window_pos = self.pos()
                    return False
        
        elif event.type() == QEvent.Type.MouseMove:
            if self._drag_active and self._drag_start_pos is not None:
                # Check if right button or left button is held
                if event.buttons() & (Qt.MouseButton.RightButton | Qt.MouseButton.LeftButton):
                    delta = event.globalPosition().toPoint() - self._drag_start_pos
                    self.move(self._drag_window_pos + delta)
                    return True  # Consume the move event while dragging
        
        elif event.type() == QEvent.Type.MouseButtonRelease:
            if event.button() in (Qt.MouseButton.RightButton, Qt.MouseButton.LeftButton):
                self._drag_active = False
                self._drag_start_pos = None
                self._drag_window_pos = None
        
        elif event.type() == QEvent.Type.MouseButtonDblClick:
            if event.button() == Qt.MouseButton.LeftButton:
                local_pos = self.mapFromGlobal(event.globalPosition().toPoint())
                if local_pos.y() < 50 and local_pos.y() >= 0:
                    self._toggle_maximize()
                    return True
        
        return super().eventFilter(obj, event)
    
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
