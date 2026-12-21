<#
.SYNOPSIS
    Builds Multi-Converter (Rust release) and packages a portable Windows folder
    under dist\windows\Multi-Converter\ with all OpenEXR/OCIO DLLs and ACES-1.3 assets.
#>
[CmdletBinding()]
param(
    [switch]$SkipBuild,
    [switch]$CreateZip
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$SdkBin   = Join-Path $RepoRoot "vendor\sdk\bin"
$OutDir   = Join-Path $RepoRoot "dist\windows\Multi-Converter"

if (-not (Test-Path $SdkBin)) {
    throw "Native SDK not found at $SdkBin. Run scripts\build_native_deps.ps1 first."
}

if (-not $SkipBuild) {
    Write-Host "Building Multi-Converter (release)..." -ForegroundColor Cyan
    Push-Location $RepoRoot
    try {
        & cargo build --release -p mc-app
        if ($LASTEXITCODE -ne 0) {
            throw "cargo build --release -p mc-app failed (exit $LASTEXITCODE)"
        }
    } finally {
        Pop-Location
    }
}

$ExeSrc = Join-Path $RepoRoot "target\release\Multi-Converter.exe"
if (-not (Test-Path $ExeSrc)) {
    throw "Release binary not found at $ExeSrc"
}

Write-Host "Staging portable package at $OutDir..." -ForegroundColor Cyan
if (Test-Path $OutDir) {
    Remove-Item -Recurse -Force $OutDir
}
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

# 1. Executable
Copy-Item -Force $ExeSrc (Join-Path $OutDir "Multi-Converter.exe")

# 2. Native OpenEXR + OpenColorIO DLLs
Get-ChildItem -Path $SdkBin -Filter "*.dll" | ForEach-Object {
    Copy-Item -Force $_.FullName (Join-Path $OutDir $_.Name)
}

# 3. Bundled ACES 1.3 OCIO config & LUTs
$OcioSrc = Join-Path $RepoRoot "assets\ocio"
if (Test-Path $OcioSrc) {
    Copy-Item -Recurse -Force $OcioSrc (Join-Path $OutDir "assets\ocio")
}

# 4. Icon & documentation
foreach ($doc in @("icon.png", "README.md", "CHANGELOG.md")) {
    $src = Join-Path $RepoRoot $doc
    if (Test-Path $src) {
        Copy-Item -Force $src (Join-Path $OutDir $doc)
    }
}

if ($CreateZip) {
    $ZipPath = Join-Path $RepoRoot "dist\windows\Multi-Converter-Windows-x64.zip"
    if (Test-Path $ZipPath) {
        Remove-Item -Force $ZipPath
    }
    Compress-Archive -Path $OutDir -DestinationPath $ZipPath -Force
    Write-Host "Created archive: $ZipPath" -ForegroundColor Green
}

Write-Host "Windows package ready: $OutDir" -ForegroundColor Green
