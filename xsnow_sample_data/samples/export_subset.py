#!/usr/bin/env python3
"""
Cut a sample subset from an xsnow-readable store and save it as xsnow NetCDF (and Zarr).

Selects the days [start, end] (default: the whole store) at the given UTC hours (default:
00 UTC once a day; `all` keeps every time step), every location and slope unless
--locations / --inclination narrow it, keeps only the station ids of --csv, trims the
layer axis to the deepest profile in the subset, and writes <out-dir>/<name>.nc (with
--formats nc,zarr also <name>.zarr). Selection and source are recorded in the global
attributes; user, host and Fir paths are left out, since the files are shared publicly.

The source is normally the native store from convert_store.py (SI units already). A raw
SNOWPACK store also works if xsnow can read it (fix_store.py on a laptop copy).

Safety: before anything is written, the subset is checked for all-NaN core variables (an
earlier lazy export on the laptop wrote a file of NaN only); after the write, both files are
read back and compared with the subset on HS and density.

    python export_subset.py STORE.zarr --start 2026-01-13 --end 2026-01-13 \\
        --csv stations/glacier_cells.csv --name canada_gridded --out-dir samples
    python export_subset.py STORE.zarr --hours all --inclination 0 --name canada_sites
"""
import argparse
import json
import re
import shutil
import time
import warnings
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

CORE = ("HS", "density", "temperature", "grain_size", "height")
# global attributes with user, host or Fir paths: fine in the internal stores, not in public files
PRIVATE = ("created_by", "xsnow_sample_view_of")


def public_attrs(attrs):
    """Drop PRIVATE attributes and the 'by user@host' part of SNOWPACK's history line."""
    for k in PRIVATE:
        attrs.pop(k, None)
    if isinstance(attrs.get("history"), str):
        attrs["history"] = re.sub(r",? by \S+@\S+,", ",", attrs["history"])


def fingerprint(d):
    """Finite count and sum of the variables used to compare the written files."""
    out = {}
    for v in ("HS", "density"):
        if v in d:
            x = np.asarray(d[v].values, dtype=float)
            out[v] = (int(np.isfinite(x).sum()), float(np.nansum(x)))
    return out


