#!/usr/bin/env bash
set -euo pipefail

# Builds Multi-Converter (Rust release) and packages a portable Linux folder
# under dist/linux/Multi-Converter/ with bundled OpenEXR/OCIO shared libs and ACES-1.3 assets.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
SDK_DIR="${REPO_ROOT}/vendor/sdk"
OUT_DIR="${REPO_ROOT}/dist/linux/Multi-Converter"

if [[ ! -d "${SDK_DIR}/lib" && ! -d "${SDK_DIR}/lib64" ]]; then
    echo "Native SDK not found at ${SDK_DIR}. Run scripts/build_native_deps.sh first." >&2
    exit 1
fi

echo "Building Multi-Converter (release)..."
(cd "${REPO_ROOT}" && cargo build --release -p mc-app)

BIN_SRC="${REPO_ROOT}/target/release/Multi-Converter"
if [[ ! -f "${BIN_SRC}" ]]; then
    echo "Release binary not found at ${BIN_SRC}" >&2
    exit 1
fi

echo "Staging portable package at ${OUT_DIR}..."
rm -rf "${OUT_DIR}"
mkdir -p "${OUT_DIR}/lib"

cp -f "${BIN_SRC}" "${OUT_DIR}/Multi-Converter"
chmod +x "${OUT_DIR}/Multi-Converter"

# Bundle shared libraries
for libdir in "${SDK_DIR}/lib" "${SDK_DIR}/lib64"; do
    if [[ -d "${libdir}" ]]; then
        cp -a "${libdir}"/*.so* "${OUT_DIR}/lib/" 2>/dev/null || true
    fi
done

# Set RPATH if patchelf is available, and also write a launcher script
if command -v patchelf >/dev/null 2>&1; then
    patchelf --set-rpath '$ORIGIN/lib' "${OUT_DIR}/Multi-Converter"
fi

cat > "${OUT_DIR}/run-multi-converter.sh" <<'EOF'
#!/usr/bin/env bash
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export LD_LIBRARY_PATH="${DIR}/lib:${LD_LIBRARY_PATH:-}"
exec "${DIR}/Multi-Converter" "$@"
EOF
chmod +x "${OUT_DIR}/run-multi-converter.sh"

# Bundled ACES 1.3 OCIO config & LUTs
if [[ -d "${REPO_ROOT}/assets/ocio" ]]; then
    mkdir -p "${OUT_DIR}/assets"
    cp -a "${REPO_ROOT}/assets/ocio" "${OUT_DIR}/assets/"
fi

for doc in icon.png README.md CHANGELOG.md; do
    if [[ -f "${REPO_ROOT}/${doc}" ]]; then
        cp -f "${REPO_ROOT}/${doc}" "${OUT_DIR}/${doc}"
    fi
done

echo "Linux package ready: ${OUT_DIR}"
