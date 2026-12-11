#!/bin/bash
# Slurm job (via ./submit.sh xsnow-convert SET): raw SNOWPACK store -> fixed view -> native
# xsnow store, then checks. The raw store is only read.
#   runs/<set>/ca2526_<set>.zarr        raw (untouched)
#   runs/<set>/ca2526_<set>_view.zarr   links + fixes (make_view.py; a few MB)
#   runs/<set>/ca2526_<set>_xsnow.zarr  native xsnow store, SI units (convert_store.py)
# Env: SET (required), ALLOW_FAILED=1 to convert although status.txt lists failed stations.
set -uo pipefail
source "$SAMPLE_DIR/config.sh"
: "${SET:?SET=sites|glacier}"
RUN=$RUN_DIR/$SET
RAW=$RUN/ca2526_$SET.zarr
VIEW=$RUN/ca2526_${SET}_view.zarr
DST=$RUN/ca2526_${SET}_xsnow.zarr
CSV=$(set_csv "$SET") || exit 1

[ -d "$RAW" ] || { echo "ERROR: no $RAW" >&2; exit 1; }
[ -e "$DST" ] && { echo "ERROR: $DST exists; remove it to convert again" >&2; exit 1; }
FAILED=$(awk '{last[$1]=$2} END {for (s in last) if (last[s]!=0) printf "%s ", s}' "$RUN/status.txt")
if [ -n "$FAILED" ] && [ "${ALLOW_FAILED:-0}" != 1 ]; then
    echo "ERROR: failed stations in status.txt: $FAILED" >&2
    echo "  re-run them (./submit.sh snowpack-rerun $SET ...) or set ALLOW_FAILED=1" >&2
    exit 1
fi

load_xs
export MPI4PY_RC_INITIALIZE=0   # see convert_store.py: no MPI in these jobs
cd "$SAMPLE_DIR/explore" || exit 1
echo "== view $(date -u +%FT%TZ)"
rm -rf "$VIEW" "$VIEW.stations.txt"      # only links and small copies
python make_view.py "$RAW" "$VIEW" --station-index "$RUN/station_index.txt" || exit 1

echo "== convert $(date -u +%FT%TZ)"
python convert_store.py "$VIEW" "$DST" --csv "$CSV" --times $((ZARR_TOTAL_TIMES - 1)) \
    --workers "${SLURM_CPUS_PER_TASK:-1}"
rc=$?
python -c "import importlib.metadata as m; print('xsnow', m.version('xsnow'))" > "$DST.VERSIONS.txt" 2>&1
echo "$XSNOW_URL@$XSNOW_REV" >> "$DST.VERSIONS.txt"
du -sh "$DST"
echo "== done rc=$rc $(date -u +%FT%TZ)"
exit $rc
