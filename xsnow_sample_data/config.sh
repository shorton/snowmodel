#!/bin/bash
# Shared settings for the 2025-26 Canadian xsnow sample-data runs on Fir.
# Every other script sources this file. Override any value by exporting it first.

# ---- Where this folder lives (resolved at run time, e.g. ~/snowmodel/xsnow_sample_data on Fir) ----
SAMPLE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ---- Season ----
SEASON=${SEASON:-2026}                         # 2026 = winter 2025-26 (nwp_archives convention)
SEASON_START=${SEASON_START:-2025-09-01T00:00:00}    # first forcing hour and ZARR_TIME_ORIGIN
# SNOWPACK starts (.sno ProfileDate) one output step later: PSUM ACCUMULATE needs forcing
# before the first time step, so a start at the first SMET hour stops at once with
# "missing { precipitation }". Zarr slot 0 (Sep 1 00:00) stays empty; no snow then anyway.
SIM_START=${SIM_START:-2025-09-01T06:00:00}
SMET_END=${SMET_END:-2026-05-31T23:00:00}      # last forcing hour (all inside HRDPS_20260531.grib2)
SEASON_END=${SEASON_END:-2026-05-31T18:00:00}  # SNOWPACK end date (-e): last 6 h slot with forcing
OUTPUT_STEP_S=21600                            # 6 h profiles + timeseries
ZARR_TOTAL_TIMES=${ZARR_TOTAL_TIMES:-1092}     # 2025-09-01T00 .. 2026-05-31T18 every 6 h = 273 days x 4
# Must divide ZARR_TOTAL_TIMES: the plugin writes a short last (edge) chunk, which GDAL then
# rejects on rewrite ("has not expected size after filters"). Default 24 failed (1092 = 45x24 + 12).
ZARR_CHUNK_TIMES=${ZARR_CHUNK_TIMES:-28}       # 7 days; 1092 = 39 x 28
# Layer axis: same as ops (opera/zarr/models/zarr_master.ini), where the measured domain-wide
# maximum is 2465 layers. 400 stopped GLACIER_001 at 408. Empty layers are NaN fill and compress
# to almost nothing. ZARR_CHUNK_LAYERS is deliberately NOT set: the plugin default is the whole
# layer axis, and ops removed its explicit value for the same reason we hit (see below).
ZARR_MAX_LAYERS=${ZARR_MAX_LAYERS:-3500}
# Workaround for a GDAL 3.9.1 / plugin failure (ops lists "read-modify-write flush" as an open
# plugin gate): GDAL cannot re-load a chunk it wrote earlier in the same process ("Decompressed
# tile ... has not expected size after filters", although the tile on disk decompresses fine).
# So every chunk must be written exactly once:
#  - whole layer axis in one chunk (a 100-layer chunk alternated chunks every step past 100 layers);
#  - one flush per station, at the end of its run (the default 256 MB flushed mid-season).
# A full glacier season buffers a few hundred MB per station; 32 at once fit in 96G.
ZARR_FLUSH_MB=${ZARR_FLUSH_MB:-4096}

# ---- Inputs on Fir ----
NWP_ROOT=${NWP_ROOT:-/project/6005576/data/nwp}
GRIB_DIR=${GRIB_DIR:-$NWP_ROOT/hrdps/$SEASON}  # HRDPS_YYYYMMDD.grib2 (resampled daily files)
DEM_FILE=${DEM_FILE:-$NWP_ROOT/dem/HRDPS_DEM.grib2}

