#!/usr/bin/env bash
set -euo pipefail

OPENEXR_TAG="${OPENEXR_TAG:-v3.3.2}"
OCIO_TAG="${OCIO_TAG:-v2.5.1}"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC_DIR="$ROOT/vendor/src"
BUILD_DIR="$ROOT/vendor/build"
SDK_DIR="$ROOT/vendor/sdk"
JOBS="${JOBS:-$(nproc 2>/dev/null || echo 4)}"

mkdir -p "$SRC_DIR" "$BUILD_DIR" "$SDK_DIR"

if [[ ! -f "$SDK_DIR/include/OpenEXR/ImfRgbaFile.h" ]]; then
    EXR_SRC="$SRC_DIR/openexr"
    [[ -d "$EXR_SRC" ]] || git clone --depth 1 --branch "$OPENEXR_TAG" https://github.com/AcademySoftwareFoundation/openexr.git "$EXR_SRC"
    cmake -S "$EXR_SRC" -B "$BUILD_DIR/openexr" \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_INSTALL_PREFIX="$SDK_DIR" \
        -DBUILD_SHARED_LIBS=ON \
        -DBUILD_TESTING=OFF \
        -DOPENEXR_BUILD_TOOLS=OFF \
        -DOPENEXR_BUILD_EXAMPLES=OFF \
        -DOPENEXR_INSTALL_TOOLS=OFF \
        -DOPENEXR_INSTALL_EXAMPLES=OFF \
        -DOPENEXR_INSTALL_DOCS=OFF \
        -DOPENEXR_BUILD_PYTHON=OFF
    cmake --build "$BUILD_DIR/openexr" -j "$JOBS"
    cmake --install "$BUILD_DIR/openexr"
fi

if [[ ! -f "$SDK_DIR/include/OpenColorIO/OpenColorIO.h" ]]; then
    OCIO_SRC="$SRC_DIR/opencolorio"
    [[ -d "$OCIO_SRC" ]] || git clone --depth 1 --branch "$OCIO_TAG" https://github.com/AcademySoftwareFoundation/OpenColorIO.git "$OCIO_SRC"
    cmake -S "$OCIO_SRC" -B "$BUILD_DIR/opencolorio" \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_INSTALL_PREFIX="$SDK_DIR" \
        -DCMAKE_PREFIX_PATH="$SDK_DIR" \
        -DBUILD_SHARED_LIBS=ON \
        -DOCIO_BUILD_APPS=OFF \
        -DOCIO_BUILD_PYTHON=OFF \
        -DOCIO_BUILD_JAVA=OFF \
        -DOCIO_BUILD_TESTS=OFF \
        -DOCIO_BUILD_GPU_TESTS=OFF \
        -DOCIO_BUILD_DOCS=OFF \
        -DOCIO_INSTALL_EXT_PACKAGES=MISSING
    cmake --build "$BUILD_DIR/opencolorio" -j "$JOBS"
    cmake --install "$BUILD_DIR/opencolorio"
fi

echo "Native SDK ready at: $SDK_DIR"
