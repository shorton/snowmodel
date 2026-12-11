#!/bin/bash
# xsnow venv for explore/ (native stores, sample subsets). Run on a Fir LOGIN node
# (pip needs the internet for the xsnow git commit):
#     bash setup/setup_xsnow.sh
# Dependencies come from the Alliance wheelhouse (--no-index), as Alliance recommends; a
# package is taken from PyPI only if the wheelhouse lacks it, and the script says which.
# xsnow itself is not in any index: installed from its git commit with --no-deps.
# Re-running upgrades xsnow to $XSNOW_REV. For a clean venv: rm -rf $XS_VENV_DIR first.
set -euo pipefail
source "$(dirname "$0")/../config.sh"

module purge
module load $XS_PY_MODULES
if [ ! -d "$XS_VENV_DIR" ]; then
    echo "Creating $XS_VENV_DIR"
    virtualenv --no-download "$XS_VENV_DIR"
fi
source "$XS_VENV_DIR/bin/activate"
pip install --no-index --upgrade pip

# xsnow's requirements (its pyproject at $XSNOW_REV), plus numcodecs for zarr
DEPS=("netCDF4>=1.7.1" "numpy>=1.26" "pandas>=2.2,<4" "xarray>=2026.7" "dask>=2024.6"
      "zarr>=3.1.3" "numcodecs>=0.16.6,!=0.17.0" "filelock>=3.13" "bottleneck>=1.4"
      "pooch>=1.9.0" "tzdata" "psutil>=5.9.6")
FROM_PYPI=()
for d in "${DEPS[@]}"; do
    pip install --no-index "$d" > /dev/null 2>&1 || { pip install --prefer-binary "$d"; FROM_PYPI+=("$d"); }
done
pip install --no-deps --force-reinstall "xsnow @ git+$XSNOW_URL@$XSNOW_REV"
pip check
if [ ${#FROM_PYPI[@]} -gt 0 ]; then
    echo "Not in the wheelhouse, taken from PyPI: ${FROM_PYPI[*]}"
else
    echo "All dependencies from the Alliance wheelhouse"
fi

python - <<'EOF' || { echo "xsnow import failed. If netCDF4 is the problem, check the modules in XS_PY_MODULES (config.sh; mpi4py is needed) and re-run." >&2; exit 1; }
import importlib.metadata as md
import netCDF4, xarray, zarr, dask
import xsnow
from xsnow import convert_snowpack_zarr, to_zarr, to_netcdf  # noqa: F401
print(f"xsnow {md.version('xsnow')}, xarray {xarray.__version__}, zarr {zarr.__version__}, "
      f"dask {dask.__version__}, netCDF4 {netCDF4.__version__}: import OK")
EOF
