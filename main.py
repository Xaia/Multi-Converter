"""
Multi-Converter - Main Entry Point
"""
import sys
from pathlib import Path
from src.ui.main_window import MainWindow
from src.ui.app_theme import application_chrome_stylesheet
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPalette, QColor, QIcon


def get_app_icon_path() -> Path | None:
    """Resolve the app icon in source and PyInstaller builds."""
    search_roots: list[Path] = []

    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass:
            search_roots.append(Path(meipass))
        exe_parent = Path(sys.executable).resolve().parent
        search_roots.append(exe_parent)
        search_roots.append(exe_parent / "_internal")

    search_roots.append(Path(__file__).resolve().parent)

    seen: set[str] = set()
    for root in search_roots:
        key = str(root)
        if key in seen:
            continue
        seen.add(key)
        candidate = root / "icon.png"
        if candidate.exists():
            return candidate

    return None



def setup_dark_theme(app: QApplication):
    """Apply dark theme to the application."""
    app.setStyle("Fusion")
    
    palette = QPalette()
    
    # Base colors
    palette.setColor(QPalette.ColorRole.Window, QColor(30, 30, 30))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(220, 220, 220))
    palette.setColor(QPalette.ColorRole.Base, QColor(25, 25, 25))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(35, 35, 35))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(45, 45, 45))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(220, 220, 220))
    palette.setColor(QPalette.ColorRole.Text, QColor(220, 220, 220))
    palette.setColor(QPalette.ColorRole.Button, QColor(45, 45, 45))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(220, 220, 220))
    palette.setColor(QPalette.ColorRole.BrightText, QColor(255, 255, 255))
    palette.setColor(QPalette.ColorRole.Link, QColor(66, 133, 244))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(66, 133, 244))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(255, 255, 255))
    
    # Disabled colors
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor(127, 127, 127))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(127, 127, 127))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(127, 127, 127))
    
    app.setPalette(palette)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Multi-Converter")
    app.setApplicationVersion("0.1.0")

    icon_path = get_app_icon_path()
    if icon_path is not None:
        app.setWindowIcon(QIcon(str(icon_path)))
    
    # Apply dark theme + unified scrollbars / message boxes
    setup_dark_theme(app)
    app.setStyleSheet(application_chrome_stylesheet())
    
    # Create and show main window
    window = MainWindow()
    if icon_path is not None:
        window.setWindowIcon(QIcon(str(icon_path)))
    window.show()
    
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
