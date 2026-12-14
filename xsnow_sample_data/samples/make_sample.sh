#!/bin/bash
# Slurm job (via ./submit.sh sample NAME): cut a named public sample from a native store.
# Each sample is a preset here, so its selection lives in git, not in a shell history.
# Writes $SAMPLE_OUT/<NAME>.nc (+ <NAME>.txt with the command and versions; internal, not shared).
set -uo pipefail
source "$SAMPLE_DIR/config.sh"
: "${SAMPLE:?SAMPLE=<preset name>}"

# Only the station ids of the set's csv are kept (--csv): the Dec 2026 glacier store still has
# 5 cells dropped from glacier_cells.csv afterwards.
PICK_DAY=
case "$SAMPLE" in
    canada_gridded)
        # GLACIER subregion, every cell and slope, at 00 UTC on the one day of the season with
        # the largest spread across cells and slopes in new snow and Sk38 (rank_days.py)
        SET=glacier
        PICK_DAY=1
        NOTE="00 UTC on the day with the largest spread across cells and slopes in HN24 and weakest-layer Sk38 (rank_days.py)"
        ARGS=(--hours 0) ;;
    canada_sites)
        # the 9 research sites, flat slope only, every 6 h step of the season
        SET=sites
        NOTE="whole season, flat slope"
        ARGS=(--hours all --inclination 0) ;;
    *)
        echo "unknown sample $SAMPLE (presets: canada_gridded, canada_sites)" >&2; exit 1 ;;
esac

SRC=$RUN_DIR/$SET/ca2526_${SET}_xsnow.zarr
[ -d "$SRC" ] || { echo "ERROR: no $SRC; run ./submit.sh xsnow-convert $SET first" >&2; exit 1; }
load_xs
export MPI4PY_RC_INITIALIZE=0   # see convert_store.py: no MPI in these jobs
mkdir -p "$SAMPLE_OUT"
CSV=$(set_csv "$SET") || exit 1
if [ -n "$PICK_DAY" ]; then
    rank=$(python "$SAMPLE_DIR/samples/rank_days.py" "$SRC" --csv "$CSV") || exit 1
    echo "$rank"
    DAY=$(awk '/^best day:/ {print $3}' <<< "$rank")
    [ -n "$DAY" ] || { echo "ERROR: no day picked" >&2; exit 1; }
    ARGS+=(--start "$DAY" --end "$DAY")
fi
cmd=(python "$SAMPLE_DIR/samples/export_subset.py" "$SRC" "${ARGS[@]}" --csv "$CSV"
     --note "$NOTE" --name "$SAMPLE" --out-dir "$SAMPLE_OUT" ${OVERWRITE:+--overwrite})
echo "${cmd[*]}"
"${cmd[@]}" || exit 1
{
    echo "${cmd[*]}"
    [ -n "$PICK_DAY" ] && echo "$rank"
    echo "source: $SRC"
    cat "$SRC.VERSIONS.txt" 2>/dev/null
    grep -h snowpack_version "$RUN_DIR/$SET/ca2526_$SET.zarr/.zattrs" 2>/dev/null
    date -u +%FT%TZ
} > "$SAMPLE_OUT/$SAMPLE.txt"
ls -la "$SAMPLE_OUT"
