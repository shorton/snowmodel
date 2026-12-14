#!/usr/bin/env python3
"""
Rank the days of a native store by how much new snow varies across its locations and slopes.

For each day at the given UTC hour: the spread (P90 - P10) of HN24 (24 h new snow) over every
location x slope profile. Only mid-winter days count: in --months (default Dec-Mar, so no early-season thin
snow and no spring melt) and with HS >= --min-hs on at least --min-snow of the profiles. Prints the top days and, last, "best day: YYYY-MM-DD"
(make_sample.sh reads that line).

Sk38 was tried as a second term and dropped (Dec 14): SNOWPACK clips it to 0.05..6, and from
December on nearly every profile has a buried layer at 0.05, so its spread is 0; in thin early
snow it swings between 0.05 and 6 and picked a late-October day.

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


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("store")
    p.add_argument("--csv", help="keep only these station ids (station_id column)")
    p.add_argument("--hour", type=int, default=0, help="UTC hour of the day (default 0)")
    p.add_argument("--months", default="12,1,2,3",
                   help="calendar months to rank, comma-separated (default 12,1,2,3: Dec-Mar)")
    p.add_argument("--min-hs", type=float, default=0.5, help="snow depth that counts (m, default 0.5)")
    p.add_argument("--min-snow", type=float, default=0.9,
                   help="minimum fraction of profiles with HS >= --min-hs (default 0.9)")
    p.add_argument("--top", type=int, default=10)
    a = p.parse_args()

    import xsnow
    d = xsnow.read(a.store, lazy=True).data.isel(realization=0)
    if a.csv:
        ids = set(pd.read_csv(a.csv)["station_id"].astype(str))
        d = d.sel(location=[n for n in map(str, d.location.values) if n in ids])
    times = pd.DatetimeIndex(d.time.values)
    months = [int(m) for m in a.months.split(",")]
    d = d.sel(time=times[(times.hour == a.hour) & times.month.isin(months)])
    if not d.sizes["time"]:
        raise SystemExit(f"no {a.hour:02d} UTC time steps in months {a.months}")
    dims = ("time", "location", "slope")
    hs = d.HS.transpose(*dims).values
    hn = d.HN24.transpose(*dims).values
    n_t = hs.shape[0]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        hn = hn.reshape(n_t, -1)
        t = pd.DataFrame({
            "day": pd.DatetimeIndex(d.time.values).date,
            "snow": (hs >= a.min_hs).reshape(n_t, -1).mean(axis=1),
            "hn24_p10": np.nanpercentile(hn, 10, axis=1),
            "hn24_p90": np.nanpercentile(hn, 90, axis=1)})
    t["spread"] = t.hn24_p90 - t.hn24_p10
    t = t[t.snow >= a.min_snow].sort_values("spread", ascending=False)
    if t.empty:
        raise SystemExit(f"no day with HS >= {a.min_hs} m on {a.min_snow:.0%} of the profiles")
    print(f"{d.sizes['location']} locations x {d.sizes['slope']} slopes, {len(t)} days in "
          f"months {a.months} with HS >= {a.min_hs} m on >= {a.min_snow:.0%} of the profiles; "
          f"HN24 in m")
    print(t.head(a.top).to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    print(f"best day: {t.day.iloc[0]}")


if __name__ == "__main__":
    main()
