"""
Multi-Converter - Conversion Panel Widget
"""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QComboBox, QSpinBox, QCheckBox, QGroupBox,
    QFormLayout, QLineEdit, QPushButton, QFileDialog,
    QSlider, QFrame, QScrollArea
)
from PyQt6.QtCore import Qt


class ConversionPanel(QWidget):
    """Panel for conversion settings (video or image)."""
    
    # Compatibility rules: container -> (supported video codecs, supported audio codecs)
    CONTAINER_COMPAT = {
        "MP4": {
            "video": ["H.264 (libx264)", "H.265 (libx265)", "AV1 (libaom)", "AV1 (SVT-AV1)"],
            "audio": ["AAC", "MP3", "Copy", "No Audio"],
        },
        "WebM": {
            "video": ["VP9", "AV1 (libaom)", "AV1 (SVT-AV1)"],
            "audio": ["Opus", "Copy", "No Audio"],
        },
        "MKV": {
            "video": ["H.264 (libx264)", "H.265 (libx265)", "VP9", "AV1 (libaom)", "AV1 (SVT-AV1)"],
            "audio": ["AAC", "Opus", "MP3", "Copy", "No Audio"],
        },
        "MOV": {
            "video": ["H.264 (libx264)", "H.265 (libx265)"],
            "audio": ["AAC", "MP3", "Copy", "No Audio"],
        },
        "AVI": {
            "video": ["H.264 (libx264)"],
            "audio": ["MP3", "Copy", "No Audio"],
        },
    }
    
    def __init__(self, mode: str = "video"):
        super().__init__()
        self.mode = mode
        self.setup_ui()
    
    def setup_ui(self):
        """Set up the conversion panel UI."""
        # Scroll area for settings
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("""
            QScrollArea {
                border: none;
                background-color: transparent;
            }
        """)
        
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setSpacing(15)
        
        if self.mode == "video":
            self.setup_video_ui(layout)
        else:
            self.setup_image_ui(layout)
        
        layout.addStretch()
        scroll.setWidget(content)
        
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addWidget(scroll)
    
    def setup_video_ui(self, layout: QVBoxLayout):
        """Set up video conversion options."""
        # Output format group
        format_group = QGroupBox("Output Format")
        format_layout = QFormLayout(format_group)
        
        self.container_combo = QComboBox()
        self.container_combo.addItems(["MP4", "WebM", "MKV", "MOV", "AVI"])
        self.container_combo.currentTextChanged.connect(self.on_container_changed)
        format_layout.addRow("Container:", self.container_combo)
        
        self.codec_combo = QComboBox()
        self.codec_combo.addItems(["H.264 (libx264)", "H.265 (libx265)", "VP9", "AV1 (libaom)", "AV1 (SVT-AV1)"])
        format_layout.addRow("Video Codec:", self.codec_combo)
        
        self.audio_codec_combo = QComboBox()
        self.audio_codec_combo.addItems(["AAC", "Opus", "MP3", "Copy", "No Audio"])
        format_layout.addRow("Audio Codec:", self.audio_codec_combo)
        
        layout.addWidget(format_group)
        
        # Apply initial compatibility filter
        self.on_container_changed(self.container_combo.currentText())
        
        # Quality group
        quality_group = QGroupBox("Quality Settings")
        quality_layout = QFormLayout(quality_group)
        
        self.quality_mode_combo = QComboBox()
        self.quality_mode_combo.addItems(["CRF (Constant Quality)", "Bitrate", "Two-Pass"])
        self.quality_mode_combo.currentIndexChanged.connect(self.update_quality_widgets)
        quality_layout.addRow("Mode:", self.quality_mode_combo)
        
        # CRF slider
        crf_widget = QWidget()
        crf_layout = QHBoxLayout(crf_widget)
        crf_layout.setContentsMargins(0, 0, 0, 0)
        
        self.crf_slider = QSlider(Qt.Orientation.Horizontal)
        self.crf_slider.setRange(0, 51)
        self.crf_slider.setValue(23)
        self.crf_slider.valueChanged.connect(self.update_crf_label)
        crf_layout.addWidget(self.crf_slider)
        
        self.crf_label = QLabel("23")
        self.crf_label.setMinimumWidth(30)
        crf_layout.addWidget(self.crf_label)
        
        quality_layout.addRow("CRF:", crf_widget)
        
        # Bitrate
        self.bitrate_spin = QSpinBox()
        self.bitrate_spin.setRange(100, 100000)
        self.bitrate_spin.setValue(5000)
        self.bitrate_spin.setSuffix(" kbps")
        self.bitrate_spin.setEnabled(False)
        quality_layout.addRow("Bitrate:", self.bitrate_spin)
        
        # Preset
        self.preset_combo = QComboBox()
        self.preset_combo.addItems(["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"])
        self.preset_combo.setCurrentText("medium")
        quality_layout.addRow("Preset:", self.preset_combo)
        
        layout.addWidget(quality_group)
        
        # Resolution group
        resolution_group = QGroupBox("Resolution & Scaling")
        resolution_layout = QFormLayout(resolution_group)
        
        self.resolution_combo = QComboBox()
        self.resolution_combo.addItems(["Original", "4K (3840x2160)", "1440p (2560x1440)", "1080p (1920x1080)", "720p (1280x720)", "480p (854x480)", "Custom"])
        resolution_layout.addRow("Resolution:", self.resolution_combo)
        
        self.fps_combo = QComboBox()
        self.fps_combo.addItems(["Original", "60", "30", "24", "25", "29.97", "23.976"])
        resolution_layout.addRow("Frame Rate:", self.fps_combo)
        
        layout.addWidget(resolution_group)
        
        # Hardware acceleration group
        hw_group = QGroupBox("Hardware Acceleration")
        hw_layout = QFormLayout(hw_group)
        
        self.hw_accel_combo = QComboBox()
        self.hw_accel_combo.addItems(["None (CPU)", "NVIDIA NVENC", "AMD AMF", "Intel QSV", "VAAPI"])
        hw_layout.addRow("Encoder:", self.hw_accel_combo)
        
        layout.addWidget(hw_group)
        
        # Output path group
        output_group = QGroupBox("Output")
        output_layout = QFormLayout(output_group)
        
        output_widget = QWidget()
        output_h_layout = QHBoxLayout(output_widget)
        output_h_layout.setContentsMargins(0, 0, 0, 0)
        
        self.output_path = QLineEdit()
        self.output_path.setPlaceholderText("Same as source (default)")
        output_h_layout.addWidget(self.output_path)
        
        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self.browse_output)
        output_h_layout.addWidget(browse_btn)
        
        output_layout.addRow("Output Folder:", output_widget)
        
        self.suffix_edit = QLineEdit()
        self.suffix_edit.setPlaceholderText("_converted")
        output_layout.addRow("File Suffix:", self.suffix_edit)
        
        layout.addWidget(output_group)
    
    def setup_image_ui(self, layout: QVBoxLayout):
        """Set up image conversion options."""
        # Output format group
        format_group = QGroupBox("Output Format")
        format_layout = QFormLayout(format_group)
        
        self.image_format_combo = QComboBox()
        self.image_format_combo.addItems(["EXR", "JPEG", "PNG", "TIFF"])
        self.image_format_combo.currentTextChanged.connect(self.update_image_options)
        format_layout.addRow("Format:", self.image_format_combo)
        
        self.bit_depth_combo = QComboBox()
        self.bit_depth_combo.addItems(["16-bit Half Float", "32-bit Float", "8-bit", "16-bit Integer"])
        format_layout.addRow("Bit Depth:", self.bit_depth_combo)
        
        self.compression_combo = QComboBox()
        self.compression_combo.addItems(["ZIP", "PIZ", "DWAA", "DWAB", "None"])
        format_layout.addRow("Compression:", self.compression_combo)
        
        layout.addWidget(format_group)
        
        # Color management group
        color_group = QGroupBox("Color Management")
        color_layout = QFormLayout(color_group)
        
        self.input_colorspace_combo = QComboBox()
        self.input_colorspace_combo.addItems([
            "Auto-detect",
            "sRGB - Texture",
            "Linear Rec.709 (sRGB)",
            "ACEScg",
            "ACES2065-1",
            "Raw"
        ])
        color_layout.addRow("Input Color Space:", self.input_colorspace_combo)
        
        self.output_colorspace_combo = QComboBox()
        self.output_colorspace_combo.addItems([
            "ACEScg",
            "ACES2065-1",
            "sRGB - Texture",
            "Linear Rec.709 (sRGB)",
            "sRGB - Display",
            "Raw (No Conversion)"
        ])
        color_layout.addRow("Output Color Space:", self.output_colorspace_combo)
        
        self.ocio_config_combo = QComboBox()
        self.ocio_config_combo.addItems([
            "ACES 1.3 (System Default)",
            "Custom..."
        ])
        color_layout.addRow("OCIO Config:", self.ocio_config_combo)
        
        layout.addWidget(color_group)
        
        # EXR options group
        self.exr_group = QGroupBox("EXR Options")
        exr_layout = QFormLayout(self.exr_group)
        
        self.mipmap_check = QCheckBox("Generate Mipmaps")
        exr_layout.addRow(self.mipmap_check)
        
        self.tile_size_combo = QComboBox()
        self.tile_size_combo.addItems(["Scanline", "32x32", "64x64", "128x128", "256x256"])
        self.tile_size_combo.setCurrentText("64x64")
        exr_layout.addRow("Tile Size:", self.tile_size_combo)
        
        layout.addWidget(self.exr_group)
        
        # JPEG options group (hidden by default)
        self.jpeg_group = QGroupBox("JPEG Options")
        jpeg_layout = QFormLayout(self.jpeg_group)
        
        quality_widget = QWidget()
        quality_h_layout = QHBoxLayout(quality_widget)
        quality_h_layout.setContentsMargins(0, 0, 0, 0)
        
        self.jpeg_quality_slider = QSlider(Qt.Orientation.Horizontal)
        self.jpeg_quality_slider.setRange(1, 100)
        self.jpeg_quality_slider.setValue(95)
        self.jpeg_quality_slider.valueChanged.connect(self.update_jpeg_label)
        quality_h_layout.addWidget(self.jpeg_quality_slider)
        
        self.jpeg_quality_label = QLabel("95")
        self.jpeg_quality_label.setMinimumWidth(30)
        quality_h_layout.addWidget(self.jpeg_quality_label)
        
        jpeg_layout.addRow("Quality:", quality_widget)
        
        self.jpeg_group.setVisible(False)
        layout.addWidget(self.jpeg_group)
        
        # Quick presets
        presets_group = QGroupBox("Quick Presets")
        presets_layout = QVBoxLayout(presets_group)
        
        preset_btn_layout = QHBoxLayout()
        
        jpg_to_aces_btn = QPushButton("JPG → ACES EXR")
        jpg_to_aces_btn.clicked.connect(lambda: self.apply_preset("jpg_to_aces"))
        preset_btn_layout.addWidget(jpg_to_aces_btn)
        
        exr_to_srgb_btn = QPushButton("EXR → sRGB JPG")
        exr_to_srgb_btn.clicked.connect(lambda: self.apply_preset("exr_to_srgb"))
        preset_btn_layout.addWidget(exr_to_srgb_btn)
        
        tiff_to_aces_btn = QPushButton("TIFF → ACES EXR")
        tiff_to_aces_btn.clicked.connect(lambda: self.apply_preset("tiff_to_aces"))
        preset_btn_layout.addWidget(tiff_to_aces_btn)
        
        presets_layout.addLayout(preset_btn_layout)
        layout.addWidget(presets_group)
        
        # Output path group
        output_group = QGroupBox("Output")
        output_layout = QFormLayout(output_group)
        
        output_widget = QWidget()
        output_h_layout = QHBoxLayout(output_widget)
        output_h_layout.setContentsMargins(0, 0, 0, 0)
        
        self.image_output_path = QLineEdit()
        self.image_output_path.setPlaceholderText("Same as source (default)")
        output_h_layout.addWidget(self.image_output_path)
        
        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self.browse_output_image)
        output_h_layout.addWidget(browse_btn)
        
        output_layout.addRow("Output Folder:", output_widget)
        
        self.image_suffix_edit = QLineEdit()
        self.image_suffix_edit.setPlaceholderText("_converted")
        output_layout.addRow("File Suffix:", self.image_suffix_edit)
        
        layout.addWidget(output_group)
    
    def update_quality_widgets(self, index: int):
        """Update quality widgets based on mode selection."""
        is_crf = index == 0
        self.crf_slider.setEnabled(is_crf)
        self.bitrate_spin.setEnabled(not is_crf)
    
    def update_crf_label(self, value: int):
        """Update CRF label."""
        self.crf_label.setText(str(value))
    
    def update_jpeg_label(self, value: int):
        """Update JPEG quality label."""
        self.jpeg_quality_label.setText(str(value))
    
    def update_image_options(self, format_text: str):
        """Update visible options based on selected format."""
        is_exr = format_text == "EXR"
        is_jpeg = format_text == "JPEG"
        
        self.exr_group.setVisible(is_exr)
        self.jpeg_group.setVisible(is_jpeg)
        
        # Update bit depth options
        self.bit_depth_combo.clear()
        if is_exr:
            self.bit_depth_combo.addItems(["16-bit Half Float", "32-bit Float"])
        elif is_jpeg:
            self.bit_depth_combo.addItems(["8-bit"])
        else:
            self.bit_depth_combo.addItems(["8-bit", "16-bit Integer"])
    
    def on_container_changed(self, container: str):
        """Update codec options based on selected container."""
        if container not in self.CONTAINER_COMPAT:
            return
        
        compat = self.CONTAINER_COMPAT[container]
        
        # Save current selections
        current_video = self.codec_combo.currentText()
        current_audio = self.audio_codec_combo.currentText()
        
        # Update video codec options
        self.codec_combo.blockSignals(True)
        self.codec_combo.clear()
        self.codec_combo.addItems(compat["video"])
        
        # Restore selection if compatible, otherwise use first option
        if current_video in compat["video"]:
            self.codec_combo.setCurrentText(current_video)
        self.codec_combo.blockSignals(False)
        
        # Update audio codec options
        self.audio_codec_combo.blockSignals(True)
        self.audio_codec_combo.clear()
        self.audio_codec_combo.addItems(compat["audio"])
        
        # Restore selection if compatible, otherwise use first option
        if current_audio in compat["audio"]:
            self.audio_codec_combo.setCurrentText(current_audio)
        self.audio_codec_combo.blockSignals(False)
    
    def apply_preset(self, preset: str):
        """Apply a quick preset."""
        if preset == "jpg_to_aces":
            self.image_format_combo.setCurrentText("EXR")
            self.input_colorspace_combo.setCurrentText("sRGB - Texture")
            self.output_colorspace_combo.setCurrentText("ACEScg")
            self.bit_depth_combo.setCurrentText("16-bit Half Float")
        elif preset == "exr_to_srgb":
            self.image_format_combo.setCurrentText("JPEG")
            self.input_colorspace_combo.setCurrentText("ACEScg")
            self.output_colorspace_combo.setCurrentText("sRGB - Display")
        elif preset == "tiff_to_aces":
            self.image_format_combo.setCurrentText("EXR")
            self.input_colorspace_combo.setCurrentText("sRGB - Texture")
            self.output_colorspace_combo.setCurrentText("ACEScg")
            self.bit_depth_combo.setCurrentText("16-bit Half Float")
    
    def browse_output(self):
        """Browse for output folder (video)."""
        folder = QFileDialog.getExistingDirectory(self, "Select Output Folder")
        if folder:
            self.output_path.setText(folder)
    
    def browse_output_image(self):
        """Browse for output folder (image)."""
        folder = QFileDialog.getExistingDirectory(self, "Select Output Folder")
        if folder:
            self.image_output_path.setText(folder)
    
    def get_settings(self) -> dict:
        """Get current conversion settings."""
        if self.mode == "video":
            return {
                "container": self.container_combo.currentText(),
                "codec": self.codec_combo.currentText(),
                "audio_codec": self.audio_codec_combo.currentText(),
                "quality_mode": self.quality_mode_combo.currentText(),
                "crf": self.crf_slider.value(),
                "bitrate": self.bitrate_spin.value(),
                "preset": self.preset_combo.currentText(),
                "resolution": self.resolution_combo.currentText(),
                "fps": self.fps_combo.currentText(),
                "hw_accel": self.hw_accel_combo.currentText(),
                "output_path": self.output_path.text(),
                "suffix": self.suffix_edit.text() or "_converted"
            }
        else:
            return {
                "format": self.image_format_combo.currentText(),
                "bit_depth": self.bit_depth_combo.currentText(),
                "compression": self.compression_combo.currentText(),
                "input_colorspace": self.input_colorspace_combo.currentText(),
                "output_colorspace": self.output_colorspace_combo.currentText(),
                "ocio_config": self.ocio_config_combo.currentText(),
                "mipmap": self.mipmap_check.isChecked() if hasattr(self, 'mipmap_check') else False,
                "tile_size": self.tile_size_combo.currentText() if hasattr(self, 'tile_size_combo') else "Scanline",
                "jpeg_quality": self.jpeg_quality_slider.value() if hasattr(self, 'jpeg_quality_slider') else 95,
                "output_path": self.image_output_path.text(),
                "suffix": self.image_suffix_edit.text() or "_converted"
            }
