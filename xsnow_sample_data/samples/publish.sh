#!/bin/bash
# Laptop: publish the sample data to the shared Drive folder (samples/gdrive).
# Executes canada_sample_data.ipynb against the samples, prints it to PDF with headless Chrome
# (Drive previews PDF, not .ipynb), checks nothing private got in, and copies to Drive:
#     canada_sample_data.pdf   the doc (what each file holds, how it was made, caveats, plots)
#     canada_sample_data.ipynb the same, executed
#     canada_*.nc              the samples
# The notebook in git stays without outputs; executed copies only go to Drive.
#
#     conda activate nivix && bash samples/publish.sh
# Env: CANADA_SAMPLES (folder with the .nc, default ~/data/xsnow_sample_2526/samples; must be
# under /mnt/c so Chrome can read the HTML), DEST (default samples/gdrive), CHROME.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
DATA=$(realpath "${CANADA_SAMPLES:-$HOME/data/xsnow_sample_2526/samples}")
DEST=${DEST:-$HERE/gdrive}
CHROME=${CHROME:-"/mnt/c/Program Files/Google/Chrome/Application/chrome.exe"}
NB=canada_sample_data
FILES=(canada_sites.nc canada_gridded.nc)

for f in "${FILES[@]}"; do [ -f "$DATA/$f" ] || { echo "missing $DATA/$f" >&2; exit 1; }; done
[ -d "$DEST" ] || { echo "no $DEST (link samples/gdrive to the Drive folder)" >&2; exit 1; }
[[ $DATA == /mnt/* ]] || { echo "CANADA_SAMPLES must be under /mnt/c (Chrome reads the HTML there)" >&2; exit 1; }

STAGE=$(mktemp -d -p "$DATA" .publish.XXXX)
trap 'rm -rf "$STAGE"' EXIT
cp "$HERE/$NB.ipynb" "$STAGE/"
# state the gridded sample's day, cell count and elevation range in the intro (the notebook says
# GRIDDED_DAY, GRIDDED_N and GRIDDED_ELEV; the day is picked on Fir by rank_days.py and the cells
# by stations/make_glacier_cells.py, so all three are read from the file)
python - "$DATA/canada_gridded.nc" "$STAGE/$NB.ipynb" <<'PY'
import sys, nbformat, netCDF4, pandas as pd
with netCDF4.Dataset(sys.argv[1]) as d:
    t = pd.to_datetime(netCDF4.num2date(d["time"][:], d["time"].units,
                                        only_use_cftime_datetimes=False,
                                        only_use_python_datetimes=True))
    n, alt = len(d.dimensions["location"]), d["altitude"][:]
if len(t) != 1:
    sys.exit(f"canada_gridded.nc has {len(t)} times, expected 1: re-cut it on Fir")
nb = nbformat.read(sys.argv[2], as_version=4)
day = f"{t[0]:%-d %B %Y}"
elev = f"{alt.min():.0f}\u2013{alt.max():.0f} m"
for k, v in {"GRIDDED_DAY": day, "GRIDDED_N": str(n), "GRIDDED_ELEV": elev}.items():
    if k not in nb.cells[0].source:
        sys.exit(f"{k} missing from the notebook intro")
    nb.cells[0].source = nb.cells[0].source.replace(k, v)
nbformat.write(nb, sys.argv[2])
print(f"canada_gridded: {day}, {n} cells, {elev}")
PY
CANADA_SAMPLES=$DATA jupyter nbconvert --to notebook --execute --inplace \
    --ExecutePreprocessor.timeout=1800 "$STAGE/$NB.ipynb"
jupyter nbconvert --to html "$STAGE/$NB.ipynb"
"$CHROME" --headless --disable-gpu --no-pdf-header-footer \
    --print-to-pdf="$(wslpath -w "$STAGE/$NB.pdf")" "$(wslpath -w "$STAGE/$NB.html")" 2>/dev/null
[ -s "$STAGE/$NB.pdf" ] || { echo "no PDF from Chrome" >&2; exit 1; }

# nothing private in what gets shared (export_subset.py drops these attributes)
if grep -lE "$USER@|/scratch/|/home/|/project/" "$STAGE/$NB.ipynb"; then
    echo "private strings in the executed notebook; fix the .nc attributes first" >&2; exit 1
fi

cp "$STAGE/$NB.pdf" "$STAGE/$NB.ipynb" "$DEST/"
# copy a sample only if it is new or changed since the last copy (a byte compare over Drive
# takes ~10 min per file); cp -p keeps the mtime, so a re-cut sample is newer than its copy
for f in "${FILES[@]}"; do
    # whole seconds: Drive keeps no sub-second times, so -nt would always see the local copy as newer
    if [ ! -f "$DEST/$f" ] || [ "$(stat -c %Y "$DATA/$f")" -gt "$(stat -c %Y "$DEST/$f")" ] ||
       [ "$(stat -c %s "$DATA/$f")" != "$(stat -c %s "$DEST/$f")" ]; then
        echo "copying $f"; cp -p "$DATA/$f" "$DEST/"
    fi
done
ls -la "$DEST/"
