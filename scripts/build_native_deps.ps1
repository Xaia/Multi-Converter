<#
.SYNOPSIS
    Build and install OpenEXR (with DWAA/DWAB) and OpenColorIO into vendor/sdk/ on Windows.
#>
param(
    [string]$OpenExrTag = "v3.3.2",
    [string]$OcioTag = "v2.5.1",
    [switch]$Force
)

$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$SrcDir = Join-Path $Root "vendor\src"
$BuildDir = Join-Path $Root "vendor\build"
$SdkDir = Join-Path $Root "vendor\sdk"

New-Item -ItemType Directory -Force -Path $SrcDir, $BuildDir, $SdkDir | Out-Null

function Invoke-Checked {
    param([string]$Exe, [string[]]$CmdArgs)
    Write-Host ">>> $Exe $($CmdArgs -join ' ')" -ForegroundColor Cyan
    & $Exe @CmdArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed with exit code ${LASTEXITCODE}: $Exe"
    }
}

# 1. OpenEXR (brings Imath + libdeflate + OpenEXRCore + OpenEXR w/ DWAA/DWAB)
$ExrMarker = Join-Path $SdkDir "include\OpenEXR\ImfRgbaFile.h"
if ($Force -or -not (Test-Path $ExrMarker)) {
    $ExrSrc = Join-Path $SrcDir "openexr"
    if (-not (Test-Path $ExrSrc)) {
        Invoke-Checked "git" @("clone", "--depth", "1", "--branch", $OpenExrTag, "https://github.com/AcademySoftwareFoundation/openexr.git", $ExrSrc)
    }
    $ExrBuild = Join-Path $BuildDir "openexr"
    Invoke-Checked "cmake" @(
        "-S", $ExrSrc,
        "-B", $ExrBuild,
        "-G", "Visual Studio 17 2022",
        "-A", "x64",
        "-DCMAKE_INSTALL_PREFIX=$SdkDir",
        "-DBUILD_SHARED_LIBS=ON",
        "-DBUILD_TESTING=OFF",
        "-DOPENEXR_BUILD_TOOLS=OFF",
        "-DOPENEXR_BUILD_EXAMPLES=OFF",
        "-DOPENEXR_INSTALL_TOOLS=OFF",
        "-DOPENEXR_INSTALL_EXAMPLES=OFF",
        "-DOPENEXR_INSTALL_DOCS=OFF",
        "-DOPENEXR_BUILD_PYTHON=OFF"
    )
    Invoke-Checked "cmake" @("--build", $ExrBuild, "--config", "Release", "--parallel")
    Invoke-Checked "cmake" @("--install", $ExrBuild, "--config", "Release")
} else {
    Write-Host "OpenEXR already installed in $SdkDir" -ForegroundColor Green
}

# 2. OpenColorIO (reuses installed Imath; fetches expat/yaml-cpp/pystring/minizip-ng as needed)
$OcioMarker = Join-Path $SdkDir "include\OpenColorIO\OpenColorIO.h"
if ($Force -or -not (Test-Path $OcioMarker)) {
    $OcioSrc = Join-Path $SrcDir "opencolorio"
    if (-not (Test-Path $OcioSrc)) {
        Invoke-Checked "git" @("clone", "--depth", "1", "--branch", $OcioTag, "https://github.com/AcademySoftwareFoundation/OpenColorIO.git", $OcioSrc)
    }
    $OcioBuild = Join-Path $BuildDir "opencolorio"
    Invoke-Checked "cmake" @(
        "-S", $OcioSrc,
        "-B", $OcioBuild,
        "-G", "Visual Studio 17 2022",
        "-A", "x64",
        "-DCMAKE_INSTALL_PREFIX=$SdkDir",
        "-DCMAKE_PREFIX_PATH=$SdkDir",
        "-DBUILD_SHARED_LIBS=ON",
        "-DOCIO_BUILD_APPS=OFF",
        "-DOCIO_BUILD_PYTHON=OFF",
        "-DOCIO_BUILD_JAVA=OFF",
        "-DOCIO_BUILD_TESTS=OFF",
        "-DOCIO_BUILD_GPU_TESTS=OFF",
        "-DOCIO_BUILD_DOCS=OFF",
        "-DOCIO_INSTALL_EXT_PACKAGES=MISSING"
    )
    Invoke-Checked "cmake" @("--build", $OcioBuild, "--config", "Release", "--parallel")
    Invoke-Checked "cmake" @("--install", $OcioBuild, "--config", "Release")
} else {
    Write-Host "OpenColorIO already installed in $SdkDir" -ForegroundColor Green
}

Write-Host "`nNative SDK ready at: $SdkDir" -ForegroundColor Green
Get-ChildItem (Join-Path $SdkDir "bin") -Filter "*.dll" -ErrorAction SilentlyContinue | Select-Object Name
