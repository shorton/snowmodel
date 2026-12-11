#!/usr/bin/env python3
"""
Season SMET files for the xsnow sample-data runs.

HRDPS daily GRIB (nwp_archives on Fir) -> hourly SMET per point.

- Grid cell: the HRDPS cell nearest each point (archive2smet.extract_grib_file), identical to
  archive2smet / the 2025 Jacopo-Martin SMETs. The model elevation of that same cell is read from
  the native HRDPS DEM (archive2smet.extract_station_elevations, same nearest-cell lookup).
- Two elevation modes, chosen per station set by whether its csv has an `elev` column:
    * elev given (sites):  TA and RH are lapse-corrected from the HRDPS cell elevation to `elev`,
                           dz = elev - DEM elevation, no cap. SMET altitude = elev.
    * no elev (glacier):   no correction; the smooth NWP field as is. SMET altitude = DEM elevation.
- Lapse rates: opera monthly TA and dew-point rates (grib2smet apply_lapse_rate), with the
  dew point -> RH back-conversion done consistently in degC (the corrected production formula).
- Rounding as opera format_for_smet, applied AFTER the lapse correction.

Writes per set: <ID>.smet, points.csv (coordinates + altitude used, read by make_sno.py) and
smet_qc.csv (gaps and season statistics).

    python make_smet.py --set sites --csv stations/sites.csv --out $SMET_DIR/sites ...
Several --set/--csv/--out triples may be given; all points share one pass over the GRIB files.
"""
import argparse
import os
import sys
from datetime import datetime
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

MISSING = -999
FIELDS = ["DW", "ILWR", "ISWR", "PSUM", "RH", "TA", "VW"]

# opera grib2smet LAPSE_RATES (per m), index = month-1
TA_LAPSE = np.array([4.4, 5.9, 7.1, 7.8, 8.1, 8.2, 8.1, 8.1, 7.7, 6.8, 5.5, 4.7]) / 1000
TD_LAPSE = np.array([0.41, 0.42, 0.40, 0.39, 0.38, 0.36, 0.33, 0.33, 0.36, 0.37, 0.40, 0.40]) / 1000


def log(msg, level="INFO"):
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} | {level} | {msg}", flush=True,
          file=sys.stderr if level == "ERROR" else sys.stdout)


def apply_lapse(ta, rh, month, dz):
    """Lapse TA [degC] and RH [%] by dz [m] (target - model elevation), month 1-12 per value.

    TA:  TA - dz * TA_rate.
    RH:  RH -> dew point (Magnus, degC; water constants above 0 degC, ice below),
         Td - dz * c/b * Td_rate, then RH = e_s(Td') / e_s(TA'), same Magnus form in degC.
    dz = 0 returns the inputs unchanged.
    """
    tl = TA_LAPSE[month - 1]
    rl = TD_LAPSE[month - 1]
    ta_c = ta - dz * tl
    warm = ta > 0
    a = np.where(warm, 611.21, 611.15)
    b = np.where(warm, 17.502, 22.452)
    c = np.where(warm, 240.97, 272.55)
    with np.errstate(divide="ignore", invalid="ignore"):
        e = rh / 100 * a * np.exp(b * ta / (c + ta))
        td = c * np.log(e / a) / (b - np.log(e / a))
        td_c = td - dz * c / b * rl
        rh_c = np.clip(np.exp(b * td_c / (c + td_c)) / np.exp(b * ta_c / (c + ta_c)), 0, 1) * 100
    return ta_c, rh_c


def format_ops(df):
    """opera format_for_smet(): DW/ILWR/ISWR/RH to integer (truncate), TA/VW 1 dp, PSUM 2 dp."""
    out = df.copy()
    for col in ["DW", "ILWR", "ISWR", "RH"]:
        out[col] = np.trunc(out[col])
    out["TA"] = out["TA"].round(1)
    out["VW"] = out["VW"].round(1)
    out["PSUM"] = out["PSUM"].round(2)
    return out


