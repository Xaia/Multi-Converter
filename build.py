"""Build the app on the current OS: python build.py [--skip-install]."""
import argparse
import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
APP_NAME = "Multi-Converter"


def preload_ocio():
    # Imported before Qt in both PyInstaller's scanner and the packaged app.
    import PyOpenColorIO  # noqa: F401


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-install", action="store_true", help="Use already installed dependencies")
    parser.add_argument("--dist", type=Path, help="Output directory (default: dist/windows or dist/linux)")
    args = parser.parse_args()
    if sys.platform not in {"win32", "linux"}:
        parser.error("Run this script on Windows or Linux to build for that OS.")

    platform = "windows" if sys.platform == "win32" else "linux"
    dist = args.dist.resolve() if args.dist else ROOT / "dist" / platform
    work = ROOT / "build" / platform
    work.mkdir(parents=True, exist_ok=True)
    os.chdir(ROOT)

    if not args.skip_install:
        subprocess.run([
            sys.executable, "-m", "pip", "install", "-r", str(ROOT / "requirements.txt"),
            "pyinstaller>=6,<7",
        ], check=True)

    try:
        preload_ocio()
        import OpenImageIO  # noqa: F401
        import PyQt6  # noqa: F401
        from PyInstaller import isolated
        from PyInstaller.__main__ import run
    except ImportError as exc:
        raise SystemExit(f"Missing build dependency: {exc}. Run python build.py without --skip-install.") from exc

    runtime_hook = work / "preload_ocio.py"
    runtime_hook.write_text("import PyOpenColorIO\n", encoding="utf-8")
    options = [
        str(ROOT / "main.py"),
        "--name", APP_NAME, "--onedir", "--noconfirm", "--clean", "--noupx",
        "--distpath", str(dist), "--workpath", str(work / "work"), "--specpath", str(work),
        "--paths", str(ROOT),
        "--collect-all", "PyOpenColorIO", "--collect-all", "OpenImageIO",
        "--hidden-import", "pyperclip",
        "--add-data", f"{ROOT / 'assets' / 'ocio'}{os.pathsep}assets/ocio",
        "--add-data", f"{ROOT / 'icon.png'}{os.pathsep}.",
        "--runtime-hook", str(runtime_hook),
    ]
    if sys.platform == "win32":
        options.extend(["--windowed", "--icon", str(ROOT / "icon.png")])

    # The existing Windows build needs OCIO loaded before Qt in scanner workers.
    # Apply this only in this process; installed PyInstaller files stay untouched.
    original_enter = isolated.Python.__enter__

    def enter_with_ocio(worker):
        result = original_enter(worker)
        try:
            worker.call(preload_ocio)
        except BaseException:
            worker.__exit__(*sys.exc_info())
            raise
        return result

    if sys.platform == "win32":
        isolated.Python.__enter__ = enter_with_ocio
    try:
        run(options)
    finally:
        isolated.Python.__enter__ = original_enter

    executable = dist / APP_NAME / (APP_NAME + (".exe" if sys.platform == "win32" else ""))
    if not executable.is_file():
        raise SystemExit(f"Build did not produce the expected executable: {executable}")
    print(f"\nBuild complete: {executable}", flush=True)
    print("Distribute the entire application folder, including _internal.")
    print("FFmpeg and FFprobe must be installed on the target computer or configured in app Settings.")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"Build command failed (exit code {exc.returncode}).") from exc
