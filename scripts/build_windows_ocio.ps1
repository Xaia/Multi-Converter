param(
    [string]$VenvPython = ".\.venv\Scripts\python.exe",
    [string]$AppName = "Multi-Converter",
    [string]$DistPath = ".\dist",
    [switch]$SkipInstallBuildDeps
)

$ErrorActionPreference = "Stop"

if (!(Test-Path $VenvPython)) {
    throw "Python executable not found at '$VenvPython'."
}

$venvScriptsDir = Split-Path -Parent (Resolve-Path $VenvPython)
$venvRoot = Split-Path -Parent $venvScriptsDir

if (-not $SkipInstallBuildDeps) {
    & $VenvPython -m pip install -r requirements.txt pyinstaller
    if ($LASTEXITCODE -ne 0) {
        throw "Dependency installation failed."
    }
}

& $VenvPython -c "import PyOpenColorIO as ocio; print(ocio.__version__)"
if ($LASTEXITCODE -ne 0) {
    throw "PyOpenColorIO import failed in '$VenvPython'. Install 'opencolorio' first."
}

$pyiFile = Join-Path $venvRoot "Lib\site-packages\PyInstaller\building\build_main.py"
if (!(Test-Path $pyiFile)) {
    throw "PyInstaller build_main.py not found at '$pyiFile'."
}

$backup = "$pyiFile.bak_codex"
$spec = "__ocio_build__.spec"
$rth = "__rth_ocio_preload__.py"
$iconPng = "icon.png"
$iconIco = "__app_icon.ico"

$specText = @"
# -*- mode: python ; coding: utf-8 -*-

import os
from PyInstaller.utils.hooks import collect_all

pyocio_datas, pyocio_binaries, pyocio_hiddenimports = collect_all('PyOpenColorIO')
bundled_ocio_datas = []
if os.path.isdir('assets/ocio'):
    bundled_ocio_datas.append(('assets/ocio', 'assets/ocio'))

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=pyocio_binaries,
    datas=pyocio_datas + bundled_ocio_datas,
    hiddenimports=pyocio_hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=['__rth_ocio_preload__.py'],
    excludes=[],
    noarchive=False,
    optimize=0,
    module_collection_mode={'PyOpenColorIO': 'py'},
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='$AppName',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    icon='__app_icon.ico',
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='$AppName',
)
"@

$rthText = @"
import PyOpenColorIO
"@

Copy-Item -Force $pyiFile $backup
try {
    if (Test-Path $iconPng) {
        & $VenvPython -c "from PIL import Image; im=Image.open('$iconPng').convert('RGBA'); sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)]; im.save('$iconIco', format='ICO', sizes=sizes)"
    } else {
        throw "Icon file '$iconPng' not found."
    }

    Set-Content -Path $spec -Value $specText -Encoding ASCII
    Set-Content -Path $rth -Value $rthText -Encoding ASCII

    $txt = Get-Content -Raw $pyiFile
    $needle = "import_packages = qt_packages + other_packages"
    $replace = @"
import_packages = qt_packages + other_packages
        # Temporary workaround for OCIO/Qt crash in PyInstaller isolated scanner.
        if 'PyOpenColorIO' in import_packages:
            import_packages = ['PyOpenColorIO'] + [p for p in import_packages if p != 'PyOpenColorIO']
"@
    if (-not $txt.Contains($needle)) {
        throw "Could not find import package assignment in PyInstaller build_main.py."
    }
    $txt = $txt.Replace($needle, $replace.Trim())
    Set-Content -Path $pyiFile -Value $txt -Encoding UTF8

    & $VenvPython -m PyInstaller --noconfirm --clean --distpath $DistPath $spec
}
finally {
    if (Test-Path $backup) {
        Move-Item -Force $backup $pyiFile
    }
    if (Test-Path $spec) {
        Remove-Item $spec -Force
    }
    if (Test-Path $rth) {
        Remove-Item $rth -Force
    }
    if (Test-Path $iconIco) {
        Remove-Item $iconIco -Force
    }
}
