"""
Multi-Converter - Conversion Panel Widget
"""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QComboBox, QSpinBox, QDoubleSpinBox, QCheckBox, QGroupBox,
    QFormLayout, QLineEdit, QPushButton, QFileDialog,
    QSlider, QFrame, QScrollArea, QGridLayout
)
from PyQt6.QtCore import Qt


class SectionCard(QFrame):
    """Modern card-style section with accent bar."""
    
    def __init__(self, title: str, accent_color: str = "#4a9eff"):
        super().__init__()
        self.setStyleSheet(f"""
            SectionCard {{
                background: #1e1e1e;
                border: none;
                border-radius: 12px;
            }}
        """)
        
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)
        
        # Header with accent bar
        header = QWidget()
        header.setStyleSheet(f"background: transparent;")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(16, 14, 16, 10)
        header_layout.setSpacing(10)
        
        # Accent bar
        accent = QFrame()
        accent.setFixedSize(3, 18)
        accent.setStyleSheet(f"background: {accent_color}; border-radius: 1px;")
        header_layout.addWidget(accent)
        
        # Title
        title_label = QLabel(title)
        title_label.setStyleSheet("""
            font-size: 13px;
            font-weight: 600;
            color: #e0e0e0;
            letter-spacing: 0.5px;
        """)
        header_layout.addWidget(title_label)
        header_layout.addStretch()
        
        self.main_layout.addWidget(header)
        
        # Content area
        self.content = QWidget()
        self.content.setStyleSheet("background: transparent;")
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(16, 0, 16, 16)
        self.content_layout.setSpacing(12)
        
        self.main_layout.addWidget(self.content)
    
    def add_row(self, label_text: str, widget: QWidget):
        """Add a labeled row to the card."""
        row_widget = QWidget()
        row_widget.setStyleSheet("background: transparent;")

        row = QHBoxLayout(row_widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        
        label = QLabel(label_text)
        label.setStyleSheet("color: #888; font-size: 12px; min-width: 90px;")
        label.setFixedWidth(100)
        row.addWidget(label)
        
        row.addWidget(widget, 1)
        self.content_layout.addWidget(row_widget)
        return row_widget
    
    def add_widget(self, widget: QWidget):
        """Add a widget directly to the content area."""
        self.content_layout.addWidget(widget)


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
    
    # Modern combo/input styling
    COMBO_STYLE = """
        QComboBox {
            background: #2a2a2a;
            border: 1px solid #383838;
            border-radius: 8px;
            padding: 10px 14px;
            color: #e0e0e0;
            font-size: 13px;
            min-height: 18px;
        }
        QComboBox:hover {
            border-color: #484848;
            background: #303030;
        }
        QComboBox:focus {
            border-color: #4a9eff;
        }
        QComboBox::drop-down {
            border: none;
            padding-right: 10px;
        }
        QComboBox::down-arrow {
            image: none;
            border-left: 5px solid transparent;
            border-right: 5px solid transparent;
            border-top: 6px solid #666;
            margin-right: 8px;
        }
        QComboBox QAbstractItemView {
            background: #2a2a2a;
            border: 1px solid #383838;
            border-radius: 8px;
            selection-background-color: #3a3a3a;
            padding: 4px;
        }
    """
    
    INPUT_STYLE = """
        QLineEdit {
            background: #2a2a2a;
            border: 1px solid #383838;
            border-radius: 8px;
            padding: 10px 14px;
            color: #e0e0e0;
            font-size: 13px;
        }
        QLineEdit:hover {
            border-color: #484848;
        }
        QLineEdit:focus {
            border-color: #4a9eff;
        }
    """
    
    SPINBOX_STYLE = """
        QSpinBox, QDoubleSpinBox {
            background: #2a2a2a;
            border: 1px solid #383838;
            border-radius: 8px;
            padding: 10px 14px;
            color: #e0e0e0;
            font-size: 13px;
        }
        QSpinBox:hover, QDoubleSpinBox:hover {
            border-color: #484848;
        }
        QSpinBox::up-button, QSpinBox::down-button,
        QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {
            background: transparent;
            border: none;
            width: 20px;
        }
    """
    
    SLIDER_STYLE = """
        QSlider::groove:horizontal {
            background: #2a2a2a;
            height: 6px;
            border-radius: 3px;
        }
        QSlider::handle:horizontal {
            background: #4a9eff;
            width: 16px;
            height: 16px;
            margin: -5px 0;
            border-radius: 8px;
        }
        QSlider::sub-page:horizontal {
            background: #4a9eff;
            border-radius: 3px;
        }
    """
    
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
        """)
        
        content = QWidget()
        content.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)
        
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
        
        # Output format card
        format_card = SectionCard("Output Format", "#4a9eff")

        self.video_output_mode_combo = QComboBox()
        self.video_output_mode_combo.setStyleSheet(self.COMBO_STYLE)
        self.video_output_mode_combo.addItems(["Video File", "Audio Only (MP3)", "Image Sequence"])
        self.video_output_mode_combo.currentTextChanged.connect(self.update_video_mode_options)
        self.video_mode_row = format_card.add_row("Mode", self.video_output_mode_combo)
        
        self.container_combo = QComboBox()
        self.container_combo.setStyleSheet(self.COMBO_STYLE)
        self.container_combo.addItems(["MP4", "WebM", "MKV", "MOV", "AVI"])
        self.container_combo.currentTextChanged.connect(self.on_container_changed)
        self.container_row = format_card.add_row("Container", self.container_combo)
        
        self.codec_combo = QComboBox()
        self.codec_combo.setStyleSheet(self.COMBO_STYLE)
        self.codec_combo.addItems(["H.264 (libx264)", "H.265 (libx265)", "VP9", "AV1 (libaom)", "AV1 (SVT-AV1)"])
        self.codec_row = format_card.add_row("Video Codec", self.codec_combo)
        
        self.audio_codec_combo = QComboBox()
        self.audio_codec_combo.setStyleSheet(self.COMBO_STYLE)
        self.audio_codec_combo.addItems(["AAC", "Opus", "MP3", "Copy", "No Audio"])
        self.audio_codec_combo.currentTextChanged.connect(self.update_audio_options)
        self.audio_codec_row = format_card.add_row("Audio Codec", self.audio_codec_combo)
        
        layout.addWidget(format_card)
        
        # Apply initial compatibility filter
        self.on_container_changed(self.container_combo.currentText())
        
        # Quality card
        self.quality_card = SectionCard("Quality Settings", "#10b981")
        
        self.quality_mode_combo = QComboBox()
        self.quality_mode_combo.setStyleSheet(self.COMBO_STYLE)
        self.quality_mode_combo.addItems(["CRF (Constant Quality)", "Bitrate", "Two-Pass"])
        self.quality_mode_combo.currentIndexChanged.connect(self.update_quality_widgets)
        self.quality_card.add_row("Mode", self.quality_mode_combo)
        
        # CRF slider
        crf_widget = QWidget()
        crf_widget.setStyleSheet("background: transparent;")
        crf_layout = QHBoxLayout(crf_widget)
        crf_layout.setContentsMargins(0, 0, 0, 0)
        crf_layout.setSpacing(12)
        
        self.crf_slider = QSlider(Qt.Orientation.Horizontal)
        self.crf_slider.setStyleSheet(self.SLIDER_STYLE)
        self.crf_slider.setRange(0, 51)
        self.crf_slider.setValue(23)
        self.crf_slider.valueChanged.connect(self.update_crf_label)
        crf_layout.addWidget(self.crf_slider)
        
        self.crf_label = QLabel("23")
        self.crf_label.setStyleSheet("color: #4a9eff; font-weight: 600; font-size: 14px; min-width: 28px;")
        self.crf_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        crf_layout.addWidget(self.crf_label)
        
        self.quality_card.add_row("CRF", crf_widget)
        
        # Bitrate
        self.bitrate_spin = QSpinBox()
        self.bitrate_spin.setStyleSheet(self.SPINBOX_STYLE)
        self.bitrate_spin.setRange(100, 100000)
        self.bitrate_spin.setValue(5000)
        self.bitrate_spin.setSuffix(" kbps")
        self.bitrate_spin.setEnabled(False)
        self.quality_card.add_row("Bitrate", self.bitrate_spin)
        
        # Preset
        self.preset_combo = QComboBox()
        self.preset_combo.setStyleSheet(self.COMBO_STYLE)
        self.preset_combo.addItems(["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"])
        self.preset_combo.setCurrentText("medium")
        self.quality_card.add_row("Preset", self.preset_combo)
        
        layout.addWidget(self.quality_card)

        # Audio card
        self.audio_card = SectionCard("Audio Settings", "#14b8a6")

        self.audio_bitrate_combo = QComboBox()
        self.audio_bitrate_combo.setStyleSheet(self.COMBO_STYLE)
        self.audio_bitrate_combo.setEditable(True)
        self.audio_bitrate_combo.addItems(["64", "96", "128", "160", "192", "256", "320"])
        self.audio_bitrate_combo.setCurrentText("192")
        self.audio_card.add_row("Bitrate (kbps)", self.audio_bitrate_combo)

        self.audio_sample_rate_combo = QComboBox()
        self.audio_sample_rate_combo.setStyleSheet(self.COMBO_STYLE)
        self.audio_sample_rate_combo.addItems(["Original", "48000", "44100", "96000"])
        self.audio_card.add_row("Sample Rate", self.audio_sample_rate_combo)

        self.audio_channels_combo = QComboBox()
        self.audio_channels_combo.setStyleSheet(self.COMBO_STYLE)
        self.audio_channels_combo.addItems(["Original", "2 (Stereo)", "1 (Mono)", "6 (5.1)"])
        self.audio_card.add_row("Channels", self.audio_channels_combo)

        self.audio_loudnorm_check = QCheckBox("Loudness normalize (EBU R128)")
        self.audio_loudnorm_check.setStyleSheet("""
            QCheckBox {
                color: #ccc;
                font-size: 13px;
                spacing: 8px;
            }
            QCheckBox::indicator {
                width: 18px;
                height: 18px;
                border-radius: 4px;
                border: 1px solid #383838;
                background: #2a2a2a;
            }
            QCheckBox::indicator:checked {
                background: #4a9eff;
                border-color: #4a9eff;
            }
        """)
        self.audio_card.add_widget(self.audio_loudnorm_check)

        layout.addWidget(self.audio_card)
        self.update_audio_options(self.audio_codec_combo.currentText())
        
        # Resolution card
        self.resolution_card = SectionCard("Resolution & Scaling", "#f59e0b")
        
        self.resolution_combo = QComboBox()
        self.resolution_combo.setStyleSheet(self.COMBO_STYLE)
        self.resolution_combo.addItems(["Original", "4K (3840x2160)", "1440p (2560x1440)", "1080p (1920x1080)", "720p (1280x720)", "480p (854x480)", "Custom"])
        self.resolution_card.add_row("Resolution", self.resolution_combo)
        
        self.fps_combo = QComboBox()
        self.fps_combo.setStyleSheet(self.COMBO_STYLE)
        self.fps_combo.addItems(["Original", "60", "30", "24", "25", "29.97", "23.976"])
        self.resolution_card.add_row("Frame Rate", self.fps_combo)
        
        layout.addWidget(self.resolution_card)
        
        # Hardware acceleration card
        self.hw_card = SectionCard("Hardware Acceleration", "#8b5cf6")
        
        self.hw_accel_combo = QComboBox()
        self.hw_accel_combo.setStyleSheet(self.COMBO_STYLE)
        self.hw_accel_combo.addItems(["None (CPU)", "NVIDIA NVENC", "AMD AMF", "Intel QSV", "VAAPI"])
        self.hw_card.add_row("Encoder", self.hw_accel_combo)
        
        layout.addWidget(self.hw_card)

        # Image sequence card
        self.sequence_card = SectionCard("Image Sequence", "#06b6d4")

        self.sequence_format_combo = QComboBox()
        self.sequence_format_combo.setStyleSheet(self.COMBO_STYLE)
        self.sequence_format_combo.addItems(["JPEG", "PNG", "EXR"])
        self.sequence_format_combo.currentTextChanged.connect(self.update_sequence_format_options)
        self.sequence_card.add_row("Format", self.sequence_format_combo)

        self.sequence_colorspace_combo = QComboBox()
        self.sequence_colorspace_combo.setStyleSheet(self.COMBO_STYLE)
        self.sequence_colorspace_combo.addItems([
            "ACEScg",
            "ACES2065-1",
            "Linear Rec.709 (sRGB)",
            "sRGB - Display",
            "Raw (No Conversion)",
        ])
        self.sequence_colorspace_combo.setCurrentText("ACEScg")
        self.sequence_colorspace_row = self.sequence_card.add_row("Output CS", self.sequence_colorspace_combo)

        self.sequence_range_mode_combo = QComboBox()
        self.sequence_range_mode_combo.setStyleSheet(self.COMBO_STYLE)
        self.sequence_range_mode_combo.addItems(["Full Clip", "Time Range (seconds)"])
        self.sequence_range_mode_combo.currentTextChanged.connect(self.update_sequence_range_mode)
        self.sequence_card.add_row("Clip Range", self.sequence_range_mode_combo)

        self.sequence_start_frame_spin = QSpinBox()
        self.sequence_start_frame_spin.setStyleSheet(self.SPINBOX_STYLE)
        self.sequence_start_frame_spin.setRange(1, 1_000_000)
        self.sequence_start_frame_spin.setValue(1001)
        self.sequence_card.add_row("Start Frame", self.sequence_start_frame_spin)

        self.sequence_end_frame_spin = QSpinBox()
        self.sequence_end_frame_spin.setStyleSheet(self.SPINBOX_STYLE)
        self.sequence_end_frame_spin.setRange(1, 1_000_000)
        self.sequence_end_frame_spin.setValue(1001)
        self.sequence_card.add_row("End Frame", self.sequence_end_frame_spin)

        self.sequence_start_time_spin = QDoubleSpinBox()
        self.sequence_start_time_spin.setStyleSheet(self.SPINBOX_STYLE)
        self.sequence_start_time_spin.setDecimals(3)
        self.sequence_start_time_spin.setRange(0.0, 86_400.0)
        self.sequence_start_time_spin.setSingleStep(0.25)
        self.sequence_start_time_spin.setValue(0.0)
        self.sequence_start_time_spin.setSuffix(" s")
        self.sequence_card.add_row("Start Time", self.sequence_start_time_spin)

        self.sequence_end_time_spin = QDoubleSpinBox()
        self.sequence_end_time_spin.setStyleSheet(self.SPINBOX_STYLE)
        self.sequence_end_time_spin.setDecimals(3)
        self.sequence_end_time_spin.setRange(0.0, 86_400.0)
        self.sequence_end_time_spin.setSingleStep(0.25)
        self.sequence_end_time_spin.setValue(10.0)
        self.sequence_end_time_spin.setSuffix(" s")
        self.sequence_card.add_row("End Time", self.sequence_end_time_spin)

        layout.addWidget(self.sequence_card)
        layout.removeWidget(self.sequence_card)
        layout.insertWidget(1, self.sequence_card)

        # Video quick presets card
        self.video_presets_card = SectionCard("Quick Presets", "#8b5cf6")

        video_preset_widget = QWidget()
        video_preset_widget.setStyleSheet("background: transparent;")
        video_preset_layout = QHBoxLayout(video_preset_widget)
        video_preset_layout.setContentsMargins(0, 0, 0, 0)
        video_preset_layout.setSpacing(8)

        preset_btn_style = """
            QPushButton {
                background: #2a2a2a;
                border: 1px solid #383838;
                border-radius: 8px;
                padding: 10px 12px;
                color: #aaa;
                font-size: 11px;
            }
            QPushButton:hover {
                background: #363636;
                color: #fff;
                border-color: #4a9eff;
            }
        """

        mov_to_exr_btn = QPushButton("MOV -> EXR (ACEScg)")
        mov_to_exr_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        mov_to_exr_btn.setStyleSheet(preset_btn_style)
        mov_to_exr_btn.clicked.connect(lambda: self.apply_video_quick_preset("mov_to_exr_aces"))
        video_preset_layout.addWidget(mov_to_exr_btn)

        mp4_to_exr_btn = QPushButton("MP4 -> EXR (ACEScg)")
        mp4_to_exr_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        mp4_to_exr_btn.setStyleSheet(preset_btn_style)
        mp4_to_exr_btn.clicked.connect(lambda: self.apply_video_quick_preset("mp4_to_exr_aces"))
        video_preset_layout.addWidget(mp4_to_exr_btn)

        self.video_presets_card.add_widget(video_preset_widget)
        layout.addWidget(self.video_presets_card)
        
        # Output card
        output_card = SectionCard("Output", "#ec4899")
        
        output_widget = QWidget()
        output_widget.setStyleSheet("background: transparent;")
        output_h_layout = QHBoxLayout(output_widget)
        output_h_layout.setContentsMargins(0, 0, 0, 0)
        output_h_layout.setSpacing(8)
        
        self.output_path = QLineEdit()
        self.output_path.setStyleSheet(self.INPUT_STYLE)
        self.output_path.setPlaceholderText("Same as source (default)")
        output_h_layout.addWidget(self.output_path)
        
        browse_btn = QPushButton("Browse")
        browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        browse_btn.setStyleSheet("""
            QPushButton {
                background: #2a2a2a;
                border: 1px solid #383838;
                border-radius: 8px;
                padding: 10px 16px;
                color: #aaa;
                font-size: 12px;
            }
            QPushButton:hover {
                background: #363636;
                color: #fff;
            }
        """)
        browse_btn.clicked.connect(self.browse_output)
        output_h_layout.addWidget(browse_btn)
        
        output_card.add_row("Folder", output_widget)
        
        self.suffix_edit = QLineEdit()
        self.suffix_edit.setStyleSheet(self.INPUT_STYLE)
        self.suffix_edit.setPlaceholderText("_converted")
        output_card.add_row("Suffix", self.suffix_edit)
        
        layout.addWidget(output_card)
        self.update_sequence_range_mode(self.sequence_range_mode_combo.currentText())
        self.update_sequence_format_options(self.sequence_format_combo.currentText())
        self.update_video_mode_options(self.video_output_mode_combo.currentText())
    
    def setup_image_ui(self, layout: QVBoxLayout):
        """Set up image conversion options."""
        
        # Output format card
        format_card = SectionCard("Output Format", "#4a9eff")

        self.image_output_mode_combo = QComboBox()
        self.image_output_mode_combo.setStyleSheet(self.COMBO_STYLE)
        self.image_output_mode_combo.addItems(["Image Files", "Video (Sequence -> MP4)"])
        self.image_output_mode_combo.currentTextChanged.connect(self.update_image_output_mode)
        format_card.add_row("Mode", self.image_output_mode_combo)
        
        self.image_format_combo = QComboBox()
        self.image_format_combo.setStyleSheet(self.COMBO_STYLE)
        self.image_format_combo.addItems(["EXR", "JPEG", "PNG", "TIFF"])
        self.image_format_combo.currentTextChanged.connect(self.update_image_options)
        self.image_format_row = format_card.add_row("Format", self.image_format_combo)
        
        self.bit_depth_combo = QComboBox()
        self.bit_depth_combo.setStyleSheet(self.COMBO_STYLE)
        self.bit_depth_combo.addItems(["16-bit Half Float", "32-bit Float", "8-bit", "16-bit Integer"])
        self.bit_depth_row = format_card.add_row("Bit Depth", self.bit_depth_combo)
        
        self.compression_combo = QComboBox()
        self.compression_combo.setStyleSheet(self.COMBO_STYLE)
        self.compression_combo.addItems(["ZIP", "PIZ", "DWAA", "DWAB", "None"])
        self.compression_row = format_card.add_row("Compression", self.compression_combo)
        
        layout.addWidget(format_card)

        # Image sequence to video card
        self.sequence_video_card = SectionCard("Image Sequence To Video", "#06b6d4")

        self.sequence_video_fps_combo = QComboBox()
        self.sequence_video_fps_combo.setStyleSheet(self.COMBO_STYLE)
        self.sequence_video_fps_combo.addItems(["24", "25", "30", "60"])
        self.sequence_video_fps_combo.setCurrentText("24")
        self.sequence_video_card.add_row("Frame Rate", self.sequence_video_fps_combo)

        self.sequence_video_codec_combo = QComboBox()
        self.sequence_video_codec_combo.setStyleSheet(self.COMBO_STYLE)
        self.sequence_video_codec_combo.addItems(["H.264 (libx264)", "H.265 (libx265)"])
        self.sequence_video_card.add_row("Codec", self.sequence_video_codec_combo)

        self.sequence_video_preset_combo = QComboBox()
        self.sequence_video_preset_combo.setStyleSheet(self.COMBO_STYLE)
        self.sequence_video_preset_combo.addItems(
            ["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"]
        )
        self.sequence_video_preset_combo.setCurrentText("medium")
        self.sequence_video_card.add_row("Preset", self.sequence_video_preset_combo)

        seq_crf_widget = QWidget()
        seq_crf_widget.setStyleSheet("background: transparent;")
        seq_crf_layout = QHBoxLayout(seq_crf_widget)
        seq_crf_layout.setContentsMargins(0, 0, 0, 0)
        seq_crf_layout.setSpacing(12)

        self.sequence_video_crf_slider = QSlider(Qt.Orientation.Horizontal)
        self.sequence_video_crf_slider.setStyleSheet(self.SLIDER_STYLE)
        self.sequence_video_crf_slider.setRange(0, 51)
        self.sequence_video_crf_slider.setValue(18)
        self.sequence_video_crf_slider.valueChanged.connect(self.update_sequence_video_crf_label)
        seq_crf_layout.addWidget(self.sequence_video_crf_slider)

        self.sequence_video_crf_label = QLabel("18")
        self.sequence_video_crf_label.setStyleSheet(
            "color: #4a9eff; font-weight: 600; font-size: 14px; min-width: 28px;"
        )
        self.sequence_video_crf_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        seq_crf_layout.addWidget(self.sequence_video_crf_label)
        self.sequence_video_card.add_row("CRF", seq_crf_widget)

        self.sequence_video_card.setVisible(False)
        layout.addWidget(self.sequence_video_card)
        
        # Color management card
        color_card = SectionCard("Color Management", "#10b981")
        
        self.input_colorspace_combo = QComboBox()
        self.input_colorspace_combo.setStyleSheet(self.COMBO_STYLE)
        self.input_colorspace_combo.addItems([
            "Auto-detect",
            "sRGB - Texture",
            "sRGB - Display",
            "Linear Rec.709 (sRGB)",
            "ACEScg",
            "ACES2065-1",
            "Raw"
        ])
        color_card.add_row("Input Space", self.input_colorspace_combo)
        
        self.output_colorspace_combo = QComboBox()
        self.output_colorspace_combo.setStyleSheet(self.COMBO_STYLE)
        self.output_colorspace_combo.addItems([
            "ACEScg",
            "ACES2065-1",
            "sRGB - Texture",
            "Linear Rec.709 (sRGB)",
            "sRGB - Display",
            "Rec.1886 Rec.709 - Display",
            "Rec.1886 Rec.2020 - Display",
            "Rec.2100-HLG - Display",
            "Rec.2100-PQ - Display",
            "ST2084-P3-D65 - Display",
            "P3-D60 - Display",
            "P3-D65 - Display",
            "P3-DCI - Display",
            "Raw (No Conversion)"
        ])
        color_card.add_row("Output Space", self.output_colorspace_combo)
        
        self.ocio_config_combo = QComboBox()
        self.ocio_config_combo.setStyleSheet(self.COMBO_STYLE)
        self.ocio_config_combo.addItems([
            "Bundled (App Default)",
            "Custom..."
        ])
        self.ocio_config_combo.currentTextChanged.connect(self.update_ocio_config_visibility)
        color_card.add_row("OCIO Config", self.ocio_config_combo)

        ocio_path_widget = QWidget()
        ocio_path_widget.setStyleSheet("background: transparent;")
        ocio_path_layout = QHBoxLayout(ocio_path_widget)
        ocio_path_layout.setContentsMargins(0, 0, 0, 0)
        ocio_path_layout.setSpacing(8)

        self.ocio_config_path = QLineEdit()
        self.ocio_config_path.setStyleSheet(self.INPUT_STYLE)
        self.ocio_config_path.setPlaceholderText("/path/to/config.ocio")
        ocio_path_layout.addWidget(self.ocio_config_path)

        ocio_browse_btn = QPushButton("Browse")
        ocio_browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ocio_browse_btn.setStyleSheet("""
            QPushButton {
                background: #2a2a2a;
                border: 1px solid #383838;
                border-radius: 8px;
                padding: 10px 16px;
                color: #aaa;
                font-size: 12px;
            }
            QPushButton:hover {
                background: #363636;
                color: #fff;
            }
        """)
        ocio_browse_btn.clicked.connect(self.browse_ocio_config)
        ocio_path_layout.addWidget(ocio_browse_btn)

        self.ocio_path_row = ocio_path_widget
        color_card.add_row("Config Path", self.ocio_path_row)
        
        layout.addWidget(color_card)
        self.update_ocio_config_visibility(self.ocio_config_combo.currentText())

        # Advanced paths card
        advanced_card = SectionCard("Advanced Paths", "#64748b")

        oiio_path_widget = QWidget()
        oiio_path_widget.setStyleSheet("background: transparent;")
        oiio_path_layout = QHBoxLayout(oiio_path_widget)
        oiio_path_layout.setContentsMargins(0, 0, 0, 0)
        oiio_path_layout.setSpacing(8)

        self.oiio_python_path = QLineEdit()
        self.oiio_python_path.setStyleSheet(self.INPUT_STYLE)
        self.oiio_python_path.setPlaceholderText("Directory containing OpenImageIO Python module")
        oiio_path_layout.addWidget(self.oiio_python_path)

        oiio_browse_btn = QPushButton("Browse")
        oiio_browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        oiio_browse_btn.setStyleSheet("""
            QPushButton {
                background: #2a2a2a;
                border: 1px solid #383838;
                border-radius: 8px;
                padding: 10px 16px;
                color: #aaa;
                font-size: 12px;
            }
            QPushButton:hover {
                background: #363636;
                color: #fff;
            }
        """)
        oiio_browse_btn.clicked.connect(self.browse_oiio_path)
        oiio_path_layout.addWidget(oiio_browse_btn)

        advanced_card.add_row("OpenImageIO", oiio_path_widget)
        layout.addWidget(advanced_card)
        
        # EXR options card
        self.exr_card = SectionCard("EXR Options", "#f59e0b")
        
        self.mipmap_check = QCheckBox("Generate Mipmaps")
        self.mipmap_check.setStyleSheet("""
            QCheckBox {
                color: #ccc;
                font-size: 13px;
                spacing: 8px;
            }
            QCheckBox::indicator {
                width: 18px;
                height: 18px;
                border-radius: 4px;
                border: 1px solid #383838;
                background: #2a2a2a;
            }
            QCheckBox::indicator:checked {
                background: #4a9eff;
                border-color: #4a9eff;
            }
        """)
        self.exr_card.add_widget(self.mipmap_check)
        
        self.tile_size_combo = QComboBox()
        self.tile_size_combo.setStyleSheet(self.COMBO_STYLE)
        self.tile_size_combo.addItems(["Scanline", "32x32", "64x64", "128x128", "256x256"])
        self.tile_size_combo.setCurrentText("64x64")
        self.exr_card.add_row("Tile Size", self.tile_size_combo)
        
        layout.addWidget(self.exr_card)
        
        # JPEG options card (hidden by default)
        self.jpeg_card = SectionCard("JPEG Options", "#f59e0b")
        
        quality_widget = QWidget()
        quality_widget.setStyleSheet("background: transparent;")
        quality_h_layout = QHBoxLayout(quality_widget)
        quality_h_layout.setContentsMargins(0, 0, 0, 0)
        quality_h_layout.setSpacing(12)
        
        self.jpeg_quality_slider = QSlider(Qt.Orientation.Horizontal)
        self.jpeg_quality_slider.setStyleSheet(self.SLIDER_STYLE)
        self.jpeg_quality_slider.setRange(1, 100)
        self.jpeg_quality_slider.setValue(95)
        self.jpeg_quality_slider.valueChanged.connect(self.update_jpeg_label)
        quality_h_layout.addWidget(self.jpeg_quality_slider)
        
        self.jpeg_quality_label = QLabel("95")
        self.jpeg_quality_label.setStyleSheet("color: #4a9eff; font-weight: 600; font-size: 14px; min-width: 28px;")
        self.jpeg_quality_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        quality_h_layout.addWidget(self.jpeg_quality_label)
        
        self.jpeg_card.add_row("Quality", quality_widget)
        
        self.jpeg_card.setVisible(False)
        layout.addWidget(self.jpeg_card)

        # PNG options card
        self.png_card = SectionCard("PNG Options", "#f59e0b")

        self.png_hdr_check = QCheckBox("Enable HDR tagging (cICP)")
        self.png_hdr_check.setStyleSheet("""
            QCheckBox {
                color: #ccc;
                font-size: 13px;
                spacing: 8px;
            }
            QCheckBox::indicator {
                width: 18px;
                height: 18px;
                border-radius: 4px;
                border: 1px solid #383838;
                background: #2a2a2a;
            }
            QCheckBox::indicator:checked {
                background: #4a9eff;
                border-color: #4a9eff;
            }
        """)
        self.png_hdr_check.toggled.connect(self.update_png_hdr_options)
        self.png_card.add_widget(self.png_hdr_check)

        self.png_hdr_preset_combo = QComboBox()
        self.png_hdr_preset_combo.setStyleSheet(self.COMBO_STYLE)
        self.png_hdr_preset_combo.addItems([
            "BT.2100 PQ (BT.2020 primaries, full range)",
            "BT.2100 HLG (BT.2020 primaries, full range)",
            "sRGB (BT.709 primaries, full range)",
        ])
        self.png_card.add_row("Tag Preset", self.png_hdr_preset_combo)

        self.png_strip_conflicts_check = QCheckBox("Strip conflicting chunks (sRGB/gAMA/cHRM/iCCP)")
        self.png_strip_conflicts_check.setChecked(True)
        self.png_strip_conflicts_check.setStyleSheet("""
            QCheckBox {
                color: #b5b5b5;
                font-size: 12px;
                spacing: 8px;
            }
            QCheckBox::indicator {
                width: 18px;
                height: 18px;
                border-radius: 4px;
                border: 1px solid #383838;
                background: #2a2a2a;
            }
            QCheckBox::indicator:checked {
                background: #4a9eff;
                border-color: #4a9eff;
            }
        """)
        self.png_card.add_widget(self.png_strip_conflicts_check)

        self.png_card.setVisible(False)
        layout.addWidget(self.png_card)
        self.update_png_hdr_options(False)
        
        # Quick presets card
        presets_card = SectionCard("Quick Presets", "#8b5cf6")
        self.image_presets_card = presets_card
        
        preset_widget = QWidget()
        preset_widget.setStyleSheet("background: transparent;")
        preset_layout = QHBoxLayout(preset_widget)
        preset_layout.setContentsMargins(0, 0, 0, 0)
        preset_layout.setSpacing(8)
        
        preset_btn_style = """
            QPushButton {
                background: #2a2a2a;
                border: 1px solid #383838;
                border-radius: 8px;
                padding: 10px 12px;
                color: #aaa;
                font-size: 11px;
            }
            QPushButton:hover {
                background: #363636;
                color: #fff;
                border-color: #4a9eff;
            }
        """
        
        exr_aces_to_jpg_btn = QPushButton("EXR(ACEScg) -> JPG")
        exr_aces_to_jpg_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        exr_aces_to_jpg_btn.setStyleSheet(preset_btn_style)
        exr_aces_to_jpg_btn.clicked.connect(lambda: self.apply_preset("exr_aces_to_jpg"))
        preset_layout.addWidget(exr_aces_to_jpg_btn)
        
        presets_card.add_widget(preset_widget)
        layout.addWidget(presets_card)
        
        # Output card
        output_card = SectionCard("Output", "#ec4899")
        
        output_widget = QWidget()
        output_widget.setStyleSheet("background: transparent;")
        output_h_layout = QHBoxLayout(output_widget)
        output_h_layout.setContentsMargins(0, 0, 0, 0)
        output_h_layout.setSpacing(8)
        
        self.image_output_path = QLineEdit()
        self.image_output_path.setStyleSheet(self.INPUT_STYLE)
        self.image_output_path.setPlaceholderText("Same as source (default)")
        output_h_layout.addWidget(self.image_output_path)
        
        browse_btn = QPushButton("Browse")
        browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        browse_btn.setStyleSheet("""
            QPushButton {
                background: #2a2a2a;
                border: 1px solid #383838;
                border-radius: 8px;
                padding: 10px 16px;
                color: #aaa;
                font-size: 12px;
            }
            QPushButton:hover {
                background: #363636;
                color: #fff;
            }
        """)
        browse_btn.clicked.connect(self.browse_output_image)
        output_h_layout.addWidget(browse_btn)
        
        output_card.add_row("Folder", output_widget)
        
        self.image_suffix_edit = QLineEdit()
        self.image_suffix_edit.setStyleSheet(self.INPUT_STYLE)
        self.image_suffix_edit.setPlaceholderText("Auto (output colorspace)")
        output_card.add_row("Suffix", self.image_suffix_edit)
        
        layout.addWidget(output_card)
        self.update_image_output_mode(self.image_output_mode_combo.currentText())
    
    def update_quality_widgets(self, index: int):
        """Update quality widgets based on mode selection."""
        if hasattr(self, "video_output_mode_combo") and self.video_output_mode_combo.currentText() != "Video File":
            self.crf_slider.setEnabled(False)
            self.bitrate_spin.setEnabled(False)
            return
        is_crf = index == 0
        self.crf_slider.setEnabled(is_crf)
        self.bitrate_spin.setEnabled(not is_crf)
    
    def update_crf_label(self, value: int):
        """Update CRF label."""
        self.crf_label.setText(str(value))
    
    def update_jpeg_label(self, value: int):
        """Update JPEG quality label."""
        self.jpeg_quality_label.setText(str(value))

    def update_sequence_video_crf_label(self, value: int):
        """Update sequence-to-video CRF label."""
        self.sequence_video_crf_label.setText(str(value))

    def update_video_mode_options(self, mode_text: str):
        """Toggle relevant controls for video file vs image sequence output."""
        is_sequence = mode_text == "Image Sequence"
        is_audio_only = mode_text == "Audio Only (MP3)"
        is_video_file = not is_sequence and not is_audio_only

        # Video-file-only controls
        self.container_row.setVisible(is_video_file)
        self.codec_row.setVisible(is_video_file)
        self.audio_codec_row.setVisible(is_video_file)
        self.container_combo.setEnabled(is_video_file)
        self.codec_combo.setEnabled(is_video_file)
        self.audio_codec_combo.setEnabled(is_video_file)
        self.quality_mode_combo.setEnabled(is_video_file)
        self.crf_slider.setEnabled(is_video_file and self.quality_mode_combo.currentIndex() == 0)
        self.bitrate_spin.setEnabled(is_video_file and self.quality_mode_combo.currentIndex() != 0)
        self.preset_combo.setEnabled(is_video_file)
        self.hw_accel_combo.setEnabled(is_video_file)

        # Keep the sequence workflow focused/clean.
        self.quality_card.setVisible(is_video_file)
        self.audio_card.setVisible(not is_sequence)
        self.resolution_card.setVisible(is_video_file)
        self.hw_card.setVisible(is_video_file)
        self.video_presets_card.setVisible(is_sequence)
        self.sequence_card.setVisible(is_sequence)
        self._sync_video_sequence_suffix()
        self.update_audio_options("MP3" if is_audio_only else self.audio_codec_combo.currentText())

    def update_audio_options(self, codec_text: str):
        """Enable/disable advanced audio controls based on codec mode."""
        if not hasattr(self, "audio_bitrate_combo"):
            return
        current_mode = self.video_output_mode_combo.currentText() if hasattr(self, "video_output_mode_combo") else "Video File"
        is_sequence = current_mode == "Image Sequence"
        is_audio_only = current_mode == "Audio Only (MP3)"
        codec_mode = (codec_text or "").strip()
        audio_allowed = (is_audio_only or not is_sequence) and codec_mode not in {"No Audio", "Copy"}

        self.audio_bitrate_combo.setEnabled(audio_allowed)
        self.audio_sample_rate_combo.setEnabled(audio_allowed)
        self.audio_channels_combo.setEnabled(audio_allowed)
        self.audio_loudnorm_check.setEnabled(audio_allowed)

    def _get_audio_bitrate_value(self) -> int:
        """Return audio bitrate as integer kbps from combo text."""
        text = self.audio_bitrate_combo.currentText().strip()
        digits = "".join(ch for ch in text if ch.isdigit())
        try:
            value = int(digits) if digits else 192
        except Exception:
            value = 192
        return max(32, min(1024, value))

    def update_sequence_range_mode(self, range_mode: str):
        """Enable only range fields needed by current sequence range mode."""
        is_time = range_mode == "Time Range (seconds)"
        # Frame numbering controls are always active for naming conventions.
        self.sequence_start_frame_spin.setEnabled(True)
        self.sequence_end_frame_spin.setEnabled(True)
        self.sequence_start_time_spin.setEnabled(is_time)
        self.sequence_end_time_spin.setEnabled(is_time)

    def update_sequence_format_options(self, format_text: str):
        """Update sequence options based on output image format."""
        is_exr = format_text == "EXR"
        self.sequence_colorspace_row.setVisible(is_exr)
        if is_exr:
            # EXR sequence workflow defaults to ACEScg.
            self.sequence_colorspace_combo.setCurrentText("ACEScg")
        else:
            self.sequence_colorspace_combo.setCurrentText("sRGB - Display")
        self._sync_video_sequence_suffix()

    def _sync_video_sequence_suffix(self):
        """Keep sequence suffix defaults in sync with output mode/format."""
        is_sequence = self.video_output_mode_combo.currentText() == "Image Sequence"
        is_audio_only = self.video_output_mode_combo.currentText() == "Audio Only (MP3)"
        is_exr = self.sequence_format_combo.currentText() == "EXR"
        current_suffix = self.suffix_edit.text().strip()

        if is_audio_only:
            self.suffix_edit.setPlaceholderText("_audio")
            if current_suffix in {"", "_converted", "_frames", "_acescg", "_acescg_seq"}:
                self.suffix_edit.setText("_audio")
            return

        if not is_sequence:
            self.suffix_edit.setPlaceholderText("_converted")
            if current_suffix in {"_audio", "_frames", "_acescg", "_acescg_seq"}:
                self.suffix_edit.clear()
            return

        auto_suffix = "_acescg" if is_exr else "_frames"
        self.suffix_edit.setPlaceholderText(auto_suffix)
        if current_suffix in {"", "_converted", "_frames", "_acescg", "_acescg_seq"}:
            self.suffix_edit.setText(auto_suffix)

    def update_png_hdr_options(self, enabled: bool):
        """Enable/disable PNG HDR tagging controls."""
        self.png_hdr_preset_combo.setEnabled(enabled)
        self.png_strip_conflicts_check.setEnabled(enabled)

    def update_image_output_mode(self, mode_text: str):
        """Toggle between image-file conversion and sequence-to-video conversion."""
        is_video_mode = mode_text == "Video (Sequence -> MP4)"

        self.sequence_video_card.setVisible(is_video_mode)
        self.image_format_row.setVisible(not is_video_mode)
        self.bit_depth_row.setVisible(not is_video_mode)
        self.compression_row.setVisible(not is_video_mode)
        self.image_presets_card.setVisible(not is_video_mode)
        self.exr_card.setVisible(not is_video_mode and self.image_format_combo.currentText() == "EXR")
        self.jpeg_card.setVisible(not is_video_mode and self.image_format_combo.currentText() == "JPEG")
        self.png_card.setVisible(not is_video_mode and self.image_format_combo.currentText() == "PNG")

        self.image_format_combo.setEnabled(not is_video_mode)
        self.bit_depth_combo.setEnabled(not is_video_mode)
        self.compression_combo.setEnabled(not is_video_mode)
        self.jpeg_quality_slider.setEnabled(not is_video_mode)
        self.mipmap_check.setEnabled(not is_video_mode)
        self.tile_size_combo.setEnabled(not is_video_mode)

        if is_video_mode:
            self.output_colorspace_combo.setCurrentText("sRGB - Display")
            self.image_suffix_edit.setPlaceholderText("_video")
        else:
            self.image_suffix_edit.setPlaceholderText("Auto (output colorspace)")

        self.update_image_options(self.image_format_combo.currentText())
    
    def update_image_options(self, format_text: str):
        """Update visible options based on selected format."""
        if self.image_output_mode_combo.currentText() == "Video (Sequence -> MP4)":
            self.exr_card.setVisible(False)
            self.jpeg_card.setVisible(False)
            self.png_card.setVisible(False)
            self.bit_depth_combo.clear()
            self.bit_depth_combo.addItems(["8-bit", "16-bit Integer", "16-bit Half Float", "32-bit Float"])
            return

        is_exr = format_text == "EXR"
        is_jpeg = format_text == "JPEG"
        is_png = format_text == "PNG"
        
        self.exr_card.setVisible(is_exr)
        self.jpeg_card.setVisible(is_jpeg)
        self.png_card.setVisible(is_png)
        
        # Update bit depth options
        self.bit_depth_combo.clear()
        if is_exr:
            self.bit_depth_combo.addItems(["16-bit Half Float", "32-bit Float"])
        elif is_jpeg:
            self.bit_depth_combo.addItems(["8-bit"])
            self.output_colorspace_combo.setCurrentText("sRGB - Display")
        elif is_png:
            self.bit_depth_combo.addItems(["8-bit", "16-bit Integer"])
        else:
            self.bit_depth_combo.addItems(["8-bit", "16-bit Integer"])

    def update_ocio_config_visibility(self, value: str):
        """Show/hide OCIO config path based on selection."""
        show_custom = value == "Custom..."
        if hasattr(self, "ocio_path_row"):
            self.ocio_path_row.setVisible(show_custom)
    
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
        self.update_audio_options(self.audio_codec_combo.currentText())
    
    def apply_preset(self, preset: str):
        """Apply a quick preset."""
        if preset == "exr_aces_to_jpg":
            self.image_format_combo.setCurrentText("JPEG")
            self.input_colorspace_combo.setCurrentText("ACEScg")
            self.output_colorspace_combo.setCurrentText("sRGB - Display")

    def apply_video_quick_preset(self, preset: str):
        """Apply quick presets for video sequence extraction workflows."""
        if preset in {"mov_to_exr_aces", "mp4_to_exr_aces"}:
            self.video_output_mode_combo.setCurrentText("Image Sequence")
            self.sequence_format_combo.setCurrentText("EXR")
            self.sequence_colorspace_combo.setCurrentText("ACEScg")
            self.sequence_range_mode_combo.setCurrentText("Full Clip")
            self.suffix_edit.setText("_acescg")
    
    def browse_output(self):
        """Browse for output folder (video)."""
        folder = QFileDialog.getExistingDirectory(self, "Select Output Folder")
        if folder:
            self.output_path.setText(folder)

    def browse_ocio_config(self):
        """Browse for a custom OCIO config file."""
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select OCIO Config",
            "",
            "OCIO Config (*.ocio);;All Files (*)"
        )
        if file_path:
            self.ocio_config_path.setText(file_path)
            self.ocio_config_combo.setCurrentText("Custom...")

    def browse_oiio_path(self):
        """Browse for OpenImageIO Python module directory."""
        folder = QFileDialog.getExistingDirectory(self, "Select OpenImageIO Module Folder")
        if folder:
            self.oiio_python_path.setText(folder)
    
    def browse_output_image(self):
        """Browse for output folder (image)."""
        folder = QFileDialog.getExistingDirectory(self, "Select Output Folder")
        if folder:
            self.image_output_path.setText(folder)
    
    def get_settings(self) -> dict:
        """Get current conversion settings."""
        if self.mode == "video":
            output_mode = self.video_output_mode_combo.currentText()
            is_sequence = output_mode == "Image Sequence"
            is_audio_only = output_mode == "Audio Only (MP3)"
            default_suffix = "_acescg" if (is_sequence and self.sequence_format_combo.currentText() == "EXR") else ("_frames" if is_sequence else ("_audio" if is_audio_only else "_converted"))
            return {
                "output_mode": output_mode,
                "container": self.container_combo.currentText(),
                "codec": self.codec_combo.currentText(),
                "audio_codec": "MP3" if is_audio_only else self.audio_codec_combo.currentText(),
                "audio_bitrate_kbps": self._get_audio_bitrate_value(),
                "audio_sample_rate": self.audio_sample_rate_combo.currentText(),
                "audio_channels": self.audio_channels_combo.currentText(),
                "audio_loudnorm": self.audio_loudnorm_check.isChecked(),
                "quality_mode": self.quality_mode_combo.currentText(),
                "crf": self.crf_slider.value(),
                "bitrate": self.bitrate_spin.value(),
                "preset": self.preset_combo.currentText(),
                "resolution": self.resolution_combo.currentText(),
                "fps": self.fps_combo.currentText(),
                "hw_accel": self.hw_accel_combo.currentText(),
                "sequence_format": self.sequence_format_combo.currentText(),
                "sequence_colorspace": self.sequence_colorspace_combo.currentText(),
                "sequence_range_mode": self.sequence_range_mode_combo.currentText(),
                "sequence_start_frame": self.sequence_start_frame_spin.value(),
                "sequence_end_frame": self.sequence_end_frame_spin.value(),
                "sequence_start_time": self.sequence_start_time_spin.value(),
                "sequence_end_time": self.sequence_end_time_spin.value(),
                "sequence_start_number": self.sequence_start_frame_spin.value(),
                "output_path": self.output_path.text(),
                "suffix": self.suffix_edit.text() or default_suffix
            }
        else:
            return {
                "image_output_mode": self.image_output_mode_combo.currentText(),
                "format": self.image_format_combo.currentText(),
                "bit_depth": self.bit_depth_combo.currentText(),
                "compression": self.compression_combo.currentText(),
                "input_colorspace": self.input_colorspace_combo.currentText(),
                "output_colorspace": self.output_colorspace_combo.currentText(),
                "ocio_config": self.ocio_config_combo.currentText(),
                "ocio_config_path": self.ocio_config_path.text() if hasattr(self, "ocio_config_path") else "",
                "oiio_python_path": self.oiio_python_path.text() if hasattr(self, "oiio_python_path") else "",
                "mipmap": self.mipmap_check.isChecked() if hasattr(self, 'mipmap_check') else False,
                "tile_size": self.tile_size_combo.currentText() if hasattr(self, 'tile_size_combo') else "Scanline",
                "jpeg_quality": self.jpeg_quality_slider.value() if hasattr(self, 'jpeg_quality_slider') else 95,
                "sequence_video_fps": self.sequence_video_fps_combo.currentText() if hasattr(self, "sequence_video_fps_combo") else "24",
                "sequence_video_codec": self.sequence_video_codec_combo.currentText() if hasattr(self, "sequence_video_codec_combo") else "H.264 (libx264)",
                "sequence_video_preset": self.sequence_video_preset_combo.currentText() if hasattr(self, "sequence_video_preset_combo") else "medium",
                "sequence_video_crf": self.sequence_video_crf_slider.value() if hasattr(self, "sequence_video_crf_slider") else 18,
                "png_hdr_tagging": self.png_hdr_check.isChecked() if hasattr(self, "png_hdr_check") else False,
                "png_hdr_preset": self.png_hdr_preset_combo.currentText() if hasattr(self, "png_hdr_preset_combo") else "",
                "png_strip_conflicts": self.png_strip_conflicts_check.isChecked() if hasattr(self, "png_strip_conflicts_check") else True,
                "output_path": self.image_output_path.text(),
                "suffix": self.image_suffix_edit.text().strip()
            }
