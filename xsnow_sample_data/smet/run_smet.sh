#!/bin/bash
# Slurm job body: SMET for every station set in one pass over the season's GRIB files.
# Submit with ../submit.sh smet   (or ../submit.sh smet-test for a 3-day check)
set -euo pipefail
source "${SAMPLE_DIR:?}/config.sh"
load_py

ARGS=()
for s in $SETS; do
    mkdir -p "$SMET_DIR/$s"
    ARGS+=(--set "$s" --csv "$(set_csv "$s")" --out "$SMET_DIR/$s")
done

python "$SAMPLE_DIR/smet/make_smet.py" "${ARGS[@]}" \
    --start "$SEASON_START" --end "$SMET_END" \
    --grib-dir "$GRIB_DIR" --dem "$DEM_FILE" --nwp-repo "$NWP_REPO" \
    --max-days "${MAX_DAYS:-0}"
