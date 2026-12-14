#!/usr/bin/env python3
"""
Rank the days of a native store by how much the snowpack varies across its locations and slopes.

For each day at the given UTC hour, over every location x slope profile with snow:
  - hn24: spread of HN24 (24 h new snow), P90 - P10;
  - sk38: spread of the weakest layer's Sk38 (minimum over the profile), P90 - P10.
Each spread is divided by its season maximum, and the score is their mean. Sk38 is clipped by
SNOWPACK to 0.05..6, and in storm periods nearly every profile has a buried layer at 0.05, so
its spread is small then and HN24 drives the score; both columns are printed. Days on which fewer
than --min-snow of the profiles have snow (HS >= 0.1 m) are skipped (early and late season).
Prints the top days and, last, "best day: YYYY-MM-DD" (make_sample.sh reads that line).

    python rank_days.py STORE.zarr --csv stations/glacier_cells.csv
"""
import argparse
import warnings

import numpy as np
import pandas as pd

try:  # see convert_store.py: keep the Alliance netCDF4/mpi4py from starting MPI
    import mpi4py
    mpi4py.rc.initialize = False
    mpi4py.rc.finalize = False
except ImportError:
    pass


def spread(x):
    """P90 - P10 over (location, slope) for each time; x is (location, time, slope)."""
    x = np.moveaxis(x, 1, 0).reshape(x.shape[1], -1)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return np.nanpercentile(x, 90, axis=1) - np.nanpercentile(x, 10, axis=1)


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("store")
    p.add_argument("--csv", help="keep only these station ids (station_id column)")
    p.add_argument("--hour", type=int, default=0, help="UTC hour of the day (default 0)")
    p.add_argument("--min-snow", type=float, default=0.9,
                   help="minimum fraction of profiles with HS >= 0.1 m (default 0.9)")
    p.add_argument("--top", type=int, default=10)
    a = p.parse_args()

    import xsnow
    d = xsnow.read(a.store, lazy=True).data.isel(realization=0)
    if a.csv:
        ids = set(pd.read_csv(a.csv)["station_id"].astype(str))
        d = d.sel(location=[n for n in map(str, d.location.values) if n in ids])
    times = pd.DatetimeIndex(d.time.values)
    d = d.sel(time=times[times.hour == a.hour])
    dims = ("location", "time", "slope")

    hs = d.HS.transpose(*dims).values
    hn = d.HN24.transpose(*dims).values
    sk = d.sk38.min("layer").transpose(*dims).values   # weakest layer per profile
    snow = hs >= 0.1
    hn, sk = np.where(snow, hn, np.nan), np.where(snow, sk, np.nan)

    t = pd.DataFrame({"day": pd.DatetimeIndex(d.time.values).date,
                      "snow": snow.mean(axis=(0, 2)),
                      "hn24": spread(hn), "sk38": spread(sk)})
    t = t[t.snow >= a.min_snow].copy()
    if t.empty:
        raise SystemExit(f"no day with snow on {a.min_snow:.0%} of the profiles")
    norm = lambda s: s / s.max() if s.max() > 0 else s * 0
    t["score"] = (norm(t.hn24) + norm(t.sk38)) / 2
    t = t.sort_values("score", ascending=False)
    print(f"{len(d.location)} locations x {len(d.slope)} slopes, {len(t)} days with snow on "
          f">= {a.min_snow:.0%} of the profiles; spreads are P90 - P10 (HN24 in m)")
    print(t.head(a.top).to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    print(f"best day: {t.day.iloc[0]}")


if __name__ == "__main__":
    main()
