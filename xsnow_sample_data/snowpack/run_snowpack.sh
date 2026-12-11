#!/bin/bash
# Slurm job body: run SNOWPACK for one station set into one shared Zarr store.
#   SET=sites|glacier   NPAR=<parallel processes>   END=<override end date, for tests>
# Submit with ../submit.sh snowpack-sites | snowpack-glacier | snowpack-test
#
# Layout: stations/<set> csv order -> zarr_station_index.sh (5 slots per station:
# ID, ID1..ID4) -> ZARR_STATION_INDEX_FILE. ZARR_CHUNK_LOCATIONS = 5, so every process
# owns exactly one whole chunk and processes never share a chunk file.
# The first station runs alone with ZARR_ARCHIVE_INIT (creates the arrays); the rest
# then run concurrently with ZARR_SHARED_ARCHIVE.
set -uo pipefail
source "${SAMPLE_DIR:?}/config.sh"
SET=${SET:?set SET=sites|glacier}
NPAR=${NPAR:-${SLURM_CPUS_PER_TASK:-4}}
END=${END:-$SEASON_END}
TAG=${TAG:-$SET}                          # store/run name (snowpack-test uses "<set>_test")
RUN=$RUN_DIR/$TAG
STORE=$RUN/ca2526_${TAG}.zarr

load_run_modules
[ -x "$SNOWPACK_BIN" ] || { echo "no SNOWPACK at $SNOWPACK_BIN; run setup/install_snowpack.sh" >&2; exit 1; }

mkdir -p "$RUN/logs" "$RUN/output"
CSV=$(set_csv "$SET")
LIST=$RUN/stations.txt
tail -n +2 "$CSV" | cut -d, -f1 | tr -d '\r' | grep -v '^$' > "$LIST"
[ -n "${ONLY:-}" ] && head -n "$ONLY" "$LIST" > "$LIST.tmp" && mv "$LIST.tmp" "$LIST"

# The store layout is fixed when the archive is created: refuse to append to an old one.
if [ -e "$STORE" ]; then
    echo "ERROR: $STORE exists. Move/delete it first (layout and time axis are fixed at creation)." >&2
    exit 1
fi

"$SNOWPACK_PREFIX/bin/zarr_station_index.sh" "$LIST" 5 > "$RUN/station_index.txt"
NLOC=$(wc -l < "$RUN/station_index.txt")

# Every Zarr dimension must divide evenly into chunks (the plugin writes short edge chunks
# that GDAL cannot read back).
for d in "times $ZARR_TOTAL_TIMES $ZARR_CHUNK_TIMES" "locations $NLOC 5"; do
    set -- $d
    [ $(($2 % $3)) -eq 0 ] || { echo "ERROR: $1: $2 is not a multiple of the chunk size $3" >&2; exit 1; }
done

# Inputs present?
for s in $(cat "$LIST"); do
    [ -f "$SMET_DIR/$SET/$s.smet" ] || { echo "missing $SMET_DIR/$SET/$s.smet" >&2; exit 1; }
    for k in "" 1 2 3 4; do
        [ -f "$SNO_DIR/$SET/$s$k.sno" ] || { echo "missing $SNO_DIR/$SET/$s$k.sno (run ./submit.sh sno)" >&2; exit 1; }
    done
done

# Sites also write .pro files, so xsnow's PRO and Zarr readers can be compared on the same run.
PROF_FORMAT="ZARR"
[ "$SET" = "sites" ] && PROF_FORMAT="ZARR PRO"