# ---- Software (installed in $HOME by setup/) ----
SOFT_DIR=${SOFT_DIR:-$HOME/software}
SRC_DIR=${SRC_DIR:-$SOFT_DIR/src}
SNOWPACK_PREFIX=${SNOWPACK_PREFIX:-$SOFT_DIR/snowpack-zarr}
SNOWPACK_BIN=$SNOWPACK_PREFIX/bin/snowpack
NWP_REPO=${NWP_REPO:-$HOME/scratch/nwp_archives}          # bitbucket sfu-arp/nwp_archives (archive2smet)
NWP_REPO_URL=${NWP_REPO_URL:-https://bitbucket.org/sfu-arp/nwp_archives.git}
METEOIO_URL=${METEOIO_URL:-https://gitlabext.wsl.ch/snow-models/meteoio.git}
METEOIO_BRANCH=${METEOIO_BRANCH:-master}
SNOWPACK_URL=${SNOWPACK_URL:-https://gitlabext.wsl.ch/snow-models/snowpack.git}
SNOWPACK_BRANCH=${SNOWPACK_BRANCH:-feature/zarr-plugin}
VENV_DIR=${VENV_DIR:-$HOME/python/archive2smet}            # same venv archive2smet uses

# Modules. GDAL_MODULE is written by setup/install_snowpack.sh once it has found
# a GDAL >= 3.7 with the Zarr driver; runs load exactly that module.
BUILD_MODULES=${BUILD_MODULES:-"StdEnv/2023 gcc cmake"}
PY_MODULES=${PY_MODULES:-"python scipy-stack eccodes proj"}
[ -f "$SNOWPACK_PREFIX/gdal_module.txt" ] && GDAL_MODULE=$(cat "$SNOWPACK_PREFIX/gdal_module.txt")

# ---- Work area (outputs) ----
WORK=${WORK:-$HOME/scratch/xsnow_sample_2526}
SMET_DIR=$WORK/smet          # smet/<set>/<ID>.smet
SNO_DIR=$WORK/sno            # sno/<set>/<ID>[1-4].sno
RUN_DIR=$WORK/runs           # runs/<set>/{ini, logs, *.zarr}
LOG_DIR=$WORK/logs

# ---- Station sets ----
# sites:   csv has `elev` -> TA/RH lapse-corrected from the HRDPS cell to the station elevation.
# glacier: no `elev`      -> uncorrected HRDPS field at the HRDPS DEM elevation.
# <set>  -> csv in stations/. Order of rows = order of slots in the Zarr store; keep it stable.
SETS=${SETS:-"sites glacier"}      # e.g. SETS=glacier ./submit.sh smet  to run one set alone
set_csv() { case "$1" in sites) echo "$SAMPLE_DIR/stations/sites.csv";; glacier) echo "$SAMPLE_DIR/stations/glacier_cells.csv";; *) echo "unknown set $1" >&2; return 1;; esac; }

# Slurm account: first def-* group (same rule as archive2smet/submit.sh)
ACCOUNT=${ACCOUNT:-$(groups | tr ' ' '\n' | grep '^def-' | head -n 1 || true)}

load_run_modules() {
    module purge
    module load $BUILD_MODULES ${GDAL_MODULE:-}
    export LD_LIBRARY_PATH="$SNOWPACK_PREFIX/lib:$SNOWPACK_PREFIX/lib64:${LD_LIBRARY_PATH:-}"
}
# ---- xsnow (explore/: native stores and sample subsets) ----
# Separate venv: xsnow needs Python >= 3.12, xarray >= 2026.7 and zarr 3, which must not
# leak into the archive2smet venv. Pinned to the commit the laptop env and nivix use.
XS_VENV_DIR=${XS_VENV_DIR:-$HOME/python/xsnow}
# mpi4py: the Alliance netCDF4 wheel is built with MPI and imports it (module, not a pip package)
XS_PY_MODULES=${XS_PY_MODULES:-"StdEnv/2023 python/3.12 mpi4py"}
XSNOW_URL=${XSNOW_URL:-https://gitlab.com/avacollabra/postprocessing/xsnow}
XSNOW_REV=${XSNOW_REV:-568530be367c4da52ff61748170c5f8c29f7ffe6}
SAMPLE_OUT=${SAMPLE_OUT:-$WORK/samples}       # public sample subsets (.nc + .zarr)
load_xs() {
    module purge
    module load $XS_PY_MODULES
    source "$XS_VENV_DIR/bin/activate"
}

load_py() {
    module purge
    module load $PY_MODULES
    source "$VENV_DIR/bin/activate"
}
