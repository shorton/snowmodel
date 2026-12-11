#!/bin/bash
# Python side: clone/update nwp_archives (for archive2smet's GRIB extraction) and make sure
# the archive2smet venv exists. Run on a Fir LOGIN node:
#     bash setup/setup_python.sh
set -euo pipefail
source "$(dirname "$0")/../config.sh"

if [ -d "$NWP_REPO/.git" ]; then
    echo "Updating $NWP_REPO"
    git -C "$NWP_REPO" pull --ff-only
else
    echo "Cloning $NWP_REPO_URL -> $NWP_REPO (bitbucket will ask for your app password)"
    git clone "$NWP_REPO_URL" "$NWP_REPO"
fi

if [ ! -d "$VENV_DIR" ]; then
    bash "$NWP_REPO/archive2smet/setup_home_venv.sh"
else
    echo "Venv exists: $VENV_DIR"
fi

load_py
python -c "import sys; sys.path.insert(0, '$NWP_REPO/archive2smet'); import archive2smet; print('archive2smet import OK')"
