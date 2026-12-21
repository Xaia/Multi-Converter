#!/usr/bin/env bash
set -euo pipefail

# Packages Multi-Converter Linux release into:
#   - Multi-Converter-Linux-x64.tar.gz           (Portable tarball)
#   - Multi-Converter-<VER>-x86_64.AppImage      (Universal Linux AppImage)
#   - multi-converter_<VER>_amd64.deb            (Debian / Ubuntu / Mint / Pop!_OS)
#   - multi-converter-<VER>-1.x86_64.rpm         (Fedora / RHEL / Rocky / openSUSE)
#   - multi-converter-<VER>-1-x86_64.pkg.tar.zst (Arch / Manjaro / CachyOS)
#
# Runs entirely in user-space (no sudo / root required).

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
STAGE_DIR="${REPO_ROOT}/dist/linux/Multi-Converter"
OUT_ROOT="${1:-${REPO_ROOT}/dist/linux}"
VERSION="${2:-$(grep -m1 '^version = ' "${REPO_ROOT}/Cargo.toml" | sed -E 's/version = "([^"]+)"/\1/')}"

if [[ ! -x "${STAGE_DIR}/Multi-Converter" ]]; then
    echo "Staged Linux binary not found at ${STAGE_DIR}; running package_linux.sh..."
    bash "${SCRIPT_DIR}/package_linux.sh"
fi

mkdir -p "${OUT_ROOT}"
WORK_DIR="$(mktemp -d)"
trap 'rm -rf "${WORK_DIR}"' EXIT

echo "=== Packaging Multi-Converter v${VERSION} Linux artifacts into ${OUT_ROOT} ==="

# Shared desktop entry + wrapper
cat > "${WORK_DIR}/multi-converter.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Multi-Converter
Comment=Fast native video, image sequence, EXR/ACES & quick-edit desktop tool
Exec=multi-converter %F
Icon=multi-converter
Terminal=false
Categories=AudioVideo;Video;Graphics;
StartupWMClass=Multi-Converter
EOF

cat > "${WORK_DIR}/multi-converter-wrapper.sh" <<'EOF'
#!/usr/bin/env bash
exec /opt/multi-converter/run-multi-converter.sh "$@"
EOF
chmod 0755 "${WORK_DIR}/multi-converter-wrapper.sh"

# 1. Portable tar.gz
echo "[1/5] Building portable .tar.gz..."
tar -C "${REPO_ROOT}/dist/linux" -czf "${OUT_ROOT}/Multi-Converter-Linux-x64.tar.gz" Multi-Converter

# 2. Debian / Ubuntu .deb (via native dpkg-deb)
echo "[2/5] Building .deb package..."
DEB_ROOT="${WORK_DIR}/deb"
mkdir -p \
    "${DEB_ROOT}/DEBIAN" \
    "${DEB_ROOT}/opt/multi-converter" \
    "${DEB_ROOT}/usr/bin" \
    "${DEB_ROOT}/usr/share/applications" \
    "${DEB_ROOT}/usr/share/icons/hicolor/512x512/apps" \
    "${DEB_ROOT}/usr/share/icons/hicolor/scalable/apps"

cp -a "${STAGE_DIR}/." "${DEB_ROOT}/opt/multi-converter/"
cp "${WORK_DIR}/multi-converter-wrapper.sh" "${DEB_ROOT}/usr/bin/multi-converter"
cp "${WORK_DIR}/multi-converter.desktop" "${DEB_ROOT}/usr/share/applications/multi-converter.desktop"
cp "${REPO_ROOT}/icon.png" "${DEB_ROOT}/usr/share/icons/hicolor/512x512/apps/multi-converter.png"
if [[ -f "${REPO_ROOT}/assets/icons/icon.svg" ]]; then
    cp "${REPO_ROOT}/assets/icons/icon.svg" "${DEB_ROOT}/usr/share/icons/hicolor/scalable/apps/multi-converter.svg"
fi

INSTALLED_KB="$(du -sk "${DEB_ROOT}/opt" | awk '{print $1}')"
cat > "${DEB_ROOT}/DEBIAN/control" <<EOF
Package: multi-converter
Version: ${VERSION}
Section: video
Priority: optional
Architecture: amd64
Installed-Size: ${INSTALLED_KB}
Depends: libc6, libstdc++6, libasound2t64 | libasound2, libx11-6
Recommends: ffmpeg
Maintainer: Xaia <https://multiconverter.xaia.ovh>
Homepage: https://multiconverter.xaia.ovh/
Description: Fast native video, EXR/ACES & quick-edit desktop converter
 Native Rust + egui/wgpu desktop converter with built-in OpenEXR 3.3,
 OpenColorIO 2.5 (ACES 2.0 CG/Studio & ACES 1.3), and audio-synced Quick Edit.
EOF

dpkg-deb --root-owner-group --build "${DEB_ROOT}" "${OUT_ROOT}/multi-converter_${VERSION}_amd64.deb"

# 3. Universal Linux AppImage (type2 runtime + squashfs)
echo "[3/5] Building .AppImage..."
APPDIR="${WORK_DIR}/Multi-Converter.AppDir"
mkdir -p \
    "${APPDIR}/usr/bin" \
    "${APPDIR}/usr/share/icons/hicolor/512x512/apps" \
    "${APPDIR}/usr/share/icons/hicolor/scalable/apps"

cp -a "${STAGE_DIR}/." "${APPDIR}/usr/bin/"
cp "${REPO_ROOT}/icon.png" "${APPDIR}/multi-converter.png"
cp "${REPO_ROOT}/icon.png" "${APPDIR}/.DirIcon"
cp "${REPO_ROOT}/icon.png" "${APPDIR}/usr/share/icons/hicolor/512x512/apps/multi-converter.png"
if [[ -f "${REPO_ROOT}/assets/icons/icon.svg" ]]; then
    cp "${REPO_ROOT}/assets/icons/icon.svg" "${APPDIR}/usr/share/icons/hicolor/scalable/apps/multi-converter.svg"
fi

cat > "${APPDIR}/multi-converter.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Multi-Converter
Comment=Fast native video, image sequence, EXR/ACES & quick-edit desktop tool
Exec=Multi-Converter %F
Icon=multi-converter
Terminal=false
Categories=AudioVideo;Video;Graphics;
StartupWMClass=Multi-Converter
EOF

cat > "${APPDIR}/AppRun" <<'EOF'
#!/usr/bin/env bash
HERE="$(dirname "$(readlink -f "${0}")")"
export LD_LIBRARY_PATH="${HERE}/usr/bin/lib:${LD_LIBRARY_PATH:-}"
exec "${HERE}/usr/bin/Multi-Converter" "$@"
EOF
chmod 0755 "${APPDIR}/AppRun"

RUNTIME_CACHE="${HOME}/.cache/mc-packaging/runtime-x86_64"
mkdir -p "$(dirname "${RUNTIME_CACHE}")"
if [[ ! -s "${RUNTIME_CACHE}" ]]; then
    curl -fsSL "https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64" -o "${RUNTIME_CACHE}"
fi

mksquashfs "${APPDIR}" "${WORK_DIR}/app.squashfs" -root-owned -noappend -comp zstd >/dev/null
APPIMAGE_OUT="${OUT_ROOT}/Multi-Converter-${VERSION}-x86_64.AppImage"
cat "${RUNTIME_CACHE}" "${WORK_DIR}/app.squashfs" > "${APPIMAGE_OUT}"
chmod 0755 "${APPIMAGE_OUT}"

# 4 & 5. Fedora/RHEL .rpm and Arch .pkg.tar.zst via standalone nfpm
echo "[4/5 & 5/5] Building .rpm and Arch .pkg.tar.zst via nfpm..."
NFPM_BIN="${HOME}/.cache/mc-packaging/nfpm"
if [[ ! -x "${NFPM_BIN}" ]]; then
    NFPM_VER="2.41.2"
    curl -fsSL "https://github.com/goreleaser/nfpm/releases/download/v${NFPM_VER}/nfpm_${NFPM_VER}_Linux_x86_64.tar.gz" \
        -o "${WORK_DIR}/nfpm.tar.gz"
    tar -xzf "${WORK_DIR}/nfpm.tar.gz" -C "${WORK_DIR}" nfpm
    cp "${WORK_DIR}/nfpm" "${NFPM_BIN}"
    chmod 0755 "${NFPM_BIN}"
fi

cat > "${WORK_DIR}/nfpm.yaml" <<EOF
name: multi-converter
arch: amd64
platform: linux
version: "${VERSION}"
release: "1"
section: video
priority: optional
maintainer: "Xaia <https://multiconverter.xaia.ovh>"
description: |
  Fast native video, image sequence, EXR/ACES & quick-edit desktop converter.
  Built with Rust + egui/wgpu, native OpenEXR 3.3, and OpenColorIO 2.5 (ACES 2.0 CG/Studio & ACES 1.3).
vendor: Xaia
homepage: https://multiconverter.xaia.ovh/
license: MIT
contents:
  - src: "${STAGE_DIR}/"
    dst: /opt/multi-converter
    type: tree
  - src: "${WORK_DIR}/multi-converter-wrapper.sh"
    dst: /usr/bin/multi-converter
    file_info:
      mode: 0755
  - src: "${WORK_DIR}/multi-converter.desktop"
    dst: /usr/share/applications/multi-converter.desktop
    file_info:
      mode: 0644
  - src: "${REPO_ROOT}/icon.png"
    dst: /usr/share/icons/hicolor/512x512/apps/multi-converter.png
    file_info:
      mode: 0644
  - src: "${REPO_ROOT}/assets/icons/icon.svg"
    dst: /usr/share/icons/hicolor/scalable/apps/multi-converter.svg
    file_info:
      mode: 0644
overrides:
  rpm:
    recommends:
      - ffmpeg
  archlinux:
    recommends:
      - "ffmpeg: required for video transcoding and audio playback"
EOF

"${NFPM_BIN}" package --config "${WORK_DIR}/nfpm.yaml" --packager rpm --target "${OUT_ROOT}/multi-converter-${VERSION}-1.x86_64.rpm"
"${NFPM_BIN}" package --config "${WORK_DIR}/nfpm.yaml" --packager archlinux --target "${OUT_ROOT}/multi-converter-${VERSION}-1-x86_64.pkg.tar.zst"

echo "=== All Linux packages ready ==="
ls -lh \
    "${OUT_ROOT}/Multi-Converter-Linux-x64.tar.gz" \
    "${OUT_ROOT}/Multi-Converter-${VERSION}-x86_64.AppImage" \
    "${OUT_ROOT}/multi-converter_${VERSION}_amd64.deb" \
    "${OUT_ROOT}/multi-converter-${VERSION}-1.x86_64.rpm" \
    "${OUT_ROOT}/multi-converter-${VERSION}-1-x86_64.pkg.tar.zst"
