# Developer notes: issues found (Canadian 2025-26 sample data, Dec 2026)

Setup: SNOWPACK `feature/zarr-plugin` (20261210.aba5b317), GDAL 3.9.1 on Fir (Alliance Canada); xsnow `dev` 568530b. Stores: 9 sites and 158 grid cells, 5 slopes each, 1092 six-hourly times, run as up to 32 processes writing one shared archive.

## SNOWPACK Zarr plugin

- **Short last chunk.** If a dimension is not a whole number of chunks, the plugin writes a short last chunk, and GDAL rejects it on rewrite: `Decompressed tile …/time/45 has not expected size after filters` (1092 times, default `ZARR_CHUNK_TIMES` = 24). Workaround: chunk sizes that divide the totals.
- **Re-writing a chunk in the same process fails.** GDAL can't re-load a chunk it wrote earlier in the same process (`…/deposition_date/0.24.0 has not expected size after filters`, ~70k failed writes). The tiles on disk are fine. It happens:
  - on a mid-season flush (`ZARR_FLUSH_MB` default 256);
  - every step once a profile has more layers than `ZARR_CHUNK_LAYERS`.

  Workaround: layer axis unchunked and `ZARR_FLUSH_MB` = 4096.
- **Shared archive: race on the `time` coordinate.** Every process rewrites `time` at the end of its run. With many processes finishing at once, some fail with `Could not read tile …/time/0 correctly`. The failure comes before the checkpoint write, so those locations have no checkpoint (slope angle and azimuth, lat/lon, altitude).
- **Shared archive: race on `.zattrs`.** Every process rewrites each array's attributes when it reopens the array. `wind_trans24/.zattrs` lost `_ARRAY_DIMENSIONS`, and xarray then refuses the whole store.
- **`_WRITE_INCOMPLETE` is not reliable in shared mode.** A later writer clears the flag set by a failed one.
- **`PROF_FORMAT = ZARR PRO` is refused.** Getting `.pro` files as well needs a second run.
- **Groups not written:** OUT_STAB, HEAT, SW, LW, T.
- **Precipitation units.** With `PRECIP_RATES = FALSE`, `MS_Rain` and `MS_Snow` are written as sums per output step (kg m-2). Their metadata should say so, or the plugin should write rates.

## xsnow (dev 568530b)

- **`xsnow.read` fails on `MS_Rain`/`MS_Snow` written as per-step sums** (kg m-2). The registry expects kg m-2 s-1. Per-output-step sums need handling.
- **`to_netcdf` fails on dict attributes.** It passes `xsnow:last_operation` (a dict) through, and xarray raises `TypeError`. Workaround: JSON-encode non-NetCDF attributes (but not `mapping`, which xsnow already handles).
- **`convert_snowpack_zarr` runs out of memory when time chunks don't align.** `_write_validated` computes a whole block in one piece unless the source and destination time chunk edges match. Dropping empty slot 0 shifts the edges (27, 55, …), so each block becomes a whole season (OOM). Workaround: `chunks="profile"`, `block_locations=1`.
- **Worker count uses `os.cpu_count()`.** Under Slurm that is the whole node, not the job's allocation. Should use `os.sched_getaffinity(0)` or `SLURM_CPUS_PER_TASK`.
- **Locations without a checkpoint.** Their 4 slope slots are read as separate flat locations (166 instead of 158). Slope selection then fails with "Cannot establish physical slope identity". Better: a clear error or warning that names the locations.
- **Unexplained all-NaN export.** A lazy subset export from a raw store (laptop, synchronous dask) wrote a NetCDF of NaN only; cause not found. The same selection from the converted store was fine.
- **Packaging.** xsnow is not on PyPI. nivix 0.9.0 needs `dev`: it imports `ZarrPreviousStateExpired`, which is not in v1.1.0 or `main`.

## Environment (Alliance clusters, FYI)

- The Alliance `netCDF4` wheel imports `mpi4py`, which starts MPI on import. Inside a Slurm job, OpenMPI then aborts with "OMPI was not built with SLURM's PMI support". Workaround: `mpi4py.rc.initialize = False`, or set `MPI4PY_RC_INITIALIZE=0` before importing xsnow or netCDF4.
