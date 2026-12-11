#!/usr/bin/env python3
"""
Empty initial .sno files, one per station and virtual slope, as opera inputs/smet/sno_generator.R:
suffix "", 1, 2, 3, 4  ->  flat, then 38 deg N, E, S, W.  No soil layers (use_soil = FALSE in ops).

    python make_sno.py --csv $SMET_DIR/sites/points.csv --out $SNO_DIR/sites --date 2025-09-01T00:00:00

--csv is the points.csv written by make_smet.py (station_id, lat, lon, altitude), so each .sno
carries exactly the altitude its SMET forcing was prepared for.
"""
import argparse
import csv
from pathlib import Path

SLOPES = [("", 0, 0), ("1", 38, 0), ("2", 38, 90), ("3", 38, 180), ("4", 38, 270)]
FIELDS = ("timestamp Layer_Thick T Vol_Frac_I Vol_Frac_W Vol_Frac_V Vol_Frac_S Rho_S Conduc_S "
          "HeatCapac_S rg rb dd sp mk mass_hoar ne CDot metamo")

TEMPLATE = """SMET 1.1 ASCII
[HEADER]
station_id       = {sid}
station_name     = {sid}
latitude         = {lat}
longitude        = {lon}
altitude         = {alt}
nodata           = -999
tz               = 0
ProfileDate      = {date}
HS_Last          = 0
SlopeAngle       = {angle}
SlopeAzi         = {azi}
nSoilLayerData   = 0
nSnowLayerData   = 0
SoilAlbedo       = 0.15
BareSoil_z0      = 0.2
CanopyHeight     = 0
CanopyLeafAreaIndex = 0
CanopyDirectThroughfall = 1
WindScalingFactor = 1
ErosionLevel     = 0
TimeCountDeltaHS = 0
fields           = {fields}
[DATA]
"""


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--csv", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--date", required=True, help="ProfileDate = simulation start, UTC")
    a = p.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    n = 0
    with open(a.csv) as fh:
        for r in csv.DictReader(fh):
            for suffix, angle, azi in SLOPES:
                (out / f"{r['station_id']}{suffix}.sno").write_text(TEMPLATE.format(
                    sid=r["station_id"], lat=r["lat"], lon=r["lon"], alt=round(float(r["altitude"])),
                    date=a.date, angle=angle, azi=azi, fields=FIELDS))
                n += 1
    print(f"wrote {n} sno files to {out}")


if __name__ == "__main__":
    main()