def fmt(v, col):
    if pd.isna(v):
        return str(MISSING)
    if col in ("DW", "ILWR", "ISWR", "RH"):
        return str(int(v))
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def write_smet(path, sid, lat, lon, alt, df):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        f.write("SMET 1.1 ASCII\n[HEADER]\n")
        f.write(f"station_id       = {sid}\n")
        f.write(f"station_name     = {sid}\n")
        f.write(f"latitude         = {lat}\n")
        f.write(f"longitude        = {lon}\n")
        f.write(f"altitude         = {round(alt)}\n")
        f.write(f"nodata           = {MISSING}\n")
        f.write("tz               = 0\n")
        f.write(f"fields           = timestamp {' '.join(FIELDS)}\n[DATA]\n")
        for row in df.itertuples(index=False):
            vals = [row.timestamp.strftime("%Y-%m-%dT%H:%M:%S")] + [fmt(getattr(row, c), c) for c in FIELDS]
            f.write(" ".join(vals) + "\n")


def _a2s(nwp_repo):
    """Import archive2smet from the nwp_archives clone (cached after the first call)."""
    path = str(Path(nwp_repo) / "archive2smet")
    if path not in sys.path:
        sys.path.insert(0, path)
    import archive2smet
    return archive2smet


def _extract(args):
    grib_file, stations, nwp_repo = args
    try:
        return _a2s(nwp_repo).extract_grib_file(grib_file, stations)
    except Exception as e:  # keep going; gaps are reported in smet_qc.csv
        log(f"{Path(grib_file).name}: {e}", "ERROR")
        return None


