# samples/: from SNOWPACK stores to shared xsnow sample data

One chain from the raw SNOWPACK stores to the public sample data. The raw store is only ever read.

```
Fir     runs/SET/ca2526_SET.zarr              raw SNOWPACK store (archive, untouched)
          │ ./submit.sh xsnow-convert SET     make_view.py + convert_store.py
          ▼
        runs/SET/ca2526_SET_xsnow.zarr        native xsnow store, SI units, checked
          │ ./submit.sh sample NAME           make_sample.sh preset → export_subset.py
          ▼
        $WORK/samples/NAME.nc (+ NAME.txt)    small public subset, private attributes removed
          │ Globus → laptop ~/data/xsnow_sample_2526/samples/
          ▼
laptop  bash samples/publish.sh               run notebook → PDF → AvaCollabra Drive (gdrive/)
```

What is shared, in Drive `AvaCollabra/Projects/xsnow/sample_data_canada` (`gdrive` here is a link to it, laptop only, not in git):
- `canada_sample_data.pdf`: the single doc. It covers the files, how they were made, caveats and plots.
- `canada_sample_data.ipynb`: the same, executed.
- `canada_sites.nc`, `canada_gridded.nc`.

| file | does |
|---|---|
| `fix_store.py` | Finds what stops xsnow reading a raw store: lost `_ARRAY_DIMENSIONS`, and `MS_Rain`/`MS_Snow` as per-step sums (→ rates). Used by `make_view.py`. |
| `make_view.py` | A *view* of a raw store: links to its arrays, with real copies only of the fixed ones. Writes never pass through a link. A few MB. |
| `convert_store.py` | View → native store (`convert_snowpack_zarr`, `profile` chunks, one location per worker block, ~2 GB each). Then checks: location ids = csv, time count, core units, no all-NaN core variable on 2026-02-01. `--check-only` re-checks a store. |
| `convert_store.sh` | Slurm job for the two above. Refuses if `status.txt` lists failed stations (`ALLOW_FAILED=1` overrides). |
| `export_subset.py` | Days × UTC hours × slopes × locations in the station csv → `NAME.nc` (`--formats nc,zarr` adds Zarr). Trims layers and drops user, host and path attributes. Refuses an all-NaN subset; reads the output back and compares it. |
| `make_sample.sh` | Slurm job with the named presets, so each selection is in git: `canada_gridded` (one day, picked by `rank_days.py`), `canada_sites`. |
| `rank_days.py` | Ranks the Dec–Mar days of a native store by the spread (P90 − P10) of 24 h new snow across cells and slopes; the top day becomes `canada_gridded`. Sk38 was tried and dropped (see its docstring). |
| `canada_sample_data.ipynb` | The doc's source, kept in git without outputs. |
| `publish.sh` | Laptop: executes the notebook against the samples and prints it to PDF with headless Chrome. Refuses if the output holds user or path strings. Copies the PDF, ipynb and `.nc` to `gdrive/`. |

## On Fir

```bash
cd ~/snowmodel/xsnow_sample_data
bash setup/setup_xsnow.sh             # once: venv ~/python/xsnow, xsnow pinned to 568530b
./submit.sh xsnow-convert glacier     # and sites
./submit.sh sample canada_gridded     # and canada_sites; OVERWRITE=1 to redo
```

- The convert log ends with `all checks passed`, or one `CHECK FAILED:` line per problem. Variables that are all NaN on the check day are listed too; measured HS/TSS are expected there.
- `NAME.txt` next to each sample holds the command and versions. It is internal and not shared.
- Layout under `runs/SET/`:
  - `ca2526_SET.zarr`: raw.
  - `_view.zarr` (+ `.stations.txt`): links only, safe to delete.
  - `_xsnow.zarr` (+ `.VERSIONS.txt`).

## On the laptop

Conda env `nivix` (Python 3.12) with matplotlib, jupyter and nbconvert. xsnow is not on PyPI, and nivix 0.9.0 needs xsnow `dev`:

```bash
pip install "xsnow @ git+https://gitlab.com/avacollabra/postprocessing/xsnow@568530be367c4da52ff61748170c5f8c29f7ffe6"
pip install -e ~/awsome/visualization/nivix     # git clone https://gitlab.com/avalanche-warning/visualization/nivix.git
conda activate nivix && bash samples/publish.sh # ~8 min, ~5 GB RAM
nivix --file ~/data/xsnow_sample_2526/samples/canada_gridded.nc --no-browser --port 8013
```

- `CANADA_SAMPLES` must sit under `/mnt/c`, because Chrome reads the HTML from there. `~/data` is a link to `C:\Users\horto\Data`.
- Edit the notebook without saving outputs (or clear them) before committing.
- For a full native store on the laptop, put it in the WSL file system, not under `/mnt/c`: xsnow and nivix read many small chunk files.

## Known store issues (Dec 2026 glacier run)

- **The store has 158 cells, the csv 153.** GLACIER_081, 150 and 156–158 were dropped from the csv after the run. `convert_store.py` lists them as not in the csv, and `export_subset.py --csv` leaves them out of every sample.
- **Slot 0 is empty.** Time slot 0 (2025-09-01T00) has no data and xsnow drops it, so data starts at 2025-09-01T06.

Plugin and xsnow issues: `../DEVELOPER_NOTES.md`.