def netcdf_safe(xsnow, sub):
    """Copy of the subset whose attributes NetCDF can hold: dict (and other non-NetCDF) values
    as JSON text. The native store carries e.g. 'xsnow:last_operation' as a dict, which
    xsnow.to_netcdf passes through and xarray refuses (Dec 11; xsnow ticket). Data is shared,
    attributes are copied, so the .zarr output keeps the originals."""
    out = sub.data.copy(deep=False)

    def ok(v):
        if isinstance(v, (str, bytes, np.ndarray, np.number)) or (
                isinstance(v, (int, float)) and not isinstance(v, bool)):
            return True
        return isinstance(v, (list, tuple)) and all(
            isinstance(x, (str, int, float, np.number)) and not isinstance(x, bool) for x in v)

    changed = set()
    for attrs in [out.attrs, *(var.attrs for var in out.variables.values())]:
        for k, v in list(attrs.items()):
            if k == "mapping":     # xsnow.to_netcdf stores it as mapping_json and restores it
                continue
            if not ok(v):
                attrs[k] = json.dumps(v, default=str)
                changed.add(k)
    if changed:
        print(f"NetCDF: attributes stored as JSON text: {', '.join(sorted(changed))}")
    return xsnow.xsnowDataset(out)


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("store")
    p.add_argument("--start", default=None, help="first day, YYYY-MM-DD (UTC; default: store start)")
    p.add_argument("--end", default=None, help="last day, YYYY-MM-DD (UTC), inclusive (default: store end)")
    p.add_argument("--hours", default="0",
                   help="UTC hours per day, comma-separated, or 'all' for every time step (default 0)")
    p.add_argument("--inclination", type=float, default=None,
                   help="keep only slopes of this inclination, e.g. 0 for flat (default: all slopes)")
    p.add_argument("--locations", default=None, help="comma-separated location names (default: all)")
    p.add_argument("--csv", default=None,
                   help="keep only the station ids of this csv (station_id column); drops cells "
                        "removed from the station list after the run, and in a raw store the "
                        "extra slope slots (ID1..ID4) of a cell without checkpoint")
    p.add_argument("--note", default=None, help="why this selection; stored as an attribute")
    p.add_argument("--name", required=True, help="output name, without extension")
    p.add_argument("--out-dir", default=".")
    p.add_argument("--formats", default="nc",
                   help="nc (default; what gets shared), zarr, or nc,zarr")
    p.add_argument("--complevel", type=int, default=4, help="NetCDF zlib level")
    p.add_argument("--lazy", action="store_true",
                   help="stream instead of loading the subset (small-memory laptop; slower)")
    p.add_argument("--overwrite", action="store_true", help="replace existing outputs")
    a = p.parse_args()

    warnings.filterwarnings("ignore")
    import dask
    import xsnow

    if a.lazy:
        # one chunk at a time: parallel reads of the raw store used up a 7 GB WSL
        dask.config.set(scheduler="synchronous")

    out_dir = Path(a.out_dir).expanduser()
    formats = a.formats.split(",")
    outs = {f: out_dir / f"{a.name}.{f}" for f in formats}
    for f, o in outs.items():
        if o.exists() and not a.overwrite:
            raise SystemExit(f"{o} exists (use --overwrite)")

    t0 = time.time()
    ds = xsnow.read(a.store, lazy=True)
    have = pd.DatetimeIndex(ds.data.time.values)
    start = pd.Timestamp(a.start) if a.start else have[0].normalize()
    end = pd.Timestamp(a.end) if a.end else have[-1].normalize()
    if a.hours == "all":
        hours = "all"
        times = have[(have >= start) & (have < end + pd.Timedelta(days=1))]
        if not len(times):
            raise SystemExit(f"no time steps in {start.date()}..{end.date()}")
    else:
        hours = [int(h) for h in a.hours.split(",")]
        days = pd.date_range(start, end, freq="D")
        times = pd.DatetimeIndex([d + pd.Timedelta(hours=h) for d in days for h in hours])
        missing = times.difference(have)
        if len(missing):
            raise SystemExit(f"not in the store: {[str(t) for t in missing]}")
    sub = ds.sel(time=times.values)
    if a.inclination is not None:
        sub = sub.sel(slope={"inclination": a.inclination})
    if a.locations:
        sub = sub.sel(location=a.locations.split(","))
    dropped = []
    if a.csv:
        ids = set(pd.read_csv(a.csv)["station_id"].astype(str))
        names = [str(x) for x in sub.data.location.values]
        dropped = [n for n in names if n not in ids]
        sub = sub.sel(location=[n for n in names if n in ids])

    # trim the layer axis to what the subset uses
    n_layers = 0
    if "layer" in sub.data.dims:
        probe = "density" if "density" in sub.data else next(
            v for v in sub.data.data_vars if "layer" in sub.data[v].dims)
        other = [dim for dim in sub.data[probe].dims if dim != "layer"]
        used = sub.data[probe].notnull().any(other).values
        n_layers = int(np.nonzero(used)[0].max()) + 1 if used.any() else 1
        sub = sub.isel(layer=slice(0, n_layers))

    d = sub.data
    if not a.lazy:
        d.load()   # canada_gridded ~0.7 GB, canada_sites (season, flat) a few GB: fine on a Fir node
    print(f"subset {dict(d.sizes)}, {len(d.data_vars)} variables, {d.nbytes / 1e6:.0f} MB in memory, "
          f"{time.time() - t0:.0f} s")
    if dropped:
        print(f"not in {Path(a.csv).name}, dropped: {', '.join(dropped)}")

    # refuse to write an empty subset
    empty = [v for v in CORE if v in d and not np.isfinite(np.asarray(d[v].values, float)).any()]
    if empty:
        raise SystemExit(f"all NaN in the subset, nothing written: {empty}")
    ref = fingerprint(d)
    print(f"check values: {json.dumps(ref)}")

    public_attrs(d.attrs)
    d.attrs.update({
        "xsnow_sample_name": a.name,
        "xsnow_sample_source": str(Path(a.store).name),
        "xsnow_sample_selection": f"days {start.date()}..{end.date()}, UTC hours {hours}, "
                                  f"{len(times)} time steps, "
                                  f"slopes {'all' if a.inclination is None else f'inclination {a.inclination:g}'}, "
                                  f"locations {a.locations or 'all'}"
                                  f"{f' in {Path(a.csv).name}' if a.csv else ''} "
                                  f"({d.sizes['location']}), "
                                  f"layers trimmed to {n_layers}",
        "xsnow_sample_snowpack_version": d.attrs.get("snowpack_version", ""),
    })
    if a.note:
        d.attrs["xsnow_sample_note"] = a.note

    out_dir.mkdir(parents=True, exist_ok=True)
    for f, o in outs.items():
        t1 = time.time()
        if o.exists():
            shutil.rmtree(o) if o.is_dir() else o.unlink()
        if f == "nc":
            xsnow.to_netcdf(netcdf_safe(xsnow, sub), o, complevel=a.complevel)
        elif f == "zarr":
            xsnow.to_zarr(sub, o, mode="w-", atomic=True)
        else:
            raise SystemExit(f"unknown format {f}")
        back = xsnow.read(str(o), lazy=True).data
        got = fingerprint(back)
        size = (sum(x.stat().st_size for x in o.rglob("*") if x.is_file()) if o.is_dir()
                else o.stat().st_size)
        same = all(got.get(k, (None,))[0] == v[0] and np.isclose(got[k][1], v[1], rtol=1e-5)
                   for k, v in ref.items())
        print(f"wrote {o}: {size / 1e6:.1f} MB, {time.time() - t1:.0f} s, read back "
              f"{'matches' if same else 'DIFFERS: ' + json.dumps(got)}")
        if not same:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
