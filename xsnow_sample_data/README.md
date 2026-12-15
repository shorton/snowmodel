# Canadian xsnow sample data, winter 2025-26 (Fir)

HRDPS → SMET → SNOWPACK (`feature/zarr-plugin`) → two Zarr stores:

| Store | Points | Forcing | Slots (×5: flat + 38° N/E/S/W) |
|---|---|---|---|
| `ca2526_sites.zarr` | 9 stations (`stations/sites.csv`) | nearest HRDPS cell, TA/RH lapse-corrected to station elevation | 45 |
| `ca2526_glacier.zarr` | every HRDPS cell of the GLACIER subregion within 5 km of Hwy 1, Rogers Pass (`stations/glacier_cells.csv`, 66 cells, 1255–2337 m) | the cell itself, uncorrected, at HRDPS DEM elevation | 330 |

Season 2025-09-01T00 → 2026-05-31T18 UTC; profiles and timeseries every 6 h (1092 steps). Simulations start with no snow and no soil at 2025-09-01T06 (`SIM_START`; slot 0 stays empty, because precipitation accumulation needs forcing before the first step).
Physics: the 2025-26 ops `master.ini` (copied verbatim to `snowpack/master_ops2526.ini`); only output keys are overridden in `snowpack/run_snowpack.sh`.

## Run order (Fir login node, from this folder)

```bash
bash setup/setup_python.sh        # clone/update nwp_archives, check the archive2smet venv
bash setup/install_snowpack.sh    # MeteoIO + SNOWPACK zarr branch -> ~/software/snowpack-zarr
./submit.sh cells                 # stations/glacier_cells.csv from the HRDPS DEM grid (seconds)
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

Issues found in the Zarr plugin and xsnow are listed in `DEVELOPER_NOTES.md`.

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
- Glacier: no correction; SMET/sno altitude = HRDPS DEM elevation.
- Values are rounded as in ops `format_for_smet`, after the lapse correction.

## Units

ZarrIO writes SNOWPACK's storage units (cm, %, mm, kPa; see each array's `units` attribute). xsnow's `open_snowpack_zarr` / `convert_snowpack_zarr` return xsnow registry units and raise if a unit has no conversion, so conversion to SI happens on read. Keep the raw store as the archive; publish the converted native xsnow store (`./submit.sh xsnow-convert SET`). The raw store needs two fixes first (lost `_ARRAY_DIMENSIONS`, `MS_Rain`/`MS_Snow` as per-step sums); `samples/make_view.py` applies them to a linked view, never to the raw store.

## Glacier cells

`./submit.sh cells` runs `stations/make_glacier_cells.py`: every cell of the native HRDPS DEM grid whose centre lies inside the GLACIER subregion (`stations/glacier_sreg.geojson`, from the ops `subregions_ca.geojson`) and within 5 km of the Trans-Canada Highway (`stations/hwy1_glacier.geojson`, OpenStreetMap, ODbL). That gives a continuous 2.5 km grid along the Rogers Pass corridor, valleys included. Cells are named `ROGERS_001..` west to east along the road (the csv order is the store's slot order). Commit the generated csv.

Until Dec 2026 the set was the 158 ops grid cells of the GLACIER subregion. The ops grid leaves out valleys, so that set had gaps; it was replaced by the corridor.

To re-run a store, delete it first: the layout and time axis are fixed when the store is created.
