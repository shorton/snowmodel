#!/bin/bash
# Slurm job (via ./submit.sh sample NAME): cut a named public sample from a native store.
# Each sample is a preset here, so its selection lives in git, not in a shell history.
# Writes $SAMPLE_OUT/<NAME>.nc and <NAME>.zarr (+ <NAME>.txt with the command and versions).
set -uo pipefail
source "$SAMPLE_DIR/config.sh"
: "${SAMPLE:?SAMPLE=<preset name>}"

case "$SAMPLE" in
    canada_gridded)
        # GLACIER subregion, every cell and slope, one week at 00 UTC. 081 and 150 stay out
        # (their first run lost its checkpoint; left out by choice even after the rerun).
        SET=glacier
        ARGS=(--start 2026-01-10 --end 2026-01-16 --hours 0 --exclude GLACIER_081,GLACIER_150) ;;
    canada_sites)
        # the 9 research sites, flat slope only, every 6 h step of the season
        SET=sites
        ARGS=(--hours all --inclination 0) ;;
    *)
        echo "unknown sample $SAMPLE (presets: canada_gridded, canada_sites)" >&2; exit 1 ;;
esac

SRC=$RUN_DIR/$SET/ca2526_${SET}_xsnow.zarr
[ -d "$SRC" ] || { echo "ERROR: no $SRC; run ./submit.sh xsnow-convert $SET first" >&2; exit 1; }
load_xs
export MPI4PY_RC_INITIALIZE=0   # see convert_store.py: no MPI in these jobs
mkdir -p "$SAMPLE_OUT"
cmd=(python "$SAMPLE_DIR/explore/export_subset.py" "$SRC" "${ARGS[@]}" --name "$SAMPLE"
     --out-dir "$SAMPLE_OUT" ${OVERWRITE:+--overwrite})
echo "${cmd[*]}"
"${cmd[@]}" || exit 1
{
    echo "${cmd[*]}"
    echo "source: $SRC"
    cat "$SRC.VERSIONS.txt" 2>/dev/null
    grep -h snowpack_version "$RUN_DIR/$SET/ca2526_$SET.zarr/.zattrs" 2>/dev/null
    date -u +%FT%TZ
} > "$SAMPLE_OUT/$SAMPLE.txt"
ls -la "$SAMPLE_OUT"
