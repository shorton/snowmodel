# Canadian xsnow sample data, winter 2025-26 (Fir)

HRDPS → SMET → SNOWPACK (`feature/zarr-plugin`) → two Zarr stores:

| Store | Points | Forcing | Slots (×5: flat + 38° N/E/S/W) |
|---|---|---|---|
| `ca2526_sites.zarr` | 9 stations (`stations/sites.csv`) | nearest HRDPS cell, TA/RH lapse-corrected to station elevation | 45 |
| `ca2526_glacier.zarr` | 155 ops cells of the GLACIER subregion (`stations/glacier_cells.csv`; the Dec 2026 store has 158, see below) | nearest HRDPS cell, uncorrected, at HRDPS DEM elevation | 775 |

Season 2025-09-01T00 → 2026-05-31T18 UTC; profiles and timeseries every 6 h (1092 steps). Simulations start with no snow and no soil at 2025-09-01T06 (`SIM_START`; slot 0 stays empty, because precipitation accumulation needs forcing before the first step).
Physics: the 2025-26 ops `master.ini` (copied verbatim to `snowpack/master_ops2526.ini`); only output keys are overridden in `snowpack/run_snowpack.sh`.

## Run order (Fir login node, from this folder)

```bash
bash setup/setup_python.sh        # clone/update nwp_archives, check the archive2smet venv
bash setup/install_snowpack.sh    # MeteoIO + SNOWPACK zarr branch -> ~/software/snowpack-zarr
./submit.sh smet-test             # 3 days -> ~/scratch/xsnow_sample_2526/test/smet ; check smet_qc.csv
./submit.sh smet                  # full-season SMET for both sets (one pass over the GRIB files)
./submit.sh sno                   # initial .sno files (altitudes from smet points.csv)
./submit.sh snowpack-test         # 2 sites to Oct 15 into a separate test store
./submit.sh snowpack-sites
./submit.sh snowpack-glacier
./submit.sh status
# xsnow stores and public samples (samples/README.md)
bash setup/setup_xsnow.sh         # once: separate xsnow venv ~/python/xsnow
./submit.sh xsnow-convert SET     # raw -> fixed view -> runs/SET/ca2526_SET_xsnow.zarr (SI), checked
./submit.sh sample NAME           # canada_gridded | canada_sites -> $WORK/samples/NAME.nc
# then Globus $WORK/samples to the laptop and run samples/publish.sh (-> AvaCollabra Drive)
```

Issues found in the Zarr plugin and xsnow are listed in `../DEVELOPER_NOTES.md`.

To run one set on its own (e.g. glacier while a site is still pending), set `SETS` for the SMET and sno steps:

```bash
SETS=glacier ./submit.sh smet
SETS=glacier ./submit.sh sno
./submit.sh snowpack-glacier-test   # 2 cells to Oct 15, own store
./submit.sh snowpack-glacier
```

All settings are in `config.sh`. Each `$WORK/runs/<set>/` holds the store, logs and provenance: `VERSIONS.txt`, ini files, the station csv, `points.csv`, `smet_qc.csv` and `station_index.txt`.

## Software

Fir modules: `StdEnv/2023 gcc cmake gdal` (≥ 3.7 with the Zarr driver, checked at install) and `python scipy-stack eccodes proj`. xarray, cfgrib and geopandas come from the Alliance wheelhouse via the existing `~/python/archive2smet` venv. Only MeteoIO and SNOWPACK are built from source.

## Forcing

- Cell: the HRDPS grid cell nearest the point, found the same way by `archive2smet` (forcing) and in the native `HRDPS_DEM.grib2` (model elevation).
- Sites: `dz = station elev − HRDPS cell elev`, no cap. TA uses the monthly ops lapse rates. RH is converted to dew point, lapsed with the monthly ops dew-point rates, and converted back, all in °C (the corrected formula, same as current production).
- Glacier: no correction; SMET/sno altitude = HRDPS DEM elevation. The ops cell elevation is kept in `glacier_cells.csv` (`ops_elev`) for reference only.
- Values are rounded as in ops `format_for_smet`, after the lapse correction.

## Units

ZarrIO writes SNOWPACK's storage units (cm, %, mm, kPa; see each array's `units` attribute). xsnow's `open_snowpack_zarr` / `convert_snowpack_zarr` return xsnow registry units and raise if a unit has no conversion, so conversion to SI happens on read. Keep the raw store as the archive; publish the converted native xsnow store (`./submit.sh xsnow-convert SET`). The raw store needs two fixes first (lost `_ARRAY_DIMENSIONS`, `MS_Rain`/`MS_Snow` as per-step sums); `samples/make_view.py` applies them to a linked view, never to the raw store.

`glacier_cells.csv` had 158 cells when the Dec 2026 glacier store was run. GLACIER_156–158 (around 50.8 N, 116.9 W, 30–40 km south-east of the grid, one per band) were removed afterwards: a re-run gives 155 cells, and the samples cut from the existing store exclude them.

To re-run a store, delete it first: the layout and time axis are fixed when the store is created.
