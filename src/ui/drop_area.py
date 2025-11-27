"""
Multi-Converter - Drop Area Widget
"""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QListWidget, QListWidgetItem, QFrame, QPushButton,
    QAbstractItemView
)
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QDragEnterEvent, QDropEvent, QIcon
import os


class DropArea(QWidget):
    """Drag-and-drop area for files."""
    
    files_changed = pyqtSignal(list)
    
    def __init__(self):
        super().__init__()
        self.files = []
        self.setup_ui()
        self.setAcceptDrops(True)
    
    def setup_ui(self):
        """Set up the drop area UI."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)
        
        # Drop zone
        self.drop_zone = QFrame()
        self.drop_zone.setMinimumHeight(140)
        self.drop_zone.setStyleSheet("""
            QFrame {
                border: 2px dashed #404040;
                border-radius: 12px;
                background: #1e1e1e;
            }
            QFrame:hover {
                border-color: #4a9eff;
                background: #222;
            }
        """)
        
        drop_layout = QVBoxLayout(self.drop_zone)
        drop_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        drop_layout.setSpacing(8)
        
        self.drop_label = QLabel("Drop files here")
        self.drop_label.setStyleSheet("""
            QLabel {
                font-size: 16px;
                font-weight: 500;
                color: #666;
                border: none;
                background: transparent;
            }
        """)
        self.drop_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        drop_layout.addWidget(self.drop_label)
        
        self.drop_hint = QLabel("Video or Image files")
        self.drop_hint.setStyleSheet("""
            QLabel {
                font-size: 12px;
                color: #555;
                border: none;
                background: transparent;
            }
        """)
        self.drop_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        drop_layout.addWidget(self.drop_hint)
        
        layout.addWidget(self.drop_zone)
        
        # Add Files / Clear buttons under drop zone
        action_btn_layout = QHBoxLayout()
        action_btn_layout.setSpacing(8)
        
        btn_style = """
            QPushButton {
                background: #2a2a2a;
                color: #aaa;
                border: none;
                border-radius: 6px;
                padding: 8px 20px;
                font-size: 12px;
                font-weight: 500;
            }
            QPushButton:hover {
                background: #363636;
                color: #fff;
            }
        """
        
        self.add_files_btn = QPushButton("+ Add Files")
        self.add_files_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_files_btn.setStyleSheet(btn_style)
        action_btn_layout.addWidget(self.add_files_btn)
        
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_btn.setStyleSheet(btn_style)
        self.clear_btn.clicked.connect(self.clear_files)
        action_btn_layout.addWidget(self.clear_btn)
        
        action_btn_layout.addStretch()
        layout.addLayout(action_btn_layout)
        
        # File list header
        header_layout = QHBoxLayout()
        header_layout.setContentsMargins(4, 0, 4, 0)
        
        files_label = QLabel("Files")
        files_label.setStyleSheet("font-weight: 600; font-size: 13px; color: #888;")
        header_layout.addWidget(files_label)
        
        header_layout.addStretch()
        
        self.count_label = QLabel("0 files")
        self.count_label.setStyleSheet("color: #555; font-size: 12px;")
        header_layout.addWidget(self.count_label)
        
        layout.addLayout(header_layout)
        
        # File list
        self.file_list = QListWidget()
        self.file_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.file_list.setAlternatingRowColors(False)
        self.file_list.setStyleSheet("""
            QListWidget {
                background: #1e1e1e;
                border: 1px solid #333;
                border-radius: 8px;
                outline: none;
            }
            QListWidget::item {
                padding: 10px 12px;
                border-bottom: 1px solid #2a2a2a;
                color: #ccc;
            }
            QListWidget::item:last-child {
                border-bottom: none;
            }
            QListWidget::item:selected {
                background: #333;
                color: #fff;
            }
            QListWidget::item:hover:!selected {
                background: #282828;
            }
        """)
        layout.addWidget(self.file_list)
        
        # Buttons
        btn_layout = QHBoxLayout()
        
        self.remove_btn = QPushButton("Remove")
        self.remove_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.remove_btn.setStyleSheet("""
            QPushButton {
                background: transparent;
                color: #888;
                border: 1px solid #404040;
                border-radius: 6px;
                padding: 8px 16px;
                font-size: 12px;
            }
            QPushButton:hover {
                background: #333;
                color: #ccc;
            }
        """)
        self.remove_btn.clicked.connect(self.remove_selected)
        btn_layout.addWidget(self.remove_btn)
        
        btn_layout.addStretch()
        
        layout.addLayout(btn_layout)
    
    def dragEnterEvent(self, event: QDragEnterEvent):
        """Handle drag enter event."""
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self.drop_zone.setStyleSheet("""
                QFrame {
                    border: 2px dashed #4a9eff;
                    border-radius: 12px;
                    background: #252525;
                }
            """)
    
    def dragLeaveEvent(self, event):
        """Handle drag leave event."""
        self.drop_zone.setStyleSheet("""
            QFrame {
                border: 2px dashed #404040;
                border-radius: 12px;
                background: #1e1e1e;
            }
            QFrame:hover {
                border-color: #4a9eff;
                background: #222;
            }
        """)
    
    def dropEvent(self, event: QDropEvent):
        """Handle drop event."""
        files = []
        for url in event.mimeData().urls():
            file_path = url.toLocalFile()
            if os.path.isfile(file_path):
                files.append(file_path)
            elif os.path.isdir(file_path):
                # Add files from directory
                extensions = ('.mp4', '.mov', '.avi', '.mkv', '.webm', '.exr', '.jpg', '.jpeg', '.png', '.tiff', '.tif')
                for f in os.listdir(file_path):
                    if f.lower().endswith(extensions):
                        files.append(os.path.join(file_path, f))
        
        if files:
            self.add_files(files)
        
        # Reset drop zone style
        self.dragLeaveEvent(None)
    
    def add_files(self, files: list):
        """Add files to the list."""
        for file_path in files:
            if file_path not in self.files:
                self.files.append(file_path)
                
                # Create list item
                item = QListWidgetItem()
                filename = os.path.basename(file_path)
                ext = os.path.splitext(filename)[1].upper()
                size = os.path.getsize(file_path)
                size_str = self.format_size(size)
                
                item.setText(f"{filename}  ({ext}, {size_str})")
                item.setData(Qt.ItemDataRole.UserRole, file_path)
                item.setToolTip(file_path)
                
                self.file_list.addItem(item)
        
        self.update_count()
        self.files_changed.emit(self.files)
    
    def remove_selected(self):
        """Remove selected files from the list."""
        for item in self.file_list.selectedItems():
            file_path = item.data(Qt.ItemDataRole.UserRole)
            if file_path in self.files:
                self.files.remove(file_path)
            self.file_list.takeItem(self.file_list.row(item))
        
        self.update_count()
        self.files_changed.emit(self.files)
    
    def clear_files(self):
        """Clear all files from the list."""
        self.files.clear()
        self.file_list.clear()
        self.update_count()
        self.files_changed.emit(self.files)
    
    def get_files(self) -> list:
        """Get the list of files."""
        return self.files.copy()
    
    def update_count(self):
        """Update the file count label."""
        count = len(self.files)
        self.count_label.setText(f"{count} file{'s' if count != 1 else ''}")
    
    @staticmethod
    def format_size(size: int) -> str:
        """Format file size in human-readable format."""
        for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
            if size < 1024:
                return f"{size:.1f} {unit}"
            size /= 1024
        return f"{size:.1f} PB"