write_ini() {   # $1 = ini path, $2 = extra [Output] lines
    cat > "$1" <<EOF
[GENERAL]
IMPORT_BEFORE = $SAMPLE_DIR/snowpack/master_ops2526.ini

[SNOWPACK]
# Same as the ops Zarr chain (opera/zarr/models/zarr_master.ini). Explicit; the default is
# already FALSE and the HRDPS SMET has no TSS.
MEAS_TSS = FALSE

[SNOWPACKADVANCED]
# Parity with the 2025-26 ops season. feature/zarr-plugin carries SNOWPACK master's stability
# fix (b05aa537, ON by default); the 2025-26 ops binary predates it. Ops sets TRUE for the same
# reason. Flip to FALSE only as a deliberate modelling decision (Simon).
LEGACY_STABILITY_BUG = TRUE

[INPUT]
METEOPATH = $SMET_DIR/$SET
SNOWPATH = $SNO_DIR/$SET

[OUTPUT]
METEOPATH = $RUN/output
SNOWPATH = $RUN/output
EXPERIMENT = ca2526
TS_FORMAT = ZARR
TS_DAYS_BETWEEN = 0.25
PROF_FORMAT = $PROF_FORMAT
PROF_DAYS_BETWEEN = 0.25
PROF_START = 0
TS_START = 0
SNOW = ZARR
ZARR_PATH = $STORE
ZARR_COMPRESSION = zstd
ZARR_CLEVEL = 3
ZARR_MAX_LAYERS = $ZARR_MAX_LAYERS
ZARR_FLUSH_MB = $ZARR_FLUSH_MB
ZARR_TOTAL_LOCATIONS = $NLOC
ZARR_TOTAL_TIMES = $ZARR_TOTAL_TIMES
ZARR_TIME_ORIGIN = $SEASON_START
ZARR_TIME_STEP = $OUTPUT_STEP_S
ZARR_CHUNK_TIMES = $ZARR_CHUNK_TIMES
ZARR_CHUNK_LOCATIONS = 5
ZARR_STATION_INDEX_FILE = $RUN/station_index.txt
ZARR_SHARED_ARCHIVE = TRUE
$2
EOF
}
write_ini "$RUN/run.ini" ""
write_ini "$RUN/init.ini" "ZARR_ARCHIVE_INIT = TRUE"

# Provenance next to the store
cp "$SNOWPACK_PREFIX/VERSIONS.txt" "$RUN/" 2>/dev/null || true
cp "$SAMPLE_DIR/snowpack/master_ops2526.ini" "$CSV" "$RUN/"
cp "$SMET_DIR/$SET/smet_qc.csv" "$SMET_DIR/$SET/points.csv" "$RUN/" 2>/dev/null || true

run_one() {   # $1 = station, $2 = ini
    "$SNOWPACK_BIN" -c "$2" -s "$1" -e "$END" > "$RUN/logs/$1.log" 2>&1
    local rc=$?
    # SNOWPACK exits 0 when it stops early for lack of forcing: treat that as a failure.
    if [ $rc -eq 0 ] && grep -q "No valid data for station" "$RUN/logs/$1.log"; then rc=90; fi
    echo "$1 $rc" >> "$RUN/status.txt"
    return $rc
}
export -f run_one
# Parallelism is one SNOWPACK process per CPU (xargs below): no threads inside a process.
export OMP_NUM_THREADS=1 GDAL_NUM_THREADS=1
export SNOWPACK_BIN RUN END LD_LIBRARY_PATH

: > "$RUN/status.txt"
FIRST=$(head -n 1 "$LIST")
echo "$(date '+%F %T') init run: $FIRST ($NLOC slots, end $END)"
if ! run_one "$FIRST" "$RUN/init.ini"; then
    echo "ERROR: init run failed, see $RUN/logs/$FIRST.log" >&2; tail -n 30 "$RUN/logs/$FIRST.log" >&2; exit 1
fi
if [ ! -d "$STORE" ]; then
    echo "ERROR: init run did not create $STORE, see $RUN/logs/$FIRST.log" >&2; tail -n 30 "$RUN/logs/$FIRST.log" >&2; exit 1
fi

N=$(($(wc -l < "$LIST") - 1))
echo "$(date '+%F %T') running $N more stations, $NPAR at a time"
tail -n +2 "$LIST" | xargs -r -P "$NPAR" -I{} bash -c 'run_one "$1" "$RUN/run.ini"' _ {}

FAILED=$(awk '$2 != 0' "$RUN/status.txt" | wc -l)
echo "$(date '+%F %T') done: $(wc -l < "$RUN/status.txt") runs, $FAILED failed"
awk '$2 != 0 {print "  failed:", $1}' "$RUN/status.txt"
if [ -f "$STORE/_WRITE_INCOMPLETE" ]; then
    echo "ERROR: store marked incomplete:"; cat "$STORE/_WRITE_INCOMPLETE"; exit 1
fi
du -sh "$STORE"
[ "$FAILED" -eq 0 ]
