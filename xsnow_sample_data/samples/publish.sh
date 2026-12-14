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
for f in "${FILES[@]}"; do cmp -s "$DATA/$f" "$DEST/$f" || cp "$DATA/$f" "$DEST/"; done
ls -la "$DEST/"
