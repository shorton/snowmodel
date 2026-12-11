#!/bin/bash
# xsnow venv for explore/ (native stores, sample subsets). Run on a Fir LOGIN node
# (pip needs the internet for the xsnow git commit and anything not in the wheelhouse):
#     bash setup/setup_xsnow.sh
# Re-running upgrades xsnow to $XSNOW_REV in the existing venv.
set -euo pipefail
source "$(dirname "$0")/../config.sh"

module purge
module load $XS_PY_MODULES
if [ ! -d "$XS_VENV_DIR" ]; then
    echo "Creating $XS_VENV_DIR"
    virtualenv --no-download "$XS_VENV_DIR"
fi
source "$XS_VENV_DIR/bin/activate"
pip install --no-index --upgrade pip || pip install --upgrade pip
pip install "xsnow @ git+$XSNOW_URL@$XSNOW_REV"

python - <<'EOF' || { echo "xsnow import failed. If netCDF4 is the problem, check the modules in XS_PY_MODULES (config.sh; mpi4py is needed) and re-run." >&2; exit 1; }
import importlib.metadata as md
import netCDF4, xarray, zarr, dask
import xsnow
from xsnow import convert_snowpack_zarr, to_zarr, to_netcdf  # noqa: F401
print(f"xsnow {md.version('xsnow')}, xarray {xarray.__version__}, zarr {zarr.__version__}, "
      f"dask {dask.__version__}, netCDF4 {netCDF4.__version__}: import OK")
EOF
