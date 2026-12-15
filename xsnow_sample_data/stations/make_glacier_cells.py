#!/usr/bin/env python3
"""
glacier_cells.csv: every HRDPS grid cell inside the GLACIER subregion and within --buffer-km
of the Trans-Canada Highway (Rogers Pass corridor, Glacier National Park, BC).

Inputs (all in stations/):
  glacier_sreg.geojson   GLACIER subregion boundary (Avalanche Canada ops subregions_ca.geojson)
  hwy1_glacier.geojson   Highway 1 through the park (OpenStreetMap, ODbL)
  --dem                  the native HRDPS DEM (Fir: $DEM_FILE); its grid gives the cell centres

A cell is kept when its centre lies inside the boundary and within --buffer-km of the road
(distances in UTM 11N). Rows are ordered along the highway, west (Revelstoke side) to east
(Golden side), and named ROGERS_001..; that order is the slot order of the Zarr store.
Columns: station_id, lat, lon (cell centre), hrdps_elev (DEM, m), road_km (distance from
the highway), chainage_km (position along it), sreg. No `elev` column, so make_smet.py runs
these cells uncorrected at the HRDPS DEM elevation.

    python stations/make_glacier_cells.py --dem $DEM_FILE --out stations/glacier_cells.csv
"""
import argparse
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
UTM = "EPSG:32611"


def _union(gs):
    """union of a GeoSeries (union_all in geopandas >= 1.0, unary_union before)."""
    return gs.union_all() if hasattr(gs, "union_all") else gs.unary_union


def read_dem(path):
    """(lat, lon, elev) 2-D arrays of the HRDPS DEM grid, lon in -180..180."""
    try:
        import xarray as xr
        ds = xr.open_dataset(path, engine="cfgrib", backend_kwargs={"indexpath": ""})
        v = ds[list(ds.data_vars)[0]]
        lat, lon, z = ds["latitude"].values, ds["longitude"].values, v.values
    except Exception as e_xr:
        try:
            import pygrib
            with pygrib.open(str(path)) as g:
                m = g.message(1)
                z = m.values
                lat, lon = m.latlons()
        except Exception as e_pg:
            import eccodes
            with open(path, "rb") as fh:
                h = eccodes.codes_grib_new_from_file(fh)
                ni, nj = eccodes.codes_get(h, "Ni"), eccodes.codes_get(h, "Nj")
                lat = eccodes.codes_get_array(h, "latitudes").reshape(nj, ni)
                lon = eccodes.codes_get_array(h, "longitudes").reshape(nj, ni)
                z = eccodes.codes_get_values(h).reshape(nj, ni)
                eccodes.codes_release(h)
            print(f"(read with eccodes; cfgrib: {e_xr}; pygrib: {e_pg})")
    lon = np.where(lon > 180, lon - 360, lon)
    return np.asarray(lat), np.asarray(lon), np.asarray(z, dtype=float)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--dem", required=True)
    p.add_argument("--out", default=str(HERE / "glacier_cells.csv"))
    p.add_argument("--buffer-km", type=float, default=5.0)
    a = p.parse_args()

    region = gpd.read_file(HERE / "glacier_sreg.geojson").to_crs(UTM).geometry.pipe(_union)
    road = gpd.read_file(HERE / "hwy1_glacier.geojson").to_crs(UTM).geometry.pipe(_union)
    area = region.intersection(road.buffer(a.buffer_km * 1000))

    lat, lon, z = read_dem(a.dem)
    w, s, e, n = gpd.GeoSeries([area], crs=UTM).to_crs("EPSG:4326").total_bounds
    box = (lat > s - 0.1) & (lat < n + 0.1) & (lon > w - 0.1) & (lon < e + 0.1)
    cells = gpd.GeoDataFrame({"lat": lat[box], "lon": lon[box], "hrdps_elev": z[box]},
                             geometry=gpd.points_from_xy(lon[box], lat[box]), crs="EPSG:4326")
    cu = cells.to_crs(UTM)
    keep = cu.within(area).values
    cells, cu = cells[keep].copy(), cu[keep]
    if cells.empty:
        raise SystemExit("no DEM cells in the corridor - check the DEM grid and the geojson files")
    cells["road_km"] = cu.distance(road).values / 1000
    # chainage measured from the west end of the line, whichever way the line was drawn
    ch = np.array([road.project(pt) for pt in cu.geometry]) / 1000
    x0, x1 = road.interpolate(0).x, road.interpolate(road.length).x
    cells["chainage_km"] = ch if x0 < x1 else road.length / 1000 - ch
    cells = cells.sort_values(["chainage_km", "road_km"]).reset_index(drop=True)
    cells["station_id"] = [f"ROGERS_{i + 1:03d}" for i in range(len(cells))]
    cells["sreg"] = "GLACIER"

    out = pd.DataFrame(cells.drop(columns="geometry"))[
        ["station_id", "lat", "lon", "hrdps_elev", "road_km", "chainage_km", "sreg"]]
    out = out.round({"lat": 5, "lon": 5, "hrdps_elev": 0, "road_km": 2, "chainage_km": 2})
    out["hrdps_elev"] = out["hrdps_elev"].astype(int)
    out.to_csv(a.out, index=False, lineterminator="\n")

    nn = np.array([np.sort(cu.distance(g).values)[1] for g in cu.geometry]) / 1000
    print(f"{len(out)} cells within {a.buffer_km:g} km of Hwy 1 inside GLACIER -> {a.out}")
    print(f"elevation {out.hrdps_elev.min()}-{out.hrdps_elev.max()} m, nearest-neighbour "
          f"spacing {nn.min():.2f}-{nn.max():.2f} km (HRDPS 2.5 km), "
          f"chainage {out.chainage_km.min():.1f}-{out.chainage_km.max():.1f} km")
    if len(out) * 5 > 5000:
        print("WARNING: many slots; check the Slurm memory/time in submit.sh")


if __name__ == "__main__":
    main()
