#!/bin/bash
# Build MeteoIO + SNOWPACK (feature/zarr-plugin, PLUGIN_ZARRIO=ON) into $SNOWPACK_PREFIX.
# Run on a Fir LOGIN node (compute nodes have no internet for git clone):
#     bash setup/install_snowpack.sh
# Re-running pulls the latest commits and rebuilds.
set -euo pipefail
source "$(dirname "$0")/../config.sh"

JOBS=${JOBS:-8}
mkdir -p "$SRC_DIR" "$SNOWPACK_PREFIX"

# ---- 1. Modules: compiler, cmake, and a GDAL >= 3.7 that has the Zarr driver ----
module purge
module load $BUILD_MODULES

if [ -z "${GDAL_MODULE:-}" ]; then
    echo "Looking for a GDAL module >= 3.7 ..."
    GDAL_MODULE=$(module -t avail gdal 2>&1 | grep -oE '^gdal/[0-9][0-9.]*' | sort -V | tail -n 1 || true)
fi
if [ -z "$GDAL_MODULE" ]; then
    echo "ERROR: no gdal module found. Try: module spider gdal" >&2; exit 1
fi
module load "$GDAL_MODULE"
GDAL_VER=$(gdal-config --version 2>/dev/null || gdalinfo --version | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -n1)
echo "Using $GDAL_MODULE (GDAL $GDAL_VER)"
if [ "$(printf '%s\n3.7\n' "$GDAL_VER" | sort -V | head -n1)" != "3.7" ]; then
    echo "ERROR: GDAL $GDAL_VER < 3.7; ZarrIO needs >= 3.7. See 'module spider gdal'." >&2; exit 1
fi
GDAL_FORMATS=$(gdalinfo --formats 2>/dev/null || true)   # capture first: grep -q + pipefail can SIGPIPE
if ! grep -qi zarr <<< "$GDAL_FORMATS"; then
    echo "ERROR: $GDAL_MODULE has no Zarr driver." >&2; exit 1
fi
echo "$GDAL_MODULE" > "$SNOWPACK_PREFIX/gdal_module.txt"

# ---- 2. Sources ----
clone_or_pull() {   # url branch dir
    if [ -d "$3/.git" ]; then
        git -C "$3" fetch --quiet origin && git -C "$3" checkout --quiet "$2" && git -C "$3" pull --quiet --ff-only
    else
        git clone --branch "$2" "$1" "$3"
    fi
}
clone_or_pull "$METEOIO_URL"  "$METEOIO_BRANCH"  "$SRC_DIR/meteoio"
clone_or_pull "$SNOWPACK_URL" "$SNOWPACK_BRANCH" "$SRC_DIR/snowpack"

# ---- 3. MeteoIO ----
cmake -S "$SRC_DIR/meteoio" -B "$SRC_DIR/meteoio/build" \
    -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_INSTALL_PREFIX="$SNOWPACK_PREFIX" \
    -DCMAKE_INSTALL_RPATH="$SNOWPACK_PREFIX/lib" \
    -DBUILD_TESTING=OFF
cmake --build "$SRC_DIR/meteoio/build" -j "$JOBS"
cmake --install "$SRC_DIR/meteoio/build"

# ---- 4. SNOWPACK with ZarrIO ----
METEOIO_LIB=$(ls "$SNOWPACK_PREFIX"/lib*/libmeteoio.so | head -n1)
export LD_LIBRARY_PATH="$(dirname "$METEOIO_LIB"):${LD_LIBRARY_PATH:-}"
cmake -S "$SRC_DIR/snowpack" -B "$SRC_DIR/snowpack/build" \
    -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_INSTALL_PREFIX="$SNOWPACK_PREFIX" \
    -DCMAKE_INSTALL_RPATH="$SNOWPACK_PREFIX/lib" \
    -DMETEOIO_INCLUDE_DIR="$SNOWPACK_PREFIX/include" \
    -DMETEOIO_LIBRARY="$METEOIO_LIB" \
    -DPLUGIN_ZARRIO=ON \
    -DBUILD_TESTING=OFF
cmake --build "$SRC_DIR/snowpack/build" -j "$JOBS"
cmake --install "$SRC_DIR/snowpack/build"
install -m 755 "$SRC_DIR/snowpack/tools/zarr_station_index.sh" "$SNOWPACK_PREFIX/bin/"

# ---- 5. Record versions (archived next to every run) ----
{
    echo "built: $(date -Iseconds) on $(hostname)"
    echo "gdal_module: $GDAL_MODULE ($GDAL_VER)"
    echo "meteoio: $(git -C "$SRC_DIR/meteoio" rev-parse --abbrev-ref HEAD) $(git -C "$SRC_DIR/meteoio" rev-parse HEAD)"
    echo "snowpack: $(git -C "$SRC_DIR/snowpack" rev-parse --abbrev-ref HEAD) $(git -C "$SRC_DIR/snowpack" rev-parse HEAD)"
} > "$SNOWPACK_PREFIX/VERSIONS.txt"
cat "$SNOWPACK_PREFIX/VERSIONS.txt"

load_run_modules
"$SNOWPACK_BIN" --version 2>&1 | head -n 3 || true
echo "Done: $SNOWPACK_BIN"
