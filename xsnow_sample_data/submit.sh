#!/bin/bash
# One entry point for every step. Run from a Fir login node:
#
#   ./submit.sh cells              # stations/glacier_cells.csv from the HRDPS DEM (login node)
#   ./submit.sh smet-test          # 3 days of GRIB -> $WORK/test/smet (check dz, units, QC)
#   ./submit.sh smet               # full season SMET for all sets           (Slurm)
#   ./submit.sh sno                # initial .sno files (login node, seconds)
#   ./submit.sh snowpack-test      # 2 sites, Sep 1 - Oct 15, own store       (Slurm)
#   ./submit.sh snowpack-glacier-test  # 2 glacier cells, Sep 1 - Oct 15, own store (Slurm)
#   ./submit.sh snowpack-sites     # 9 sites x 5 slopes -> ca2526_sites.zarr  (Slurm)
#   ./submit.sh snowpack-glacier   # Hwy 1 corridor cells x 5 slopes -> ca2526_glacier.zarr (Slurm)
#   ./submit.sh snowpack-rerun SET ID [ID ...]  # re-run stations into an existing store (Slurm)
#   ./submit.sh xsnow-convert SET  # raw store -> fixed view -> native xsnow store (Slurm)
#   ./submit.sh sample NAME        # named public sample (.nc) from a native store (Slurm)
#   ./submit.sh status             # queue + run summaries
#
# smet and sno run every set in $SETS (default "sites glacier"); e.g. SETS=glacier ./submit.sh smet
set -euo pipefail
SAMPLE_DIR="$(cd "$(dirname "$0")" && pwd)"
source "$SAMPLE_DIR/config.sh"
[ -n "$ACCOUNT" ] || { echo "No def-* account group found; export ACCOUNT=def-..." >&2; exit 1; }
mkdir -p "$LOG_DIR"

sb() {   # name time mem cpus script [extra exports]
    local name=$1 time=$2 mem=$3 cpus=$4 script=$5 extra=${6:-}
    sbatch --account="$ACCOUNT" --job-name="xs_$name" --time="$time" --mem="$mem" \
        --cpus-per-task="$cpus" --output="$LOG_DIR/${name}_%j.out" \
        --export="ALL,SAMPLE_DIR=$SAMPLE_DIR${extra:+,$extra}" "$script"
}

case "${1:-}" in
    cells)
        load_py
        python "$SAMPLE_DIR/stations/make_glacier_cells.py" --dem "$DEM_FILE" \
            --out "$SAMPLE_DIR/stations/glacier_cells.csv" ;;
    smet-test)
        sb smet_test 0:30:00 16G 4 "$SAMPLE_DIR/smet/run_smet.sh" "WORK=$WORK/test,MAX_DAYS=3" ;;
    smet)
        sb smet 4:00:00 48G 16 "$SAMPLE_DIR/smet/run_smet.sh" ;;
    sno)
        load_py
        for s in $SETS; do
            [ -f "$SMET_DIR/$s/points.csv" ] || { echo "no $SMET_DIR/$s/points.csv - run smet first" >&2; exit 1; }
            python "$SAMPLE_DIR/snowpack/make_sno.py" --csv "$SMET_DIR/$s/points.csv" --out "$SNO_DIR/$s" --date "$SIM_START"
        done ;;
    snowpack-test)
        sb snowpack_test 1:00:00 8G 2 "$SAMPLE_DIR/snowpack/run_snowpack.sh" \
           "SET=sites,TAG=sites_test,ONLY=2,NPAR=1,END=2025-10-15T00:00:00" ;;
    snowpack-glacier-test)
        sb snowpack_glacier_test 1:00:00 8G 2 "$SAMPLE_DIR/snowpack/run_snowpack.sh" \
           "SET=glacier,TAG=glacier_test,ONLY=2,NPAR=1,END=2025-10-15T00:00:00" ;;
    snowpack-sites)
        sb snowpack_sites 6:00:00 16G 8 "$SAMPLE_DIR/snowpack/run_snowpack.sh" "SET=sites" ;;
    snowpack-glacier)
        sb snowpack_glacier 24:00:00 96G 32 "$SAMPLE_DIR/snowpack/run_snowpack.sh" "SET=glacier" ;;
    snowpack-rerun)
        [ $# -ge 3 ] || { echo "usage: ./submit.sh snowpack-rerun sites|glacier ID [ID ...]" >&2; exit 1; }
        set_csv "$2" > /dev/null
        sb "snowpack_rerun_$2" 2:00:00 8G 1 "$SAMPLE_DIR/snowpack/run_snowpack.sh" "SET=$2,RERUN=${*:3}" ;;
    xsnow-convert)
        [ $# -eq 2 ] || { echo "usage: ./submit.sh xsnow-convert sites|glacier" >&2; exit 1; }
        set_csv "$2" > /dev/null
        sb "xsnow_convert_$2" 8:00:00 96G 8 "$SAMPLE_DIR/samples/convert_store.sh" "SET=$2" ;;
    sample)
        [ $# -eq 2 ] || { echo "usage: ./submit.sh sample NAME   (presets in samples/make_sample.sh)" >&2; exit 1; }
        sb "sample_$2" 2:00:00 32G 4 "$SAMPLE_DIR/samples/make_sample.sh" "SAMPLE=$2" ;;
    status)
        squeue -u "$USER" || true
        for r in "$RUN_DIR"/*/; do
            [ -f "$r/status.txt" ] && awk -v n="$(basename "$r")" '{last[$1]=$2} END {d=0; f=0; for (s in last) {d++; if (last[s]!=0) f++}; print n": "d" done, "f" failed"}' "$r/status.txt"
        done
        ls -t "$LOG_DIR" 2>/dev/null | head ;;
    *)
        sed -n '2,18p' "$0"; exit 1 ;;
esac
