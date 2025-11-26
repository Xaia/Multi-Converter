"""
Multi-Converter - Main Window
"""
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, 
    QTabWidget, QStatusBar, QToolBar, QSplitter,
    QFrame, QLabel, QPushButton, QProgressBar
)
from PyQt6.QtCore import Qt, QSize, QTimer, pyqtSignal, QObject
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
    
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Multi-Converter")
        self.setMinimumSize(1200, 800)
        self.resize(1400, 900)
        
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
        
        # Main layout
        main_layout = QHBoxLayout(central_widget)
        main_layout.setContentsMargins(10, 10, 10, 10)
        main_layout.setSpacing(10)
        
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
        """)
        self.convert_btn.clicked.connect(self.start_conversion)
        bottom_layout.addWidget(self.convert_btn)
        
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        bottom_layout.addWidget(self.progress_bar)
        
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
        
        # Presets menu
        presets_menu = menubar.addMenu("Presets")
        
        # Video presets
        video_presets = presets_menu.addMenu("Video")
        video_presets.addAction("YouTube 1080p")
        video_presets.addAction("YouTube 4K")
        video_presets.addAction("Web MP4")
        video_presets.addAction("High Quality Archive")
        
        # Image presets
        image_presets = presets_menu.addMenu("Image")
        image_presets.addAction("JPG to ACES EXR")
        image_presets.addAction("EXR to sRGB JPG")
        image_presets.addAction("TIFF to ACES EXR")
        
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
    
    def start_conversion(self):
        """Start the conversion process."""
        files = self.drop_area.get_files()
        if not files:
            self.statusbar.showMessage("No files to convert")
            return
        
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        self.convert_btn.setEnabled(False)
        self.convert_btn.setText("Converting...")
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
        
        stats = self.job_queue.get_stats()
        self.statusbar.showMessage(
            f"Done! {stats.completed_jobs} completed, {stats.failed_jobs} failed"
        )
    
    def show_about(self):
        """Show about dialog."""
        from PyQt6.QtWidgets import QMessageBox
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
