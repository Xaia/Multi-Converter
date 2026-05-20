<#
.SYNOPSIS
    Build Multi-Converter as a Windows onedir app (exe + _internal folder).

.EXAMPLE
    .\scripts\build_windows.ps1
    .\scripts\build_windows.ps1 -VenvPython "D:\python\benchmark\Scripts\python.exe" -SkipInstallBuildDeps
#>
param(
    [string]$VenvPython = "D:\python\benchmark\Scripts\python.exe",
    [string]$AppName = "Multi-Converter",
    [string]$DistPath = ".\dist",
    [switch]$SkipInstallBuildDeps
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

if (!(Test-Path $VenvPython)) {
    $fallback = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
    if (Test-Path $fallback) {
        $VenvPython = $fallback
    } else {
        throw "Python executable not found at '$VenvPython' (and no .venv fallback)."
    }
}

$VenvPython = (Resolve-Path $VenvPython).Path
$venvScriptsDir = Split-Path -Parent $VenvPython
$venvRoot = Split-Path -Parent $venvScriptsDir

Write-Host "Using Python: $VenvPython"

if (-not $SkipInstallBuildDeps) {
    & $VenvPython -m pip install -r requirements.txt pyinstaller pillow
    if ($LASTEXITCODE -ne 0) {
        throw "Dependency installation failed."
    }
}

& $VenvPython -c "import PyOpenColorIO as ocio; import OpenImageIO; import PyQt6; print('OCIO', ocio.__version__)"
if ($LASTEXITCODE -ne 0) {
    throw "Build environment is missing PyOpenColorIO, OpenImageIO, or PyQt6."
}

$pyiFile = Join-Path $venvRoot "Lib\site-packages\PyInstaller\building\build_main.py"
if (!(Test-Path $pyiFile)) {
    throw "PyInstaller build_main.py not found at '$pyiFile'."
}

$backup = "$pyiFile.bak_multi_converter"
$spec = "__multi_converter_build__.spec"
$rth = "__rth_ocio_preload__.py"
$iconPng = "icon.png"
$iconIco = "__app_icon.ico"

$specText = @"
# -*- mode: python ; coding: utf-8 -*-

import os
from PyInstaller.utils.hooks import collect_all

pyocio_datas, pyocio_binaries, pyocio_hiddenimports = collect_all('PyOpenColorIO')
oiio_datas, oiio_binaries, oiio_hiddenimports = collect_all('OpenImageIO')
pyqt_datas, pyqt_binaries, pyqt_hiddenimports = collect_all('PyQt6')

extra_datas = []
if os.path.isdir('assets/ocio'):
    extra_datas.append(('assets/ocio', 'assets/ocio'))
if os.path.isfile('icon.png'):
    extra_datas.append(('icon.png', '.'))

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=pyocio_binaries + oiio_binaries + pyqt_binaries,
    datas=pyocio_datas + oiio_datas + pyqt_datas + extra_datas,
    hiddenimports=pyocio_hiddenimports + oiio_hiddenimports + pyqt_hiddenimports + [
        'pyperclip',
    ],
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
        & $VenvPython -c "from PIL import Image; im=Image.open(r'$iconPng').convert('RGBA'); sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)]; im.save(r'$iconIco', format='ICO', sizes=sizes)"
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to convert icon.png to .ico"
        }
    } else {
        throw "Icon file '$iconPng' not found in project root."
    }

    Set-Content -Path $spec -Value $specText -Encoding UTF8
    Set-Content -Path $rth -Value $rthText -Encoding ASCII

    $txt = Get-Content -Raw $pyiFile
    $needle = "import_packages = qt_packages + other_packages"
    $replace = @"
import_packages = qt_packages + other_packages
        # Workaround for OCIO/Qt import-order crash in PyInstaller isolated scanner.
        if 'PyOpenColorIO' in import_packages:
            import_packages = ['PyOpenColorIO'] + [p for p in import_packages if p != 'PyOpenColorIO']
"@
    if (-not $txt.Contains($needle)) {
        throw "Could not find import package assignment in PyInstaller build_main.py."
    }
    $txt = $txt.Replace($needle, $replace.Trim())
    Set-Content -Path $pyiFile -Value $txt -Encoding UTF8

    Write-Host "Running PyInstaller (onedir -> $DistPath\$AppName) ..."
    & $VenvPython -m PyInstaller --noconfirm --clean --distpath $DistPath $spec
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller build failed."
    }

    $outDir = Join-Path $DistPath $AppName
    $exePath = Join-Path $outDir "$AppName.exe"
    if (!(Test-Path $exePath)) {
        throw "Expected executable not found: $exePath"
    }

    Write-Host ""
    Write-Host "Build complete:"
    Write-Host "  $((Resolve-Path $exePath).Path)"
    Write-Host "  $((Resolve-Path (Join-Path $outDir '_internal')).Path)"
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
