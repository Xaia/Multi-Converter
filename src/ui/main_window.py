"""
Multi-Converter - Main Window
"""
import json
import csv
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
import urllib.error
import zipfile
from pathlib import Path

# Import converters before PyQt6 to avoid OCIO/Qt native import-order crash on Windows.
from ..converters.video_converter import VideoConverter
from ..converters.image_converter import ImageConverter
from ..converters.edit_converter import EditConverter

from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, 
    QTabWidget, QStatusBar, QSplitter, QMenuBar,
    QFrame, QLabel, QPushButton, QProgressBar,
    QInputDialog, QMessageBox, QFileDialog, QApplication,
    QDialog, QDialogButtonBox, QLineEdit, QFormLayout, QScrollArea,
    QCheckBox, QComboBox, QPlainTextEdit, QTreeWidget, QTreeWidgetItem,
    QAbstractItemView, QHeaderView, QMenu
)
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QObject, QUrl
from PyQt6.QtGui import QAction, QMouseEvent, QDesktopServices, QColor, QBrush

from .drop_area import DropArea
from .conversion_panel import ConversionPanel
from .edit_panel import EditPanel
from .edit_segment_bar import EditSegmentBar

from ..core.job_queue import JobQueue, JobType, JobStatus
from ..core.logger import get_logger, get_log_path
from ..core.color_detection import ColorSpaceDetector, DEFAULT_COLOR_DETECTION_SETTINGS
from ..core.ocio_defaults import get_bundled_ocio_config_path
from ..core.process_utils import build_external_tool_env, windows_creation_flags
from .frameless_dialog import FramelessDialog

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
    job_started = pyqtSignal(object)   # payload dict
    job_progress = pyqtSignal(object)  # payload dict
    job_completed = pyqtSignal(object) # payload dict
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
        self._job_records = {}
        self._job_items = {}
        self._last_report = {}
        self._active_job_ids = set()
        self._current_run_job_ids = []
        self._settings_locked = False
        self._latest_update_result = None
        self._logger = get_logger(__name__)
        self._detector = ColorSpaceDetector()
        self.app_settings = self._load_settings()
        self._media_probe_cache = {}
        
        # Ensure presets directory exists
        self.PRESETS_DIR.mkdir(parents=True, exist_ok=True)
        
        # Initialize everything
        self._init_converters()
        QTimer.singleShot(700, self._run_startup_checks)
    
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
        self.edit_converter = EditConverter(self.video_converter)
        self.job_queue = JobQueue(max_workers=2)
        self.job_queue.set_video_converter(self.video_converter)
        self.job_queue.set_image_converter(self.image_converter)
        self.job_queue.set_edit_converter(self.edit_converter)
        
        # Signals for thread-safe updates
        self.signals = ConversionSignals()
        self.signals.progress_updated.connect(self._on_progress_updated)
        self.signals.job_started.connect(self._on_job_started)
        self.signals.job_progress.connect(self._on_job_progress)
        self.signals.job_completed.connect(self._on_job_completed)
        self.signals.queue_completed.connect(self._on_queue_completed)
        
        # Set up job queue callbacks
        self.job_queue.on_job_started(self._emit_job_started)
        self.job_queue.on_job_progress(self._emit_progress)
        self.job_queue.on_job_completed(self._emit_job_complete)
        self.job_queue.on_job_failed(self._emit_job_complete)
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
        self.video_panel.sequence_end_frame_spin.valueChanged.connect(self._refresh_video_sequence_frame_defaults)
        self.video_panel.sequence_end_frame_spin.valueChanged.connect(self._refresh_video_sequence_preview)
        self.video_panel.sequence_start_frame_spin.valueChanged.connect(self._refresh_video_sequence_preview)
        self.video_panel.sequence_start_time_spin.valueChanged.connect(self._refresh_video_sequence_preview)
        self.video_panel.sequence_end_time_spin.valueChanged.connect(self._refresh_video_sequence_preview)
        self.video_panel.sequence_range_mode_combo.currentTextChanged.connect(self._refresh_video_sequence_preview)
        self.video_panel.fps_combo.currentTextChanged.connect(self._refresh_video_sequence_preview)
        self.video_panel.sequence_clip_preview.clip_range_changed.connect(
            self._on_sequence_clip_range_changed
        )
        self.edit_panel.source_loaded.connect(self._on_edit_source_loaded)
        self.edit_panel.set_duration_probe(self._probe_edit_clip_duration)
        self.edit_panel.assemble_editor.sync_requested.connect(
            lambda: self.edit_panel.sync_from_drop_files(self.drop_area.get_files())
        )
        self.edit_segment_bar.mode_changed.connect(self.edit_panel.set_submode_index)
        self.edit_panel.assemble_mode_requested.connect(
            lambda: self.edit_segment_bar.set_current_index(1)
        )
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

        # Job monitor panel
        jobs_panel = QFrame()
        jobs_panel.setStyleSheet("""
            QFrame {
                background: #1b1b1b;
                border-radius: 10px;
            }
            QTreeWidget {
                background: #191919;
                border: 1px solid #2d2d2d;
                border-radius: 8px;
                color: #d7d7d7;
                outline: none;
                font-size: 12px;
            }
            QHeaderView::section {
                background: #222;
                color: #a7afba;
                border: none;
                border-bottom: 1px solid #2f2f2f;
                padding: 6px 8px;
                font-size: 11px;
                font-weight: 600;
            }
            QTreeWidget::item {
                height: 24px;
            }
            QTreeWidget::item:selected {
                background: #2b3442;
            }
        """)
        jobs_layout = QVBoxLayout(jobs_panel)
        jobs_layout.setContentsMargins(12, 10, 12, 10)
        jobs_layout.setSpacing(8)

        jobs_header = QHBoxLayout()
        jobs_header.setContentsMargins(0, 0, 0, 0)
        jobs_header.setSpacing(8)

        jobs_label = QLabel("Jobs")
        jobs_label.setStyleSheet("color: #aeb6c2; font-size: 12px; font-weight: 600;")
        jobs_header.addWidget(jobs_label)
        jobs_header.addStretch()

        self.jobs_summary_label = QLabel("Idle")
        self.jobs_summary_label.setStyleSheet("color: #7e8794; font-size: 11px;")
        jobs_header.addWidget(self.jobs_summary_label)
        jobs_layout.addLayout(jobs_header)

        self.jobs_tree = QTreeWidget()
        self.jobs_tree.setColumnCount(3)
        self.jobs_tree.setHeaderLabels(["File", "Status", "Progress"])
        self.jobs_tree.setRootIsDecorated(False)
        self.jobs_tree.setAlternatingRowColors(False)
        self.jobs_tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.jobs_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.jobs_tree.customContextMenuRequested.connect(self._show_job_context_menu)
        self.jobs_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.jobs_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.jobs_tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        jobs_layout.addWidget(self.jobs_tree, 1)

        jobs_actions = QHBoxLayout()
        jobs_actions.setContentsMargins(0, 0, 0, 0)
        jobs_actions.setSpacing(8)

        jobs_btn_style = """
            QPushButton {
                background: #242424;
                border: 1px solid #343434;
                border-radius: 7px;
                color: #c0c7d2;
                padding: 6px 10px;
                font-size: 11px;
            }
            QPushButton:hover {
                background: #2e2e2e;
                color: #fff;
            }
        """

        self.retry_failed_btn = QPushButton("Retry Failed")
        self.retry_failed_btn.setStyleSheet(jobs_btn_style)
        self.retry_failed_btn.clicked.connect(self.retry_failed_jobs)
        jobs_actions.addWidget(self.retry_failed_btn)

        self.clear_jobs_btn = QPushButton("Clear List")
        self.clear_jobs_btn.setStyleSheet(jobs_btn_style)
        self.clear_jobs_btn.clicked.connect(self.clear_job_list)
        jobs_actions.addWidget(self.clear_jobs_btn)

        self.export_report_btn = QPushButton("Export Report")
        self.export_report_btn.setStyleSheet(jobs_btn_style)
        self.export_report_btn.clicked.connect(self.export_last_report)
        jobs_actions.addWidget(self.export_report_btn)

        jobs_actions.addStretch()
        jobs_layout.addLayout(jobs_actions)

        left_layout.addWidget(jobs_panel, 0)
        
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

        self.edit_panel = EditPanel()
        self.tab_widget.addTab(self.edit_panel, "Edit")
        
        right_layout.addWidget(self.tab_widget)

        self.edit_segment_bar = EditSegmentBar(["Cut Shots", "Assemble"])
        self.edit_segment_bar.setVisible(False)
        right_layout.addWidget(self.edit_segment_bar)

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
        
        self.open_action = QAction("Open Files...", self)
        self.open_action.setShortcut("Ctrl+O")
        self.open_action.triggered.connect(self.open_files)
        file_menu.addAction(self.open_action)
        
        self.open_folder_action = QAction("Open Folder...", self)
        self.open_folder_action.setShortcut("Ctrl+Shift+O")
        self.open_folder_action.triggered.connect(self.open_folder)
        file_menu.addAction(self.open_folder_action)

        file_menu.addSeparator()

        self.export_report_action = QAction("Export Last Report...", self)
        self.export_report_action.triggered.connect(self.export_last_report)
        file_menu.addAction(self.export_report_action)
        
        file_menu.addSeparator()
        
        self.exit_action = QAction("Exit", self)
        self.exit_action.setShortcut("Ctrl+Q")
        self.exit_action.triggered.connect(self.close)
        file_menu.addAction(self.exit_action)
        
        # Edit menu
        edit_menu = menubar.addMenu("Edit")
        
        self.clear_action = QAction("Clear All", self)
        self.clear_action.triggered.connect(self.clear_files)
        edit_menu.addAction(self.clear_action)

        self.settings_action = QAction("Settings...", self)
        self.settings_action.triggered.connect(self.open_settings)
        edit_menu.addAction(self.settings_action)
        
        # Presets menu - will be populated by _refresh_presets_menu
        presets_menu = menubar.addMenu("Presets")
        self._refresh_presets_menu()
        
        # Help menu
        help_menu = menubar.addMenu("Help")
        
        self.diagnostics_action = QAction("Diagnostics...", self)
        self.diagnostics_action.triggered.connect(self.open_diagnostics)
        help_menu.addAction(self.diagnostics_action)

        self.check_updates_action = QAction("Check for Updates...", self)
        self.check_updates_action.triggered.connect(self.check_for_updates_manual)
        help_menu.addAction(self.check_updates_action)

        help_menu.addSeparator()

        self.about_action = QAction("About", self)
        self.about_action.triggered.connect(self.show_about)
        help_menu.addAction(self.about_action)

        self._apply_diagnostics_visibility()
    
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
        for job_id in list(self._active_job_ids):
            record = self._job_records.get(job_id)
            if not record:
                continue
            if record.get("status") in {"pending", "running"}:
                record["status"] = "cancelled"
                record["message"] = "Cancelled by user"
                record["error"] = "Cancelled by user"
                self._update_job_row(job_id)
        self._active_job_ids.clear()
        if self._current_run_job_ids:
            self._last_report = self._build_last_report(self._current_run_job_ids)
        self._set_profile_locked(False)
        self._set_conversion_idle("Conversion stopped by user")

    def _convert_button_label(self) -> str:
        if hasattr(self, "tab_widget") and self.tab_widget.currentIndex() == 2:
            return "Run Edit"
        return "Convert"

    def _set_conversion_idle(self, message: str):
        """Return conversion UI controls to idle state with a status message."""
        self.stop_btn.setEnabled(False)
        self.convert_btn.setEnabled(True)
        self.convert_btn.setText(self._convert_button_label())
        self.progress_bar.setVisible(False)
        self.done_label.setVisible(False)
        self.statusbar.showMessage(message)
        self._refresh_jobs_summary()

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
                        if pattern.match(filename) and (Path(folder) / filename).is_file():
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

    def _on_input_files_changed(self, files: list):
        """Recognize sequences on import and refresh the input-dependent UI."""
        previous_files = getattr(self, "_input_files_snapshot", set())
        current_files = {str(Path(path)) for path in files}
        added_files = current_files - previous_files
        self._input_files_snapshot = current_files

        sequences = [
            group for group in self._group_image_sequences(files)
            if len(group["files"]) > 1 and re.search(r"\d+$", Path(group["files"][0]).stem)
        ]
        summaries = []
        for group in sequences:
            first = re.search(r"(\d+)$", Path(group["files"][0]).stem)
            last = re.search(r"(\d+)$", Path(group["files"][-1]).stem)
            summaries.append(
                f"{group['name']}: {len(group['files'])} frames ({first.group(1)}–{last.group(1)})"
            )
        self.drop_area.sequence_label.setText("\n".join(summaries))
        self.drop_area.sequence_label.setVisible(bool(sequences))

        self._auto_configure_import(files, added_files, sequences)

        self._media_probe_cache.clear()
        self._refresh_video_sequence_frame_defaults()
        if hasattr(self, "edit_panel"):
            self.edit_panel.sync_from_drop_files(files)

    def _auto_configure_import(self, files: list, added_files: set, sequences: list):
        """Choose defaults when a new kind of media is imported."""
        extensions = {Path(path).suffix.lower() for path in files}
        kind = None
        if extensions and extensions <= self.IMAGE_EXTENSIONS:
            if sequences:
                kind = "sequence"
            elif extensions == {".exr"}:
                kind = "exr"
            elif ".exr" not in extensions:
                kind = "stills"
            else:
                kind = "images"
        elif extensions and extensions <= self.VIDEO_EXTENSIONS:
            kind = "video"

        previous_kind = getattr(self, "_auto_import_kind", None)
        self._auto_import_kind = kind
        # Removing files, adding more of the same kind, and editing should
        # preserve the user's current workflow and conversion settings.
        if not added_files or kind is None or kind == previous_kind or self.tab_widget.currentIndex() == 2:
            return

        if kind == "video":
            self.video_panel.video_output_mode_combo.setCurrentText("Video File")
            self.tab_widget.setCurrentIndex(0)
            self.statusbar.showMessage("Video detected — video conversion selected")
            return

        panel = self.image_panel
        panel.image_output_mode_combo.setCurrentText(
            "Video (Sequence -> MP4)" if kind == "sequence" else "Image Files"
        )
        # Keep detection per file, so overrides and mixed source spaces work.
        panel.input_colorspace_combo.setCurrentText("Auto-detect")
        if kind == "sequence":
            panel.output_colorspace_combo.setCurrentText("sRGB - Display")
            message = "Image sequence detected — MP4 with ACES SDR viewing selected"
        elif kind == "exr":
            if all(self._detector.detect(path, settings=self.app_settings).colorspace == "Raw" for path in files):
                panel.image_format_combo.setCurrentText("EXR")
                panel.output_colorspace_combo.setCurrentText("Raw (No Conversion)")
                message = "EXR data maps detected — float output without color conversion selected"
            else:
                panel.image_format_combo.setCurrentText("JPEG")
                panel.output_colorspace_combo.setCurrentText("sRGB - Display")
                message = "EXR detected — JPEG with ACES SDR viewing selected"
        elif kind == "stills":
            panel.image_format_combo.setCurrentText("PNG")
            # Display-ready photos should retain their appearance without
            # applying an ACES rendering transform a second time.
            panel.output_colorspace_combo.setCurrentText("sRGB - Texture")
            depths = [self._detector._get_bit_depth(path) for path in files]
            panel.bit_depth_combo.setCurrentText("16-bit Integer" if any(d in (16, 32) for d in depths) else "8-bit")
            if all(self._detector.detect(path, settings=self.app_settings).colorspace == "Raw" for path in files):
                panel.output_colorspace_combo.setCurrentText("Raw (No Conversion)")
            message = "Still images detected — PNG image conversion selected"
        else:
            message = "Images detected — image conversion selected"

        self.tab_widget.setCurrentIndex(1)
        self.statusbar.showMessage(message)

    def _on_tab_changed(self, index: int):
        """Refresh panel state when switching tabs."""
        self._refresh_video_sequence_frame_defaults()
        is_edit = index == 2
        if hasattr(self, "edit_segment_bar"):
            self.edit_segment_bar.setVisible(is_edit)
        if is_edit and hasattr(self, "edit_panel"):
            self.convert_btn.setText("Run Edit")
            ffmpeg_path = (
                self.app_settings.get("tool_paths", {}).get("ffmpeg_path")
                or self.video_converter.ffmpeg_path
                or "ffmpeg"
            ).strip()
            self.edit_panel.set_ffmpeg_path(ffmpeg_path)
            self.edit_panel.set_preview_settings(self._build_preview_ocio_settings())
            self.edit_panel.sync_from_drop_files(self.drop_area.get_files())
            if hasattr(self, "edit_segment_bar"):
                self.edit_segment_bar.set_current_index(self.edit_panel.submode_index())
        elif hasattr(self, "convert_btn"):
            self.convert_btn.setText("Convert")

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

    def _build_preview_ocio_settings(self) -> dict:
        """OCIO settings dict for timeline preview display transform."""
        tool_paths = self.app_settings.get("tool_paths", {})
        ocio_path = (tool_paths.get("ocio_config_path") or "").strip()
        ocio_config = "Custom..." if ocio_path else "Bundled (App Default)"
        return {
            "ocio_config": ocio_config,
            "ocio_config_path": ocio_path,
            "oiio_python_path": tool_paths.get("oiio_python_path", ""),
        }

    def _video_mode_supports_clip(self) -> bool:
        """True when the video tab shows clip range / timeline controls."""
        if not hasattr(self, "video_panel"):
            return False
        mode = self.video_panel.video_output_mode_combo.currentText()
        return mode in ("Video File", "Image Sequence", "Audio Only (MP3)")

    def _probe_edit_clip_duration(self, path: str) -> float:
        media_info = self._get_cached_media_info(path)
        if media_info.get("error"):
            return 0.0
        return self._get_clip_duration_seconds(media_info)

    def _on_edit_source_loaded(self, path: str, duration: float):
        """Probe source duration and refresh the edit timeline."""
        if not path:
            return
        if duration <= 0:
            media_info = self._get_cached_media_info(path)
            duration = 0.0 if media_info.get("error") else self._get_clip_duration_seconds(media_info)
        self.edit_panel._source_duration = duration
        self.edit_panel._sync_viewer()

    def _on_sequence_clip_range_changed(self, *_args):
        """Update frame spinboxes when timeline in/out moves — without reloading filmstrip."""
        self._refresh_video_sequence_frame_defaults(reload_preview=False)

    def _refresh_video_sequence_preview(self, *_):
        """Update clip scrub preview from the first selected video."""
        if not hasattr(self, "video_panel"):
            return
        if not self._video_mode_supports_clip():
            return

        ffmpeg_path = (self.app_settings.get("ffmpeg_path") or self.video_converter.ffmpeg_path or "ffmpeg").strip()
        self.video_panel.sequence_clip_preview.set_ffmpeg_path(ffmpeg_path)

        first_video = self._get_first_input_video()
        if not first_video:
            self.video_panel.update_sequence_clip_preview(None, 0.0)
            return

        media_info = self._get_cached_media_info(first_video)
        duration = 0.0 if media_info.get("error") else self._get_clip_duration_seconds(media_info)
        is_sequence = self.video_panel.video_output_mode_combo.currentText() == "Image Sequence"
        if is_sequence:
            self.video_panel.set_sequence_example_basename(Path(first_video).stem)
        self.video_panel.sequence_clip_preview.set_preview_settings(self._build_preview_ocio_settings())
        preview = self.video_panel.sequence_clip_preview
        if getattr(preview, "_source_path", None) != first_video:
            self.video_panel.update_sequence_clip_preview(first_video, duration)
        else:
            preview.set_preview_settings(self._build_preview_ocio_settings())
            preview.sync_from_panel()
            if is_sequence:
                self.video_panel._update_sequence_naming_preview()

    def _refresh_video_sequence_frame_defaults(self, *_args, reload_preview: bool = True):
        """Keep clip frame numbering aligned to clip length and fps."""
        if not hasattr(self, "video_panel"):
            return
        if not self._video_mode_supports_clip():
            return

        is_sequence = self.video_panel.video_output_mode_combo.currentText() == "Image Sequence"

        def _finish():
            self.video_panel.sync_sequence_timeline_from_panel()
            if is_sequence:
                self.video_panel._update_sequence_naming_preview()
            if reload_preview:
                self._refresh_video_sequence_preview()

        range_mode = self.video_panel.sequence_range_mode_combo.currentText()
        start_frame = max(1, self.video_panel.sequence_start_frame_spin.value())
        if start_frame != self.video_panel.sequence_start_frame_spin.value():
            self.video_panel.sequence_start_frame_spin.blockSignals(True)
            self.video_panel.sequence_start_frame_spin.setValue(start_frame)
            self.video_panel.sequence_start_frame_spin.blockSignals(False)

        if range_mode == "Frame Range":
            end_frame = max(start_frame, self.video_panel.sequence_end_frame_spin.value())
            if end_frame != self.video_panel.sequence_end_frame_spin.value():
                self.video_panel.sequence_end_frame_spin.blockSignals(True)
                self.video_panel.sequence_end_frame_spin.setValue(end_frame)
                self.video_panel.sequence_end_frame_spin.blockSignals(False)
            _finish()
            return

        first_video = self._get_first_input_video()
        if not first_video:
            self.video_panel.sequence_end_frame_spin.setValue(start_frame)
            _finish()
            return

        media_info = self._get_cached_media_info(first_video)
        if media_info.get("error"):
            self.video_panel.sequence_end_frame_spin.setValue(start_frame)
            _finish()
            return

        duration = self._get_clip_duration_seconds(media_info)
        if duration <= 0:
            self.video_panel.sequence_end_frame_spin.setValue(start_frame)
            _finish()
            return

        clip_duration = duration
        if range_mode == "Time Range (seconds)":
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
        _finish()

    @staticmethod
    def _detect_sequence_gaps(sequence_files: list[str]) -> list[int]:
        """Detect missing frame numbers for a numbered sequence list."""
        frame_numbers = []
        for file_path in sequence_files:
            match = re.search(r"(\d+)$", Path(file_path).stem)
            if match:
                frame_numbers.append(int(match.group(1)))

        if len(frame_numbers) < 2:
            return []

        frame_numbers = sorted(set(frame_numbers))
        missing = []
        for idx in range(len(frame_numbers) - 1):
            current_num = frame_numbers[idx]
            next_num = frame_numbers[idx + 1]
            if next_num > current_num + 1:
                missing.extend(range(current_num + 1, next_num))
        return missing

    def _run_preflight(
        self,
        files: list[str],
        job_type: JobType,
        settings: dict,
        sequence_groups: list[dict] | None = None,
    ) -> tuple[list[str], list[str]]:
        """Validate conversion setup before queue start."""
        errors: list[str] = []
        warnings: list[str] = []

        output_path = settings.get("output_path", "").strip()
        if output_path:
            try:
                Path(output_path).mkdir(parents=True, exist_ok=True)
            except Exception as exc:
                errors.append(f"Output folder is not writable: {exc}")

        ffmpeg_candidate = (settings.get("ffmpeg_path") or self.video_converter.ffmpeg_path or "ffmpeg").strip().strip("\"'")
        needs_ffmpeg = (
            job_type in {JobType.VIDEO, JobType.EDIT}
            or settings.get("image_output_mode") == "Video (Sequence -> MP4)"
        )
        if needs_ffmpeg:
            try:
                check = subprocess.run(
                    [ffmpeg_candidate, "-version"],
                    capture_output=True,
                    timeout=8,
                    env=build_external_tool_env(),
                    creationflags=windows_creation_flags(),
                )
                if check.returncode != 0:
                    errors.append("FFmpeg is not available or executable.")
            except Exception:
                errors.append("FFmpeg is not available or executable.")

        if job_type == JobType.VIDEO:
            range_mode = settings.get("sequence_range_mode", "Full Clip")
            if range_mode == "Time Range (seconds)":
                if float(settings.get("sequence_end_time", 0)) <= float(settings.get("sequence_start_time", 0)):
                    errors.append("Clip time range is invalid (End Time must be greater than Start Time).")
            elif range_mode == "Frame Range":
                if int(settings.get("sequence_end_frame", 0)) < int(settings.get("sequence_start_frame", 0)):
                    errors.append("Clip frame range is invalid (End Frame must be >= Start Frame).")
        else:
            if settings.get("image_output_mode") != "Video (Sequence -> MP4)":
                if not self.image_converter._ensure_oiio(settings):
                    errors.append("OpenImageIO is required for image conversion but is not available.")
                ocio_err = self.image_converter._ensure_ocio_config(settings)
                if ocio_err:
                    warnings.append(ocio_err)

        if sequence_groups:
            gap_policy = settings.get("sequence_gap_policy", "Continue")
            total_missing = 0
            for group in sequence_groups:
                missing = self._detect_sequence_gaps(group.get("files", []))
                total_missing += len(missing)
                if missing and gap_policy == "Fail":
                    name = group.get("name", "sequence")
                    errors.append(f"Sequence '{name}' has missing frames ({len(missing)} missing) and gap policy is Fail.")
            if total_missing > 0 and gap_policy != "Fail":
                warnings.append(
                    f"Detected {total_missing} missing frame(s) across selected sequences. "
                    f"Gap policy: {gap_policy}."
                )

        collision_policy = settings.get("collision_policy", "Increment Filename")
        if collision_policy not in {"Overwrite", "Skip Existing", "Increment Filename"}:
            errors.append(f"Unsupported collision policy: {collision_policy}")

        metadata_policy = settings.get("metadata_policy", "Preserve")
        if metadata_policy not in {"Preserve", "Strip"}:
            errors.append(f"Unsupported metadata policy: {metadata_policy}")

        if not files and job_type != JobType.EDIT:
            errors.append("No input files selected.")

        if job_type == JobType.EDIT:
            for msg in settings.get("_edit_validation_errors") or []:
                errors.append(msg)

        return errors, warnings

    def _set_profile_locked(self, locked: bool):
        """Lock profile-changing controls during queue processing."""
        if self._settings_locked == locked:
            return
        self._settings_locked = locked

        self.tab_widget.setEnabled(not locked)
        self.save_preset_btn.setEnabled(not locked)
        self.drop_area.setEnabled(not locked)

        for action_name in (
            "open_action",
            "open_folder_action",
            "clear_action",
            "settings_action",
            "export_report_action",
        ):
            action = getattr(self, action_name, None)
            if action:
                action.setEnabled(not locked)

    def _refresh_jobs_summary(self):
        """Update the short summary line for the jobs panel."""
        if not self._job_records:
            self.jobs_summary_label.setText("Idle")
            return

        totals = {"pending": 0, "running": 0, "completed": 0, "failed": 0, "cancelled": 0, "skipped": 0}
        for record in self._job_records.values():
            status = record.get("status", "pending")
            totals[status] = totals.get(status, 0) + 1

        self.jobs_summary_label.setText(
            f"P:{totals.get('pending', 0)} R:{totals.get('running', 0)} "
            f"C:{totals.get('completed', 0)} F:{totals.get('failed', 0)} "
            f"S:{totals.get('skipped', 0)} X:{totals.get('cancelled', 0)}"
        )

    def _add_job_row(self, job_id: str, input_path: str):
        """Create a jobs-tree row for a queued job."""
        filename = Path(input_path).name
        item = QTreeWidgetItem([filename, "Pending", "0%"])
        item.setData(0, Qt.ItemDataRole.UserRole, job_id)
        item.setToolTip(0, input_path)
        self.jobs_tree.addTopLevelItem(item)
        self._job_items[job_id] = item

    def _update_job_row(self, job_id: str):
        """Sync a jobs-tree row from record data."""
        item = self._job_items.get(job_id)
        record = self._job_records.get(job_id)
        if not item or not record:
            return

        status = record.get("status", "pending")
        progress = float(record.get("progress", 0.0))
        status_text = status.title()
        if status == "running":
            status_text = "Running"
        elif status == "completed":
            status_text = "Completed"
        elif status == "failed":
            status_text = "Failed"
        elif status == "cancelled":
            status_text = "Cancelled"
        elif status == "skipped":
            status_text = "Skipped"
        else:
            status_text = "Pending"

        item.setText(1, status_text)
        item.setText(2, f"{int(max(0.0, min(100.0, progress)))}%")

        status_colors = {
            "pending": "#8b8f99",
            "running": "#60a5fa",
            "completed": "#4ade80",
            "failed": "#fb7185",
            "cancelled": "#f59e0b",
            "skipped": "#a3e635",
        }
        color = status_colors.get(status, "#8b8f99")
        for col in range(3):
            item.setForeground(col, QBrush(QColor("#e6e6e6")))
        item.setForeground(1, QBrush(QColor(color)))
        if record.get("message"):
            item.setToolTip(1, record["message"])
            item.setToolTip(2, record["message"])

    def start_conversion(self):
        """Start the conversion process."""
        current_tab = self.tab_widget.currentIndex()
        if current_tab == 2:
            self._start_edit_workflow()
            return

        files = self.drop_area.get_files()
        if not files:
            self.statusbar.showMessage("No files to convert")
            return
        tool_paths = self.app_settings.get("tool_paths", {})
        conversion_policy = self.app_settings.get("conversion", {})
        strict_preflight = bool(conversion_policy.get("strict_preflight", True))

        if current_tab == 0:
            settings = self.video_panel.get_settings()
            settings["ffmpeg_path"] = tool_paths.get("ffmpeg_path") or self.video_converter.ffmpeg_path
            job_type = JobType.VIDEO
        else:
            settings = self.image_panel.get_settings()
            settings["color_detection"] = self.app_settings.get("color_detection", {})
            settings["colorspace_overrides"] = self.drop_area.get_colorspace_overrides()
            if not settings.get("oiio_python_path"):
                settings["oiio_python_path"] = tool_paths.get("oiio_python_path", "")
            use_custom_ocio = bool(tool_paths.get("use_custom_ocio", False))
            if use_custom_ocio and settings.get("ocio_config") != "Custom..." and tool_paths.get("ocio_config_path"):
                settings["ocio_config"] = "Custom..."
                settings["ocio_config_path"] = tool_paths.get("ocio_config_path", "")
            settings["ffmpeg_path"] = tool_paths.get("ffmpeg_path") or self.video_converter.ffmpeg_path
            job_type = JobType.IMAGE

        settings["collision_policy"] = conversion_policy.get("collision_policy", "Increment Filename")
        settings["sequence_gap_policy"] = conversion_policy.get("sequence_gap_policy", "Continue")
        settings["metadata_policy"] = conversion_policy.get("metadata_policy", "Preserve")

        sequence_groups = None
        if (
            current_tab == 1
            and settings.get("image_output_mode") == "Video (Sequence -> MP4)"
        ):
            sequence_groups = self._group_image_sequences(files)
            if not sequence_groups:
                self._set_conversion_idle("No image sequences found in selection")
                return

        preflight_errors, preflight_warnings = self._run_preflight(
            files=files,
            job_type=job_type,
            settings=settings,
            sequence_groups=sequence_groups,
        )
        if preflight_errors:
            QMessageBox.critical(
                self,
                "Preflight Failed",
                "Cannot start conversion:\n\n" + "\n".join(f"• {msg}" for msg in preflight_errors),
            )
            self.statusbar.showMessage("Preflight failed")
            return

        if preflight_warnings and strict_preflight:
            reply = QMessageBox.question(
                self,
                "Preflight Warnings",
                "Preflight found warnings:\n\n"
                + "\n".join(f"• {msg}" for msg in preflight_warnings)
                + "\n\nContinue anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                self.statusbar.showMessage("Conversion cancelled after preflight")
                return

        self._conversion_start_time = time.time()
        self._failed_jobs = []
        self._current_run_job_ids = []
        self._active_job_ids.clear()
        self._logger.info("Starting conversion of %s file(s)", len(files))
        self.done_label.setVisible(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        self.convert_btn.setEnabled(False)
        self.convert_btn.setText("Converting...")
        self.stop_btn.setEnabled(True)
        self.statusbar.showMessage("Converting...")
        self._set_profile_locked(True)

        # Clear pending queue jobs before adding this run
        self.job_queue.clear_all()

        if sequence_groups is not None:
            for group in sequence_groups:
                group_settings = settings.copy()
                group_settings["sequence_files"] = group["files"]
                group_settings["sequence_name"] = group["name"]
                job_id = self.job_queue.add_job(group["files"][0], job_type, group_settings)
                self._current_run_job_ids.append(job_id)
                self._active_job_ids.add(job_id)
                self._job_records[job_id] = {
                    "id": job_id,
                    "input_path": group["files"][0],
                    "input_name": Path(group["files"][0]).name,
                    "status": "pending",
                    "progress": 0.0,
                    "message": "",
                    "output_path": None,
                    "error": None,
                    "job_type": job_type.value,
                    "settings": group_settings.copy(),
                    "started_at": None,
                    "finished_at": None,
                    "sequence_name": group["name"],
                }
                self._add_job_row(job_id, group["files"][0])

            target_count = len(sequence_groups)
            target_label = "sequence(s)"
        else:
            for file_path in files:
                job_id = self.job_queue.add_job(file_path, job_type, settings)
                self._current_run_job_ids.append(job_id)
                self._active_job_ids.add(job_id)
                self._job_records[job_id] = {
                    "id": job_id,
                    "input_path": file_path,
                    "input_name": Path(file_path).name,
                    "status": "pending",
                    "progress": 0.0,
                    "message": "",
                    "output_path": None,
                    "error": None,
                    "job_type": job_type.value,
                    "settings": settings.copy(),
                    "started_at": None,
                    "finished_at": None,
                }
                self._add_job_row(job_id, file_path)

            target_count = len(files)
            target_label = "file(s)"

        self._refresh_jobs_summary()
        self.job_queue.start()
        self.statusbar.showMessage(f"Converting {target_count} {target_label}...")

    def _start_edit_workflow(self):
        """Run cut-shots or assemble workflow from the Edit tab."""
        ffmpeg_path = (
            self.app_settings.get("tool_paths", {}).get("ffmpeg_path")
            or self.video_converter.ffmpeg_path
            or "ffmpeg"
        ).strip()
        self.edit_panel.set_ffmpeg_path(ffmpeg_path)
        self.edit_converter.set_ffmpeg_path(ffmpeg_path)
        self.edit_panel.set_preview_settings(self._build_preview_ocio_settings())

        validation_errors = self.edit_panel.validate()
        settings = {
            "ffmpeg_path": ffmpeg_path,
            "_edit_validation_errors": validation_errors,
        }
        preflight_errors, preflight_warnings = self._run_preflight(
            files=[],
            job_type=JobType.EDIT,
            settings=settings,
        )
        if preflight_errors:
            QMessageBox.critical(
                self,
                "Preflight Failed",
                "Cannot start edit:\n\n" + "\n".join(f"• {msg}" for msg in preflight_errors),
            )
            self.statusbar.showMessage("Preflight failed")
            return

        conversion_policy = self.app_settings.get("conversion", {})
        strict_preflight = bool(conversion_policy.get("strict_preflight", True))
        if preflight_warnings and strict_preflight:
            reply = QMessageBox.question(
                self,
                "Preflight Warnings",
                "Preflight found warnings:\n\n"
                + "\n".join(f"• {msg}" for msg in preflight_warnings)
                + "\n\nContinue anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        self._conversion_start_time = time.time()
        self._failed_jobs = []
        self._current_run_job_ids = []
        self._active_job_ids.clear()
        self.done_label.setVisible(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        self.convert_btn.setEnabled(False)
        self.convert_btn.setText("Editing...")
        self.stop_btn.setEnabled(True)
        self.statusbar.showMessage("Running edit...")
        self._set_profile_locked(True)
        self.job_queue.clear_all()

        workflow = self.edit_panel.get_workflow_mode()
        if workflow == "cut":
            job_settings_list = self.edit_panel.build_cut_jobs()
            for job_settings in job_settings_list:
                job_settings["ffmpeg_path"] = ffmpeg_path
                source = job_settings.get("edit_source_path") or self.edit_panel._source_path
                job_id = self.job_queue.add_job(source, JobType.EDIT, job_settings)
                self._current_run_job_ids.append(job_id)
                self._active_job_ids.add(job_id)
                shot_name = job_settings.get("edit_shot", {}).get("name", "shot")
                self._job_records[job_id] = {
                    "id": job_id,
                    "input_path": source,
                    "input_name": f"{shot_name} ← {Path(source).name}",
                    "status": "pending",
                    "progress": 0.0,
                    "message": "",
                    "output_path": None,
                    "error": None,
                    "job_type": JobType.EDIT.value,
                    "settings": job_settings.copy(),
                    "started_at": None,
                    "finished_at": None,
                }
                self._add_job_row(job_id, source)
            target_count = len(job_settings_list)
            target_label = "shot(s)"
        else:
            assemble_settings = self.edit_panel.get_assemble_settings()
            assemble_settings["ffmpeg_path"] = ffmpeg_path
            clips = assemble_settings.get("assemble_clips") or []
            first_clip = clips[0]
            job_id = self.job_queue.add_job(first_clip, JobType.EDIT, assemble_settings)
            self._current_run_job_ids.append(job_id)
            self._active_job_ids.add(job_id)
            self._job_records[job_id] = {
                "id": job_id,
                "input_path": first_clip,
                "input_name": f"Assemble {len(clips)} clips",
                "status": "pending",
                "progress": 0.0,
                "message": "",
                "output_path": None,
                "error": None,
                "job_type": JobType.EDIT.value,
                "settings": assemble_settings.copy(),
                "started_at": None,
                "finished_at": None,
            }
            self._add_job_row(job_id, first_clip)
            target_count = 1
            target_label = "assemble job"

        self._refresh_jobs_summary()
        self.job_queue.start()
        self.statusbar.showMessage(f"Editing {target_count} {target_label}...")

    def _emit_job_started(self, job):
        """Emit job-start signal (called from worker thread)."""
        payload = {
            "id": job.id,
            "filename": Path(job.input_path).name,
            "input_path": job.input_path,
            "progress": float(job.progress),
            "message": job.status_message,
            "started_at": job.start_time,
        }
        self.signals.job_started.emit(payload)

    def _emit_progress(self, job):
        """Emit progress signals (called from worker thread)."""
        overall = self.job_queue.get_overall_progress()
        self.signals.progress_updated.emit(overall, job.status_message)
        payload = {
            "id": job.id,
            "filename": Path(job.input_path).name,
            "progress": float(job.progress),
            "message": job.status_message,
        }
        self.signals.job_progress.emit(payload)

    def _emit_job_complete(self, job):
        """Emit job-complete signal (called from worker thread)."""
        payload = {
            "id": job.id,
            "filename": Path(job.input_path).name,
            "input_path": job.input_path,
            "success": job.status in {JobStatus.COMPLETED, JobStatus.SKIPPED},
            "status": job.status.value,
            "message": job.status_message,
            "error": job.error or "",
            "output_path": job.output_path,
            "progress": float(job.progress),
            "started_at": job.start_time,
            "finished_at": job.end_time,
        }
        self.signals.job_completed.emit(payload)

    def _on_progress_updated(self, progress, message):
        """Handle global progress update (main thread)."""
        self.progress_bar.setValue(int(progress))
        self.statusbar.showMessage(message)

    def _on_job_started(self, payload: dict):
        """Handle job-start event (main thread)."""
        job_id = payload.get("id")
        record = self._job_records.get(job_id)
        if not record:
            return
        record["status"] = "running"
        record["progress"] = max(record.get("progress", 0.0), float(payload.get("progress", 0.0)))
        record["message"] = payload.get("message") or "Running"
        record["started_at"] = payload.get("started_at") or time.time()
        self._update_job_row(job_id)
        self._refresh_jobs_summary()

    def _on_job_progress(self, payload: dict):
        """Handle job-progress event (main thread)."""
        job_id = payload.get("id")
        record = self._job_records.get(job_id)
        if not record:
            return
        record["progress"] = float(payload.get("progress", record.get("progress", 0.0)))
        record["message"] = payload.get("message") or record.get("message", "")
        if record.get("status") == "pending":
            record["status"] = "running"
        self._update_job_row(job_id)

    def _on_job_completed(self, payload: dict):
        """Handle job completion (main thread)."""
        job_id = payload.get("id")
        filename = payload.get("filename", "Unknown")
        status = payload.get("status", "completed")
        message = payload.get("message") or ""
        error_text = payload.get("error") or ""
        output_path = payload.get("output_path")

        record = self._job_records.get(job_id)
        if record:
            record["status"] = status
            record["progress"] = 100.0 if status in {"completed", "skipped"} else float(payload.get("progress", 0.0))
            record["message"] = message
            record["error"] = error_text or None
            record["output_path"] = output_path
            record["finished_at"] = payload.get("finished_at") or time.time()
            self._update_job_row(job_id)

        if status == "completed":
            self.statusbar.showMessage(f"✓ Completed: {filename}")
        elif status == "skipped":
            self.statusbar.showMessage(f"↷ Skipped: {filename} (already exists)")
        elif status == "cancelled":
            self.statusbar.showMessage(f"⚑ Cancelled: {filename}")
        else:
            self._failed_jobs.append((filename, error_text or message or "Unknown error"))
            self.statusbar.showMessage(f"✗ Failed: {filename} - {error_text or message}")

        self._active_job_ids.discard(job_id)
        self._refresh_jobs_summary()

    def _build_last_report(self, run_job_ids: list[str]) -> dict:
        """Build report payload for the latest conversion run."""
        finished_at = time.time()
        started_at = self._conversion_start_time or finished_at

        jobs_data = []
        for job_id in run_job_ids:
            record = self._job_records.get(job_id)
            if not record:
                continue
            jobs_data.append(
                {
                    "job_id": record.get("id"),
                    "input_path": record.get("input_path"),
                    "status": record.get("status"),
                    "output_path": record.get("output_path"),
                    "error": record.get("error"),
                    "message": record.get("message"),
                    "progress": round(float(record.get("progress", 0.0)), 2),
                    "started_at": record.get("started_at"),
                    "finished_at": record.get("finished_at"),
                }
            )

        summary = {
            "total": len(jobs_data),
            "completed": sum(1 for j in jobs_data if j["status"] == "completed"),
            "failed": sum(1 for j in jobs_data if j["status"] == "failed"),
            "cancelled": sum(1 for j in jobs_data if j["status"] == "cancelled"),
            "skipped": sum(1 for j in jobs_data if j["status"] == "skipped"),
        }

        return {
            "app_version": QApplication.applicationVersion(),
            "started_at": started_at,
            "finished_at": finished_at,
            "elapsed_seconds": max(0.0, finished_at - started_at),
            "summary": summary,
            "jobs": jobs_data,
        }

    def _on_queue_completed(self):
        """Handle queue completion (main thread)."""
        self.progress_bar.setValue(100)
        self.convert_btn.setEnabled(True)
        self.convert_btn.setText(self._convert_button_label())
        self.stop_btn.setEnabled(False)
        self._set_profile_locked(False)
        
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
            f"Done! {stats.completed_jobs} completed, {stats.skipped_jobs} skipped, "
            f"{stats.failed_jobs} failed, {stats.cancelled_jobs} cancelled"
        )
        self._refresh_jobs_summary()
        self._last_report = self._build_last_report(self._current_run_job_ids)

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
                "use_custom_ocio": False,
                "oiio_python_path": "",
            },
            "conversion": {
                "collision_policy": "Increment Filename",
                "sequence_gap_policy": "Continue",
                "metadata_policy": "Preserve",
                "strict_preflight": True,
            },
            "diagnostics": {
                "show_diagnostics_menu": True,
                "check_updates_on_startup": False,
                "update_feed_url": "",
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
                if (
                    "use_custom_ocio" not in data.get("tool_paths", {})
                    and defaults["tool_paths"].get("ocio_config_path")
                ):
                    # Backward compatibility for pre-toggle settings.
                    defaults["tool_paths"]["use_custom_ocio"] = True
                defaults["conversion"] = {
                    **defaults["conversion"],
                    **data.get("conversion", {}),
                }
                defaults["diagnostics"] = {
                    **defaults["diagnostics"],
                    **data.get("diagnostics", {}),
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
        use_custom_ocio = bool(tool_paths.get("use_custom_ocio", False))
        if not use_custom_ocio and ocio_config_path:
            # Backward compatibility with older settings files.
            use_custom_ocio = True

        if use_custom_ocio and ocio_config_path and Path(ocio_config_path).exists():
            os.environ["OCIO"] = ocio_config_path
        else:
            bundled_ocio = get_bundled_ocio_config_path()
            if bundled_ocio is not None:
                os.environ["OCIO"] = str(bundled_ocio)
            elif use_custom_ocio and ocio_config_path:
                self._logger.warning("Custom OCIO config not found: %s", ocio_config_path)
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
            conversion_settings=self.app_settings.get("conversion", {}),
            diagnostics_settings=self.app_settings.get("diagnostics", {}),
            parent=self,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            updated = dialog.get_settings()
            self.app_settings["color_detection"] = updated.get("color_detection", {})
            self.app_settings["tool_paths"] = updated.get("tool_paths", {})
            self.app_settings["conversion"] = updated.get("conversion", {})
            self.app_settings["diagnostics"] = updated.get("diagnostics", {})
            self._apply_tool_paths_from_settings()
            self._save_settings()
            self.drop_area.refresh_colorspace_indicators()
            self._apply_diagnostics_visibility()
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
        if "audio_bitrate_kbps" in settings and hasattr(panel, "audio_bitrate_combo"):
            panel.audio_bitrate_combo.setCurrentText(str(settings["audio_bitrate_kbps"]))
        if "audio_sample_rate" in settings and hasattr(panel, "audio_sample_rate_combo"):
            panel.audio_sample_rate_combo.setCurrentText(str(settings["audio_sample_rate"]))
        if "audio_channels" in settings and hasattr(panel, "audio_channels_combo"):
            panel.audio_channels_combo.setCurrentText(str(settings["audio_channels"]))
        if "audio_loudnorm" in settings and hasattr(panel, "audio_loudnorm_check"):
            panel.audio_loudnorm_check.setChecked(bool(settings["audio_loudnorm"]))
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
        if "custom_width" in settings and hasattr(panel, "video_custom_width_spin"):
            panel.video_custom_width_spin.setValue(int(settings["custom_width"]))
        if "custom_height" in settings and hasattr(panel, "video_custom_height_spin"):
            panel.video_custom_height_spin.setValue(int(settings["custom_height"]))
        if "scaling_mode" in settings and hasattr(panel, "video_scaling_mode_combo"):
            panel.video_scaling_mode_combo.setCurrentText(str(settings["scaling_mode"]))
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
        if "sequence_frame_padding" in settings:
            padding = int(settings["sequence_frame_padding"])
            for i in range(panel.sequence_frame_padding_combo.count()):
                if panel.sequence_frame_padding_combo.itemText(i).startswith(f"{padding} "):
                    panel.sequence_frame_padding_combo.setCurrentIndex(i)
                    break
        if "sequence_filename_template" in settings:
            panel.sequence_filename_template_edit.setText(settings["sequence_filename_template"])
        if "sequence_preview_display" in settings:
            panel.sequence_preview_display_combo.setCurrentText(settings["sequence_preview_display"])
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
            ocio_config_name = settings["ocio_config"]
            if ocio_config_name == "ACES 1.3 (System Default)":
                ocio_config_name = "Bundled (App Default)"
            panel.ocio_config_combo.setCurrentText(ocio_config_name)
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
        if "sequence_video_resolution" in settings and hasattr(panel, "sequence_video_resolution_combo"):
            panel.sequence_video_resolution_combo.setCurrentText(str(settings["sequence_video_resolution"]))
        if "sequence_video_custom_width" in settings and hasattr(panel, "sequence_video_custom_width_spin"):
            panel.sequence_video_custom_width_spin.setValue(int(settings["sequence_video_custom_width"]))
        if "sequence_video_custom_height" in settings and hasattr(panel, "sequence_video_custom_height_spin"):
            panel.sequence_video_custom_height_spin.setValue(int(settings["sequence_video_custom_height"]))
        if "sequence_video_scaling_mode" in settings and hasattr(panel, "sequence_video_scaling_mode_combo"):
            panel.sequence_video_scaling_mode_combo.setCurrentText(str(settings["sequence_video_scaling_mode"]))
        if "sequence_video_pad_color" in settings and hasattr(panel, "sequence_video_pad_color_edit"):
            panel.sequence_video_pad_color_edit.setText(str(settings["sequence_video_pad_color"]))
        if "image_scale_percent" in settings and hasattr(panel, "image_scale_percent_spin"):
            panel.image_scale_percent_spin.setValue(int(settings["image_scale_percent"]))
        if "image_resample_filter" in settings and hasattr(panel, "image_resample_filter_combo"):
            panel.image_resample_filter_combo.setCurrentText(str(settings["image_resample_filter"]))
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

    def _selected_job_id(self) -> str | None:
        """Return selected job id from the jobs tree."""
        item = self.jobs_tree.currentItem()
        if not item:
            return None
        return item.data(0, Qt.ItemDataRole.UserRole)

    def _show_job_context_menu(self, pos):
        """Open context menu for job-row actions."""
        item = self.jobs_tree.itemAt(pos)
        if not item:
            return
        job_id = item.data(0, Qt.ItemDataRole.UserRole)
        record = self._job_records.get(job_id, {})

        menu = QMenu(self.jobs_tree)
        retry_action = menu.addAction("Retry Job")
        cancel_action = menu.addAction("Cancel Job")
        open_output_action = menu.addAction("Open Output Folder")
        copy_error_action = menu.addAction("Copy Error")

        status = record.get("status", "pending")
        retry_action.setEnabled(status in {"failed", "cancelled"})
        cancel_action.setEnabled(status in {"pending", "running"})
        open_output_action.setEnabled(bool(record.get("output_path")))
        copy_error_action.setEnabled(bool(record.get("error")))

        selected = menu.exec(self.jobs_tree.mapToGlobal(pos))
        if not selected:
            return

        if selected == retry_action:
            self._retry_job(job_id)
        elif selected == cancel_action:
            self._cancel_job(job_id)
        elif selected == open_output_action:
            self._open_job_output_folder(job_id)
        elif selected == copy_error_action:
            self._copy_job_error(job_id)

    def _retry_job(self, job_id: str):
        """Retry a single failed/cancelled job."""
        if self.job_queue.is_running():
            QMessageBox.information(self, "Queue Running", "Retry is available after the current queue completes.")
            return

        record = self._job_records.get(job_id)
        if not record:
            return
        if record.get("status") not in {"failed", "cancelled"}:
            return

        self.job_queue.clear_all()
        settings = (record.get("settings") or {}).copy()
        job_type = JobType(record.get("job_type", JobType.VIDEO.value))
        new_job_id = self.job_queue.add_job(record.get("input_path", ""), job_type, settings)

        self._current_run_job_ids = [new_job_id]
        self._active_job_ids = {new_job_id}
        self._conversion_start_time = time.time()
        self._failed_jobs = []

        self._job_records[new_job_id] = {
            **record,
            "id": new_job_id,
            "status": "pending",
            "progress": 0.0,
            "message": "",
            "output_path": None,
            "error": None,
            "started_at": None,
            "finished_at": None,
        }
        self._add_job_row(new_job_id, record.get("input_path", ""))
        self._update_job_row(new_job_id)
        self._refresh_jobs_summary()

        self.done_label.setVisible(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        self.convert_btn.setEnabled(False)
        self.convert_btn.setText("Converting...")
        self.stop_btn.setEnabled(True)
        self.statusbar.showMessage("Retrying job...")
        self._set_profile_locked(True)
        self.job_queue.start()

    def retry_failed_jobs(self):
        """Retry all failed/cancelled jobs from the job list."""
        if self.job_queue.is_running():
            QMessageBox.information(self, "Queue Running", "Wait for the current queue to finish first.")
            return

        failed_records = [
            record for record in self._job_records.values()
            if record.get("status") in {"failed", "cancelled"}
        ]
        if not failed_records:
            self.statusbar.showMessage("No failed jobs to retry")
            return

        self.job_queue.clear_all()
        self._current_run_job_ids = []
        self._active_job_ids.clear()
        self._failed_jobs = []
        self._conversion_start_time = time.time()

        for record in failed_records:
            settings = (record.get("settings") or {}).copy()
            job_type = JobType(record.get("job_type", JobType.VIDEO.value))
            job_id = self.job_queue.add_job(record.get("input_path", ""), job_type, settings)
            self._current_run_job_ids.append(job_id)
            self._active_job_ids.add(job_id)
            self._job_records[job_id] = {
                **record,
                "id": job_id,
                "status": "pending",
                "progress": 0.0,
                "message": "",
                "output_path": None,
                "error": None,
                "started_at": None,
                "finished_at": None,
            }
            self._add_job_row(job_id, record.get("input_path", ""))
            self._update_job_row(job_id)

        self._refresh_jobs_summary()
        self.done_label.setVisible(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        self.convert_btn.setEnabled(False)
        self.convert_btn.setText("Converting...")
        self.stop_btn.setEnabled(True)
        self.statusbar.showMessage(f"Retrying {len(failed_records)} job(s)...")
        self._set_profile_locked(True)
        self.job_queue.start()

    def _cancel_job(self, job_id: str):
        """Cancel a pending/running job."""
        if not job_id:
            return
        if self.job_queue.cancel_job(job_id):
            record = self._job_records.get(job_id)
            if record:
                record["status"] = "cancelled"
                record["message"] = "Cancelled by user"
                record["error"] = "Cancelled by user"
                self._update_job_row(job_id)
            self._refresh_jobs_summary()
            self.statusbar.showMessage("Job cancelled")

    def _open_job_output_folder(self, job_id: str):
        """Open folder containing output for a completed job."""
        record = self._job_records.get(job_id)
        if not record:
            return
        output_path = record.get("output_path")
        if not output_path:
            return
        output = Path(output_path)
        folder = output.parent if output.suffix else output
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _copy_job_error(self, job_id: str):
        """Copy a job's error message to clipboard."""
        record = self._job_records.get(job_id)
        if not record:
            return
        error_text = record.get("error") or record.get("message") or ""
        if not error_text:
            return
        QApplication.clipboard().setText(error_text)
        self.statusbar.showMessage("Copied error details")

    def clear_job_list(self):
        """Clear the jobs panel history."""
        if self.job_queue.is_running():
            QMessageBox.information(self, "Queue Running", "Stop conversion before clearing job history.")
            return
        self._job_records.clear()
        self._job_items.clear()
        self._current_run_job_ids = []
        self._active_job_ids.clear()
        self._last_report = {}
        self.jobs_tree.clear()
        self._refresh_jobs_summary()
        self.statusbar.showMessage("Cleared job history")

    def export_last_report(self):
        """Export the last conversion report in JSON or CSV format."""
        report = self._last_report or self._build_last_report(self._current_run_job_ids)
        if not report or not report.get("jobs"):
            QMessageBox.information(self, "No Report", "No conversion report is available yet.")
            return

        timestamp = time.strftime("%Y%m%d-%H%M%S")
        default_name = f"conversion-report-{timestamp}.json"
        file_path, selected_filter = QFileDialog.getSaveFileName(
            self,
            "Export Conversion Report",
            str(Path.home() / default_name),
            "JSON (*.json);;CSV (*.csv)",
        )
        if not file_path:
            return

        export_csv = file_path.lower().endswith(".csv") or "CSV" in selected_filter
        if export_csv and not file_path.lower().endswith(".csv"):
            file_path = f"{file_path}.csv"
        if not export_csv and not file_path.lower().endswith(".json"):
            file_path = f"{file_path}.json"

        try:
            if export_csv:
                with open(file_path, "w", newline="") as f:
                    writer = csv.DictWriter(
                        f,
                        fieldnames=[
                            "job_id",
                            "input_path",
                            "status",
                            "output_path",
                            "error",
                            "message",
                            "progress",
                            "started_at",
                            "finished_at",
                        ],
                    )
                    writer.writeheader()
                    for row in report.get("jobs", []):
                        writer.writerow(row)
            else:
                with open(file_path, "w") as f:
                    json.dump(report, f, indent=2)
            self.statusbar.showMessage(f"Report exported: {file_path}")
        except Exception as exc:
            QMessageBox.critical(self, "Export Failed", f"Could not export report:\n{exc}")

    def _apply_diagnostics_visibility(self):
        """Apply diagnostics-related visibility/toggle settings."""
        diagnostics = self.app_settings.get("diagnostics", {})
        show_menu = bool(diagnostics.get("show_diagnostics_menu", True))
        if hasattr(self, "diagnostics_action"):
            self.diagnostics_action.setVisible(show_menu)
        if hasattr(self, "check_updates_action"):
            self.check_updates_action.setVisible(show_menu)

    def _run_startup_checks(self):
        """Run startup checks after window initialization."""
        self._apply_diagnostics_visibility()
        diagnostics = self.app_settings.get("diagnostics", {})
        if diagnostics.get("check_updates_on_startup"):
            self._check_for_updates(silent=True)

    @staticmethod
    def _version_tuple(version_text: str) -> tuple:
        """Convert version text to tuple for comparison."""
        cleaned = (version_text or "").strip().lstrip("vV")
        parts = []
        for token in cleaned.split("."):
            number = "".join(ch for ch in token if ch.isdigit())
            parts.append(int(number) if number else 0)
        while len(parts) < 3:
            parts.append(0)
        return tuple(parts[:3])

    def _fetch_update_info(self) -> dict:
        """Fetch update metadata from configured URL."""
        diagnostics = self.app_settings.get("diagnostics", {})
        feed_url = diagnostics.get("update_feed_url", "").strip()
        if not feed_url:
            return {"ok": False, "error": "Update feed URL is not configured in Settings."}

        try:
            request = urllib.request.Request(feed_url, headers={"User-Agent": "Multi-Converter/0.1"})
            with urllib.request.urlopen(request, timeout=8) as response:
                payload = json.loads(response.read().decode("utf-8"))
            latest_version = str(payload.get("version", "")).strip()
            if not latest_version:
                return {"ok": False, "error": "Update feed did not include a 'version' field."}

            current_version = QApplication.applicationVersion() or "0.0.0"
            update_available = self._version_tuple(latest_version) > self._version_tuple(current_version)
            return {
                "ok": True,
                "current_version": current_version,
                "latest_version": latest_version,
                "download_url": payload.get("url", ""),
                "notes": payload.get("notes", ""),
                "update_available": update_available,
            }
        except urllib.error.URLError as exc:
            return {"ok": False, "error": f"Network error: {exc}"}
        except Exception as exc:
            return {"ok": False, "error": f"Update check failed: {exc}"}

    def _check_for_updates(self, silent: bool = False):
        """Check feed for newer app version."""
        info = self._fetch_update_info()
        self._latest_update_result = info

        if not info.get("ok"):
            if not silent:
                QMessageBox.warning(self, "Update Check", info.get("error", "Unable to check for updates."))
            return

        if info.get("update_available"):
            latest = info.get("latest_version")
            current = info.get("current_version")
            url = info.get("download_url", "")
            notes = info.get("notes", "")
            message = f"Current version: {current}\nLatest version: {latest}\n"
            if notes:
                message += f"\nNotes:\n{notes}\n"
            if url:
                message += f"\nDownload:\n{url}"
            QMessageBox.information(self, "Update Available", message)
        elif not silent:
            QMessageBox.information(
                self,
                "No Updates",
                f"You are up to date ({info.get('current_version')}).",
            )

    def check_for_updates_manual(self):
        """Manual update check from Help menu."""
        self._check_for_updates(silent=False)

    def open_diagnostics(self):
        """Open diagnostics panel dialog."""
        diagnostics_text = self._collect_diagnostics_text()

        dialog = FramelessDialog(self, title="Diagnostics")
        dialog.resize(900, 620)
        layout = dialog.content_layout
        layout.setSpacing(10)

        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setPlainText(diagnostics_text)
        text.setStyleSheet("""
            QPlainTextEdit {
                background: #151515;
                border: 1px solid #303030;
                border-radius: 8px;
                color: #d5dbe6;
                font-family: 'Consolas', 'Monaco', monospace;
                font-size: 12px;
                padding: 10px;
            }
        """)
        layout.addWidget(text, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        copy_btn = QPushButton("Copy")
        copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(text.toPlainText()))
        btn_row.addWidget(copy_btn)

        update_btn = QPushButton("Check Updates")
        update_btn.clicked.connect(self.check_for_updates_manual)
        btn_row.addWidget(update_btn)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dialog.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        dialog.exec()

    def _collect_diagnostics_text(self) -> str:
        """Collect a diagnostics snapshot for support/reporting."""
        tool_paths = self.app_settings.get("tool_paths", {})
        conversion = self.app_settings.get("conversion", {})
        diagnostics = self.app_settings.get("diagnostics", {})

        ffmpeg_bin = (tool_paths.get("ffmpeg_path") or self.video_converter.ffmpeg_path or "ffmpeg").strip().strip("\"'")
        ffmpeg_version = "Unavailable"
        try:
            result = subprocess.run(
                [ffmpeg_bin, "-version"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=8,
                env=build_external_tool_env(),
                creationflags=windows_creation_flags(),
            )
            if result.returncode == 0 and result.stdout:
                ffmpeg_version = result.stdout.splitlines()[0].strip()
        except Exception:
            pass

        use_custom_ocio = bool(tool_paths.get("use_custom_ocio", False))
        ocio_custom_path = tool_paths.get("ocio_config_path", "").strip()
        bundled_ocio = get_bundled_ocio_config_path()
        if use_custom_ocio and ocio_custom_path:
            ocio_path_display = ocio_custom_path
        elif bundled_ocio is not None:
            ocio_path_display = str(bundled_ocio)
        else:
            ocio_path_display = "(system/default)"

        queue_stats = self.job_queue.get_stats()
        lines = [
            "Multi-Converter Diagnostics",
            f"App Version: {QApplication.applicationVersion()}",
            f"Python: {sys.version.split()[0]}",
            f"Qt Platform: {QApplication.platformName()}",
            f"OS: {platform.platform()}",
            "",
            "Tools",
            f"FFmpeg Path: {ffmpeg_bin}",
            f"FFprobe Path: {self.video_converter.ffprobe_path}",
            f"OCIO Path: {ocio_path_display}",
            f"OIIO Path: {tool_paths.get('oiio_python_path', '') or '(python env)'}",
            f"FFmpeg Version: {ffmpeg_version}",
            "",
            "Policies",
            f"Collision: {conversion.get('collision_policy', 'Increment Filename')}",
            f"Sequence Gap: {conversion.get('sequence_gap_policy', 'Continue')}",
            f"Metadata: {conversion.get('metadata_policy', 'Preserve')}",
            f"Strict Preflight: {conversion.get('strict_preflight', True)}",
            "",
            "Diagnostics/Updates",
            f"Show Diagnostics Menu: {diagnostics.get('show_diagnostics_menu', True)}",
            f"Check Updates on Startup: {diagnostics.get('check_updates_on_startup', False)}",
            f"Update Feed URL: {diagnostics.get('update_feed_url', '') or '(not set)'}",
            "",
            "Queue",
            f"Total: {queue_stats.total_jobs}",
            f"Pending: {queue_stats.pending_jobs}",
            f"Running: {queue_stats.running_jobs}",
            f"Completed: {queue_stats.completed_jobs}",
            f"Skipped: {queue_stats.skipped_jobs}",
            f"Failed: {queue_stats.failed_jobs}",
            f"Cancelled: {queue_stats.cancelled_jobs}",
            "",
            f"Log File: {get_log_path()}",
        ]
        return "\n".join(lines)

    def closeEvent(self, event):
        if hasattr(self, "video_panel") and hasattr(self.video_panel, "sequence_clip_preview"):
            self.video_panel.sequence_clip_preview.stop_timeline_media()
        if hasattr(self, "edit_panel"):
            self.edit_panel.stop_timeline_media()
            self.edit_panel.assemble_editor.stop_playback()
        super().closeEvent(event)


class SettingsDialog(FramelessDialog):
    """Application settings dialog."""
    TOOLS_ROOT = Path.home() / ".config" / "multi-converter" / "tools"
    FFMPEG_INSTALL_DIR = TOOLS_ROOT / "ffmpeg-auto"
    DOWNLOAD_USER_AGENT = "Multi-Converter/0.1"

    def __init__(
        self,
        color_settings: dict,
        tool_paths: dict,
        conversion_settings: dict | None = None,
        diagnostics_settings: dict | None = None,
        parent=None,
    ):
        super().__init__(parent, title="Settings")
        self.setMinimumSize(900, 740)
        self._color_settings = color_settings.copy()
        self._tool_paths = tool_paths.copy()
        if "use_custom_ocio" not in self._tool_paths:
            self._tool_paths["use_custom_ocio"] = bool(self._tool_paths.get("ocio_config_path"))
        self._bundled_ocio_path = get_bundled_ocio_config_path()
        self._conversion_settings = (conversion_settings or {}).copy()
        self._diagnostics_settings = (diagnostics_settings or {}).copy()
        self._build_ui()
        self.update_tool_statuses()

    def _build_ui(self):
        extra = """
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
            QFrame {
                background: transparent;
                border: none;
            }
        """
        self._content_host.setStyleSheet(self._content_host.styleSheet() + extra)

        root = self.content_layout
        root.setContentsMargins(18, 8, 18, 14)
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
            self.ffmpeg_browse_btn,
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
            self.ocio_browse_btn,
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
            self.oiio_browse_btn,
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

        self.use_custom_ocio_check = QCheckBox("Use custom OCIO config")
        self.use_custom_ocio_check.setChecked(bool(self._tool_paths.get("use_custom_ocio", False)))
        tool_form.addRow(self._make_form_label("OCIO Mode", width=150), self.use_custom_ocio_check)

        bundled_hint = (
            f"Bundled default: {self._bundled_ocio_path}"
            if self._bundled_ocio_path is not None
            else "Bundled default config not found in app package."
        )
        self.ocio_default_hint = QLabel(bundled_hint)
        self.ocio_default_hint.setObjectName("sectionHint")
        tool_layout.addWidget(self.ocio_default_hint)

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

        conversion_frame = QFrame()
        conversion_layout = QVBoxLayout(conversion_frame)
        conversion_layout.setContentsMargins(0, 0, 0, 0)
        conversion_layout.setSpacing(10)

        conversion_title = QLabel("Conversion Policies")
        conversion_title.setObjectName("sectionTitle")
        conversion_layout.addWidget(conversion_title)

        conversion_hint = QLabel("Control collision handling, sequence gaps, metadata, and preflight strictness.")
        conversion_hint.setObjectName("sectionHint")
        conversion_layout.addWidget(conversion_hint)

        conversion_form = self._new_form_layout()
        conversion_layout.addLayout(conversion_form)

        self.collision_policy_combo = QComboBox()
        self.collision_policy_combo.addItems(["Increment Filename", "Overwrite", "Skip Existing"])
        self.collision_policy_combo.setCurrentText(
            self._conversion_settings.get("collision_policy", "Increment Filename")
        )
        conversion_form.addRow(self._make_form_label("Output collision"), self.collision_policy_combo)

        self.sequence_gap_policy_combo = QComboBox()
        self.sequence_gap_policy_combo.addItems(["Continue", "Hold Last", "Fail"])
        self.sequence_gap_policy_combo.setCurrentText(
            self._conversion_settings.get("sequence_gap_policy", "Continue")
        )
        conversion_form.addRow(self._make_form_label("Sequence gaps"), self.sequence_gap_policy_combo)

        self.metadata_policy_combo = QComboBox()
        self.metadata_policy_combo.addItems(["Preserve", "Strip"])
        self.metadata_policy_combo.setCurrentText(self._conversion_settings.get("metadata_policy", "Preserve"))
        conversion_form.addRow(self._make_form_label("Metadata"), self.metadata_policy_combo)

        self.strict_preflight_check = QCheckBox("Require warning confirmation before conversion start")
        self.strict_preflight_check.setChecked(bool(self._conversion_settings.get("strict_preflight", True)))
        self.strict_preflight_check.setStyleSheet("""
            QCheckBox {
                color: #cfd3db;
                font-size: 12px;
                spacing: 8px;
            }
            QCheckBox::indicator {
                width: 16px;
                height: 16px;
                border-radius: 3px;
                border: 1px solid #3b3b3b;
                background: #232323;
            }
            QCheckBox::indicator:checked {
                background: #4a9eff;
                border-color: #4a9eff;
            }
        """)
        conversion_layout.addWidget(self.strict_preflight_check)
        content_layout.addWidget(conversion_frame)

        diagnostics_frame = QFrame()
        diagnostics_layout = QVBoxLayout(diagnostics_frame)
        diagnostics_layout.setContentsMargins(0, 0, 0, 0)
        diagnostics_layout.setSpacing(10)

        diagnostics_title = QLabel("Diagnostics & Updates")
        diagnostics_title.setObjectName("sectionTitle")
        diagnostics_layout.addWidget(diagnostics_title)

        diagnostics_hint = QLabel("Expose diagnostics panel and optional startup update checks.")
        diagnostics_hint.setObjectName("sectionHint")
        diagnostics_layout.addWidget(diagnostics_hint)

        self.show_diagnostics_check = QCheckBox("Show Diagnostics entry in Help menu")
        self.show_diagnostics_check.setChecked(
            bool(self._diagnostics_settings.get("show_diagnostics_menu", True))
        )
        self.show_diagnostics_check.setStyleSheet(self.strict_preflight_check.styleSheet())
        diagnostics_layout.addWidget(self.show_diagnostics_check)

        self.check_updates_on_startup_check = QCheckBox("Check for updates on startup")
        self.check_updates_on_startup_check.setChecked(
            bool(self._diagnostics_settings.get("check_updates_on_startup", False))
        )
        self.check_updates_on_startup_check.setStyleSheet(self.strict_preflight_check.styleSheet())
        diagnostics_layout.addWidget(self.check_updates_on_startup_check)

        diagnostics_form = self._new_form_layout()
        diagnostics_layout.addLayout(diagnostics_form)

        self.update_feed_url_edit = QLineEdit(self._diagnostics_settings.get("update_feed_url", ""))
        self.update_feed_url_edit.setPlaceholderText("https://example.com/latest.json (optional)")
        diagnostics_form.addRow(self._make_form_label("Update feed URL"), self.update_feed_url_edit)

        content_layout.addWidget(diagnostics_frame)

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
        save_btn = buttons.button(QDialogButtonBox.StandardButton.Save)
        if save_btn is not None:
            save_btn.setProperty("primary", True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self.ffmpeg_path_edit.textChanged.connect(self.update_tool_statuses)
        self.ocio_path_edit.textChanged.connect(self.update_tool_statuses)
        self.oiio_path_edit.textChanged.connect(self.update_tool_statuses)
        self.use_custom_ocio_check.toggled.connect(self._on_custom_ocio_toggled)
        self._on_custom_ocio_toggled(self.use_custom_ocio_check.isChecked())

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
        return edit, browse_btn, status_dot, status_text

    def _set_status(self, dot: QLabel, text_label: QLabel, ok: bool, message: str):
        dot.setStyleSheet(f"color: {'#22c55e' if ok else '#ef4444'}; font-size: 14px;")
        text_label.setText(message)
        text_label.setStyleSheet(f"color: {'#86efac' if ok else '#fca5a5'}; font-size: 11px;")

    def _check_ffmpeg(self, value: str) -> tuple[bool, str]:
        entered = value.strip().strip("\"'")
        candidate = entered or (shutil.which("ffmpeg") or "")
        if not candidate:
            return False, "Not found"

        if entered and ("/" in entered or "\\" in entered) and not Path(entered).exists():
            return False, "Not found"

        try:
            result = subprocess.run(
                [candidate, "-version"],
                capture_output=True,
                timeout=8,
                env=build_external_tool_env(),
                creationflags=windows_creation_flags(),
            )
            if result.returncode != 0:
                return False, "Launch failed"
            return True, "Available"
        except subprocess.TimeoutExpired:
            return False, "Timeout"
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

    def _on_custom_ocio_toggled(self, enabled: bool):
        self.ocio_path_edit.setEnabled(enabled)
        self.ocio_browse_btn.setEnabled(enabled)
        self.update_tool_statuses()

    def update_tool_statuses(self):
        ffmpeg_ok, ffmpeg_msg = self._check_ffmpeg(self.ffmpeg_path_edit.text())
        self._set_status(self.ffmpeg_status_dot, self.ffmpeg_status_label, ffmpeg_ok, ffmpeg_msg)

        ocio_value = self.ocio_path_edit.text() if self.use_custom_ocio_check.isChecked() else ""
        ocio_ok, ocio_msg = self._check_ocio(ocio_value)
        if (
            not self.use_custom_ocio_check.isChecked()
            and ocio_ok
            and self._bundled_ocio_path is not None
        ):
            ocio_msg = "Bundled default"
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
            self.use_custom_ocio_check.setChecked(True)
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

        ffprobe_path = self._tool_paths.get("ffprobe_path", "").strip()
        if ffprobe_path and not Path(ffprobe_path).exists():
            ffprobe_path = ""

        use_custom_ocio = self.use_custom_ocio_check.isChecked()
        ocio_path = self.ocio_path_edit.text().strip() if use_custom_ocio else ""

        return {
            "tool_paths": {
                "ffmpeg_path": self.ffmpeg_path_edit.text().strip(),
                "ffprobe_path": ffprobe_path,
                "ocio_config_path": ocio_path,
                "use_custom_ocio": use_custom_ocio,
                "oiio_python_path": self.oiio_path_edit.text().strip(),
            },
            "conversion": {
                "collision_policy": self.collision_policy_combo.currentText(),
                "sequence_gap_policy": self.sequence_gap_policy_combo.currentText(),
                "metadata_policy": self.metadata_policy_combo.currentText(),
                "strict_preflight": self.strict_preflight_check.isChecked(),
            },
            "diagnostics": {
                "show_diagnostics_menu": self.show_diagnostics_check.isChecked(),
                "check_updates_on_startup": self.check_updates_on_startup_check.isChecked(),
                "update_feed_url": self.update_feed_url_edit.text().strip(),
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
