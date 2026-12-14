# explore/: native xsnow stores and sample subsets

Steps 4–5 of the plan: turn the raw SNOWPACK stores into native xsnow stores (SI units), then cut
the subsets that become xsnow sample data. The main path runs **on Fir**; the laptop is for
looking at the results (nivix). The raw archive on Fir is only ever read.

| script | does |
|---|---|
| `fix_store.py` | finds and fixes what stops xsnow reading a raw store: lost `_ARRAY_DIMENSIONS`, `MS_Rain`/`MS_Snow` as per-step sums (→ rates). Run directly it fixes **in place** (laptop copy only); dry run by default. |
| `make_view.py` | Fir: a *view* of a raw store (links to its arrays, real copies only of what is fixed), with the fixes applied there. Writes never pass through a link. A few MB. |
| `convert_store.py` | view → native xsnow store (`convert_snowpack_zarr`, `profile` chunks: one location's season per chunk, one location per worker block, ~2 GB each), then checks: location ids = csv, time count, core units, no all-NaN core variable on 2026-02-01. |
| `convert_store.sh` | Slurm job for the two above (`./submit.sh xsnow-convert SET`). Refuses if `status.txt` lists failed stations (`ALLOW_FAILED=1` to override). |
| `export_subset.py` | days × UTC hours × locations → `<name>.nc` + `<name>.zarr`, layers trimmed. Refuses to write an all-NaN subset; reads both files back and compares HS/density. |
| `make_sample.sh` | Slurm job with the named sample presets (`./submit.sh sample NAME`). Presets: `canada_gridded`, `canada_sites`. |

## On Fir

```bash
cd ~/snowmodel/xsnow_sample_data
bash setup/setup_xsnow.sh                       # once: venv ~/python/xsnow, xsnow pinned to 568530b
./submit.sh snowpack-rerun glacier GLACIER_081 GLACIER_150   # if not done yet; check status
./submit.sh xsnow-convert glacier               # -> runs/glacier/ca2526_glacier_xsnow.zarr
./submit.sh sample canada_gridded               # -> $WORK/samples/canada_gridded.{nc,zarr,txt}
```

The convert log ends with `all checks passed`, or a `CHECK FAILED:` line per problem. It also lists
variables that are all NaN on the check day; measured HS/TSS and similar are expected there. To
re-check an existing store: `load_xs; python explore/convert_store.py VIEW DST --csv … --times 1091 --check-only`.
To cut a sample again, `OVERWRITE=1 ./submit.sh sample canada_gridded`. New samples go in
`make_sample.sh` as presets, so each selection is in git.

Layout under `runs/<set>/`: `ca2526_<set>.zarr` (raw), `ca2526_<set>_view.zarr` (+ `.stations.txt`;
links, safe to delete), `ca2526_<set>_xsnow.zarr` (+ `.VERSIONS.txt`).

Then move `$WORK/samples` (small) and, if wanted, the native store to the laptop with Globus.

## Laptop environment

Conda env `nivix` (Python 3.12). xsnow is not on PyPI, and nivix 0.9.0 needs xsnow `dev`
(it imports `ZarrPreviousStateExpired`, which is not in v1.1.0 or `main`):

```bash
conda create -n nivix python=3.12
conda activate nivix
pip install "xsnow @ git+https://gitlab.com/avacollabra/postprocessing/xsnow@568530be367c4da52ff61748170c5f8c29f7ffe6"
git clone https://gitlab.com/avalanche-warning/visualization/nivix.git ~/awsome/visualization/nivix
pip install -e ~/awsome/visualization/nivix
```

## Getting a store onto the laptop

On Fir, bundle it (no compression; the chunks are already zstd) and move it with Globus:

```bash
cd ~/scratch/xsnow_sample_2526/runs && tar -cf glacier_2526.tar glacier
```

Unpack it into the WSL file system, not under `/mnt/c` (`~/data` is a link to `C:\Users\horto\Data`):
nivix and xsnow read many small chunk files, which is slow across `/mnt/c`.

## Laptop session (raw copy)

```bash
conda activate nivix
python fix_store.py  STORE.zarr            # what needs fixing
python fix_store.py  STORE.zarr --apply    # in place: copies only
python export_subset.py STORE.zarr --start 2026-01-10 --end 2026-01-16 \
    --exclude GLACIER_081,GLACIER_150 --name canada_gridded --out-dir ~/xsdata/samples --lazy
```

`--lazy` streams with one chunk at a time (7 GB WSL). An earlier lazy export of this selection
from the raw copy wrote a file of NaN only (cause not found); the script now refuses that, but the
Fir path from the native store is the one to trust.

nivix: `--file` takes a `.nc`. For a `.zarr`, start it with the folder as data root and name the
store in the URL (open in the Windows browser; `localhost` reaches WSL):

```bash
nivix --file ~/xsdata/samples/canada_gridded.nc --no-browser --port 8013
nivix --root /path/to/glacier --no-browser --port 8013
#   http://localhost:8013/?file=/path/to/glacier/ca2526_glacier.zarr   (resolved path, no symlinks)
```

## Known store issues (Dec 2026 glacier run)

- GLACIER_081 and GLACIER_150 have no checkpoint (their run failed on the shared `time` write), so
  xsnow shows their 4 slope slots as 8 extra flat locations (166 instead of 158). Re-run them on
  Fir with `./submit.sh snowpack-rerun glacier GLACIER_081 GLACIER_150` before converting.
  `canada_gridded` leaves them out either way (`--exclude GLACIER_081,GLACIER_150`).
- Time slot 0 (2025-09-01T00) is empty and xsnow drops it: data starts 2025-09-01T06.
