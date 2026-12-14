#!/usr/bin/env python3
"""
Build a fixed, xsnow-readable *view* of a raw SNOWPACK ZarrIO store without changing it.

The view is a directory of links to the raw arrays. Only what fix_store.py has to change is
a real copy: the metadata files of an array that lost `_ARRAY_DIMENSIONS` (its chunks stay
links), and the small MS_Rain / MS_Snow arrays, whose values are rewritten. The fixes are
then applied to the view, and every write checks that it does not pass through a link, so
the raw archive on Fir is never touched. The view costs a few MB.

The run's station index is linked next to the view as <view>.stations.txt, where xsnow
looks for it.

    python make_view.py RAW.zarr VIEW.zarr [--station-index station_index.txt]
"""
import argparse
import json
import os
import shutil
from pathlib import Path

from fix_store import apply_fixes, find_fixes, report


def build(raw, view, attr_dirs, data_dirs):
    """Mirror raw into view: links, except real dirs on the way to anything we must change."""
    def needs_real(rel):
        return any(rel == p or rel in p.parents for p in attr_dirs | data_dirs)

    def mirror(src, dst):
        dst.mkdir()
        for e in sorted(src.iterdir()):
            rel = e.relative_to(raw)
            out = dst / e.name
            if e.is_file():
                shutil.copy2(e, out) if e.name.startswith(".") else os.symlink(e, out)
            elif rel in data_dirs:
                shutil.copytree(e, out)                      # small: rewritten in the view
            elif rel in attr_dirs:
                out.mkdir()
                for f in sorted(e.iterdir()):                # metadata copied, chunks linked
                    shutil.copy2(f, out / f.name) if f.name.startswith(".") else os.symlink(f, out / f.name)
            elif needs_real(rel):
                mirror(e, out)                               # a group holding something to fix
            else:
                os.symlink(e, out)
    mirror(raw, view)


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("raw")
    p.add_argument("view")
    p.add_argument("--station-index", help="the run's station_index.txt (linked as <view>.stations.txt)")
    p.add_argument("--step-s", type=float, default=21600.0, help="output step in s")
    a = p.parse_args()
    raw, view = Path(a.raw).resolve(), Path(a.view).absolute()
    if not (raw / ".zgroup").exists():
        raise SystemExit(f"{raw}: not a Zarr v2 store")
    if view.exists() or view.is_symlink():
        raise SystemExit(f"{view} exists; remove it first (it only holds links and small copies)")

    dims, ambiguous, precip = find_fixes(raw)
    report(dims, ambiguous, precip, a.step_s)
    if ambiguous:
        raise SystemExit("ambiguous arrays: fix by hand before converting")

    build(raw, view, set(dims), {Path(n) for n in precip})
    attrs = json.loads((view / ".zattrs").read_text())
    attrs["xsnow_sample_view_of"] = str(raw)
    (view / ".zattrs").write_text(json.dumps(attrs, indent=2))
    apply_fixes(view, dims, precip, a.step_s)
    if a.station_index:
        os.symlink(Path(a.station_index).resolve(), Path(f"{view}.stations.txt"))

    left, _, still = find_fixes(view, require_arrays=False)   # its real arrays only
    if left or still:
        raise SystemExit(f"view still needs fixes: {list(left)} {still}")
    n_real = sum(1 for d, _, fs in os.walk(view) for f in fs   # os.walk does not enter links
                 if not os.path.islink(os.path.join(d, f)))
    print(f"view {view}: {len(dims) + len(precip)} fix(es), {n_real} real files, the rest links to {raw}")


if __name__ == "__main__":
    main()