def load_points(sets, csvs):
    frames = []
    for name, csv in zip(sets, csvs):
        d = pd.read_csv(csv)
        lapse = "elev" in d.columns
        need = ["station_id", "lat", "lon"] + (["elev"] if lapse else [])
        bad = d[d[need].isna().any(axis=1)]
        if len(bad):
            raise SystemExit(f"{csv}: missing {need} for {bad['station_id'].tolist()} - fill these in first")
        d["set"] = name
        d["lapse"] = lapse
        if not lapse:
            d["elev"] = np.nan
        frames.append(d[["set", "station_id", "lat", "lon", "elev", "lapse"]])
    pts = pd.concat(frames, ignore_index=True)
    dup = pts.loc[pts["station_id"].duplicated(), "station_id"].tolist()
    if dup:
        raise SystemExit(f"duplicate station_id: {dup}")
    return pts


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--set", action="append", required=True, help="station-set name (repeatable)")
    p.add_argument("--csv", action="append", required=True, help="station csv, one per --set")
    p.add_argument("--out", action="append", required=True, help="output dir, one per --set")
    p.add_argument("--start", required=True, help="first hour, e.g. 2025-09-01T00:00:00")
    p.add_argument("--end", required=True, help="last hour (inclusive), e.g. 2026-05-31T23:00:00")
    p.add_argument("--grib-dir", required=True)
    p.add_argument("--dem", required=True)
    p.add_argument("--nwp-repo", required=True, help="nwp_archives clone (for archive2smet.py)")
    p.add_argument("--procs", type=int, default=int(os.environ.get("SLURM_CPUS_PER_TASK", 4)))
    p.add_argument("--max-days", type=int, default=0, help="test: only the first N days")
    a = p.parse_args()
    if not (len(a.set) == len(a.csv) == len(a.out)):
        p.error("--set, --csv and --out must be given the same number of times")

    a2s = _a2s(a.nwp_repo)
    import geopandas as gpd

    # ---- points, model elevation, dz ----
    pts = load_points(a.set, a.csv)
    stations = gpd.GeoDataFrame(pts[["station_id"]].copy(),
                                geometry=gpd.points_from_xy(pts.lon, pts.lat), crs="EPSG:4326")
    pts["hrdps_elev"] = pts["station_id"].map(a2s.extract_station_elevations(Path(a.dem), stations))
    pts["altitude"] = np.where(pts["lapse"], pts["elev"], pts["hrdps_elev"])
    pts["dz"] = np.where(pts["lapse"], pts["elev"] - pts["hrdps_elev"], 0.0)
    for r in pts.itertuples():
        log(f"{r.set:8s} {r.station_id:20s} HRDPS {r.hrdps_elev:6.0f} m  altitude {r.altitude:6.0f} m  dz {r.dz:+6.0f} m")

    # ---- GRIB days ----
    t0, t1 = pd.Timestamp(a.start), pd.Timestamp(a.end)
    days = pd.date_range(t0.normalize(), t1.normalize(), freq="D")
    if a.max_days:
        days = days[: a.max_days]
        t1 = min(t1, days[-1] + pd.Timedelta(hours=23))
    files = []
    for d in days:
        f = Path(a.grib_dir) / f"HRDPS_{d:%Y%m%d}.grib2"
        (files.append(f) if f.exists() else log(f"missing {f.name}", "WARNING"))
    if not files:
        raise SystemExit(f"no GRIB files in {a.grib_dir}")
    log(f"{len(files)}/{len(days)} days of GRIB, {len(pts)} points, {a.procs} procs")

    results = []
    with Pool(a.procs) as pool:
        for i, r in enumerate(pool.imap_unordered(_extract, [(f, stations, a.nwp_repo) for f in files]), 1):
            if r is not None:
                results.append(r)
            if i % 10 == 0 or i == len(files):
                log(f"extracted {i}/{len(files)}")
    if not results:
        raise SystemExit("no GRIB file could be extracted - see the errors above")
    log(f"{len(results)}/{len(files)} GRIB files extracted")
    data = pd.concat(results, ignore_index=True)
    ts = pd.to_datetime(data["timestamp"])
    data["timestamp"] = ts.dt.tz_convert(None) if ts.dt.tz is not None else ts
    data = data.sort_values("timestamp").drop_duplicates(["ID", "timestamp"])

    # ---- per point: complete hourly series -> lapse -> round -> write ----
    hours = pd.date_range(t0, t1, freq="h")
    qc = []
    for r in pts.itertuples():
        s = data[data["ID"] == r.station_id]
        df = pd.DataFrame({"timestamp": hours}).merge(s, on="timestamp", how="left")
        df = df.reindex(columns=["timestamp"] + FIELDS)
        raw_rh = df["RH"].mean()
        if r.lapse:
            month = df["timestamp"].dt.month.to_numpy()
            df["TA"], df["RH"] = apply_lapse(df["TA"].to_numpy(float), df["RH"].to_numpy(float), month, r.dz)
        df = format_ops(df)
        out = Path(a.out[a.set.index(r.set)])
        write_smet(out / f"{r.station_id}.smet", r.station_id, r.lat, r.lon, r.altitude, df)
        qc.append(dict(set=r.set, station_id=r.station_id, lat=r.lat, lon=r.lon,
                       hrdps_elev=round(r.hrdps_elev), altitude=round(r.altitude), dz=round(r.dz),
                       hours=len(df), missing_TA=int(df["TA"].isna().sum()),
                       missing_RH=int(df["RH"].isna().sum()), missing_PSUM=int(df["PSUM"].isna().sum()),
                       mean_TA=round(df["TA"].mean(), 2), mean_RH=round(df["RH"].mean(), 1),
                       mean_RH_hrdps=round(raw_rh, 1), total_PSUM=round(df["PSUM"].sum(), 1),
                       mean_VW=round(df["VW"].mean(), 2)))
    q = pd.DataFrame(qc)
    for name, out in zip(a.set, a.out):
        qs = q[q["set"] == name]
        qs.to_csv(Path(out) / "smet_qc.csv", index=False)
        qs[["station_id", "lat", "lon", "altitude"]].to_csv(Path(out) / "points.csv", index=False)
        log(f"{name}: wrote {len(qs)} SMET files, points.csv, smet_qc.csv to {out}")


if __name__ == "__main__":
    main()
