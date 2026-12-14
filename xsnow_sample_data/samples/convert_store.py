#!/usr/bin/env python3
"""
Convert a fixed SNOWPACK ZarrIO view (make_view.py) into a native xsnow store, then check it.

The native store has SI units, the xsnow layout (location, time, slope, realization, layer),
the layer axis cut to the deepest profile, and the empty slot 0 dropped. Every later step
(subsets, nivix, the internal tests) reads this store, not the raw archive.

Checks after the write (exit 1 if one fails):
  - locations: every station id of the csv, and no extra slope slots (ID1..ID4, which a
    cell without checkpoint shows as flat locations). Other extra ids (cells dropped from the
    csv after the run) are only listed: the samples keep only the csv's ids;
  - times: the expected count (ZARR_TOTAL_TIMES - 1);
  - core variables in xsnow units, and none all-NaN on a mid-winter day;
  - every other variable that is all-NaN on that day is listed (some are by design,
    e.g. measured HS/TSS, which these runs do not have).

    python convert_store.py VIEW.zarr DST.zarr --csv stations/glacier_cells.csv \\
        --times 1091 --workers 8
"""
import argparse
import logging
import os
import time
from pathlib import Path

import numpy as np
import pandas as pd

# The Alliance netCDF4 wheel is built with MPI and imports mpi4py, which starts MPI on import.
# In a Slurm job OpenMPI then aborts ("OMPI was not built with SLURM's PMI support"). We never
# use MPI, so keep it from starting. Must run before xsnow/netCDF4 are imported; module level,
# so spawned worker processes run it too. No mpi4py (laptop): nothing to do.
try:
    import mpi4py
    mpi4py.rc.initialize = False
    mpi4py.rc.finalize = False
except ImportError:
    pass

CORE = {  # variable: xsnow units
    "HS": "m", "density": "kg m-3", "grain_type": None, "grain_size": "m",
    "temperature": "degC", "height": "m", "shear_strength": "Pa",
}


def check(dst, ids, n_times, day):
    import xsnow
    ds = xsnow.read(str(dst), lazy=True)
    d = ds.data
    bad = []
    print(f"native store: {dict(d.sizes)}, {len(d.data_vars)} variables")
    names = [str(x) for x in d.location.values]
    extra, missing = sorted(set(names) - set(ids)), sorted(set(ids) - set(names))
    orphan = [n for n in extra if n[-1] in "1234" and n[:-1] in names]
    if orphan or missing:
        bad.append(f"locations: slope slots without checkpoint {orphan}, missing {missing}")
    dropped = [n for n in extra if n not in orphan]
    if dropped:
        print(f"in the store but not in the csv (left out of samples): {', '.join(dropped)}")
    if d.sizes["time"] != n_times:
        bad.append(f"times: {d.sizes['time']}, expected {n_times}")
    print(f"time {pd.Timestamp(d.time.values[0])} .. {pd.Timestamp(d.time.values[-1])}")

    snap = d.sel(time=np.datetime64(day)).load()
    empty = [v for v in snap.data_vars                     # float variables only; integer
             if snap[v].dtype.kind in "fc"                 # ones use -999 for missing
             and not np.isfinite(snap[v].values).any()]
    for v, units in CORE.items():
        if v not in d:
            bad.append(f"{v}: missing")
            continue
        if units and d[v].attrs.get("units") != units:
            bad.append(f"{v}: units {d[v].attrs.get('units')!r}, expected {units!r}")
        if v in empty:
            bad.append(f"{v}: all NaN on {day}")
    hs = snap["HS"].values
    print(f"HS on {day}: {np.isfinite(hs).sum()} finite, median {np.nanmedian(hs):.2f} m, "
          f"max {np.nanmax(hs):.2f} m")
    others = [v for v in empty if v not in CORE]
    if others:
        print(f"all NaN on {day} (check these are expected): {', '.join(others)}")
    return bad


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("view")
    p.add_argument("dst")
    p.add_argument("--csv", required=True, help="the run's station csv (station_id column)")
    p.add_argument("--times", type=int, required=True, help="expected time steps (ZARR_TOTAL_TIMES - 1)")
    # profile: one location's whole season per chunk. xsnow's block writer evaluates a block
    # in one piece unless the archive's time chunks (28) meet the store's time chunks; with
    # slot 0 dropped the archive edges fall on odd steps (27, 55, ...), so they never meet an
    # even chunk and every block is a whole season anyway. 'balanced' (20 locations) then
    # needed ~45 GB per worker and was OOM-killed (Dec 11). One location per block: ~2 GB.
    p.add_argument("--chunks", default="profile",
                   help="xsnow chunk preset (default profile; see the comment above)")
    p.add_argument("--workers", type=int, default=1)
    p.add_argument("--block-locations", type=int, default=1,
                   help="locations per worker block; memory grows with it (~2 GB each)")
    p.add_argument("--check-day", default="2026-02-01T00:00", help="day for the NaN check")
    p.add_argument("--check-only", action="store_true", help="only check an existing DST")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    import xsnow
    # xsnow gives each worker os.cpu_count() // workers dask threads. On a Fir compute node
    # os.cpu_count() is the whole node, not the job's cores, so 8 workers ran ~24 threads each
    # and the job was OOM-killed at 64 GB (Dec 11). Count only the cores this job may use.
    if hasattr(os, "sched_getaffinity"):
        n_cpus = len(os.sched_getaffinity(0))
        os.cpu_count = lambda: n_cpus
        print(f"cores for this job: {n_cpus}, {a.workers} worker(s), "
              f"{max(1, n_cpus // a.workers)} dask thread(s) each")
    dst = Path(a.dst)
    ids = pd.read_csv(a.csv)["station_id"].astype(str).tolist()
    if not a.check_only:
        if dst.exists():
            raise SystemExit(f"{dst} exists; remove it to convert again, or use --check-only")
        t0 = time.time()
        xsnow.convert_snowpack_zarr(a.view, dst, chunks=a.chunks, workers=a.workers,
                                    block_locations=a.block_locations, slope_layout="auto")
        print(f"converted in {(time.time() - t0) / 60:.1f} min -> {dst}")

    bad = check(dst, ids, a.times, a.check_day)
    for b in bad:
        print(f"CHECK FAILED: {b}")
    if bad:
        raise SystemExit(1)
    print("all checks passed")


if __name__ == "__main__":
    main()
