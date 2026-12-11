#!/usr/bin/env python3
"""
Make a raw SNOWPACK ZarrIO store from the Fir runs readable by xsnow.

Two known problems with the 2025-26 shared-archive stores (see ../CONTEXT.md):

1. Arrays whose .zattrs lost `_ARRAY_DIMENSIONS` (every writer rewrites each array's
   attributes; a race left wind_trans24 without them). xarray, and so xsnow, then refuses
   the whole store. Fixed by naming the dimensions from the array's shape, using the sizes
   of the arrays that still have them.
2. MS_Rain / MS_Snow in `kg m-2`: with PRECIP_RATES = FALSE (ops ini) SNOWPACK writes sums
   per output step, and xsnow's registry wants a rate in `kg m-2 s-1`. Fixed by dividing
   by the output step (21600 s) and relabelling. Checked on the glacier store: season
   rain + snow equals the SMET PSUM per cell.

Run directly, it fixes a store IN PLACE: use that only on a laptop copy. On Fir use
make_view.py, which applies the same fixes to a view and leaves the raw archive untouched.
Default is a dry run that only reports. --apply changes the store, keeping each original
.zattrs as .zattrs.orig. Running it twice is safe: fixed arrays are skipped.

    python fix_store.py STORE.zarr            # report
    python fix_store.py STORE.zarr --apply    # fix
"""
import argparse
import json
import shutil
from pathlib import Path

PRECIP_SUMS = ("MS_Rain", "MS_Snow")


def zattrs(arr_dir):
    p = Path(arr_dir) / ".zattrs"
    return json.loads(p.read_text()) if p.exists() else {}


def check_writable(path, root):
    """Refuse to write through a link: in a view, links point into the raw archive."""
    path, root = Path(path), Path(root)
    for p in [path, *path.parents]:
        if p.is_symlink():
            raise SystemExit(f"refusing to write {path}: {p} is a link (into the raw archive?)")
        if p == root:
            break


def backup(arr_dir, root):
    orig = arr_dir / ".zattrs.orig"
    if not orig.exists() and (arr_dir / ".zattrs").exists():
        check_writable(orig, root)
        shutil.copy(arr_dir / ".zattrs", orig)


def find_fixes(store, require_arrays=True):
    """What a store needs: ({array dir relative to store: dims}, [ambiguous dirs], [precip names]).

    Arrays behind directory links (a view's untouched arrays) are not looked at."""
    store = Path(store)
    arrays = sorted(z.parent for z in store.glob("**/.zarray"))
    if not arrays and require_arrays:
        raise SystemExit(f"{store}: no Zarr arrays found")

    # dimension name per size, from the arrays that still carry their names
    size_names = {}
    for d in arrays:
        names = zattrs(d).get("_ARRAY_DIMENSIONS")
        shape = json.loads((d / ".zarray").read_text())["shape"]
        if names and len(names) == len(shape):
            for n, s in zip(names, shape):
                size_names.setdefault(s, set()).add(n)

    dims, ambiguous = {}, []
    for d in arrays:
        if "_ARRAY_DIMENSIONS" in zattrs(d):
            continue
        shape = json.loads((d / ".zarray").read_text())["shape"]
        guess = [size_names.get(s, set()) for s in shape]
        if all(len(g) == 1 for g in guess):
            dims[d.relative_to(store)] = [next(iter(g)) for g in guess]
        else:
            ambiguous.append(d.relative_to(store))

    precip = [n for n in PRECIP_SUMS
              if (store / n / ".zarray").exists() and zattrs(store / n).get("units") == "kg m-2"]
    return dims, ambiguous, precip


def apply_fixes(store, dims, precip, step_s=21600.0):
    store = Path(store)
    for rel, names in dims.items():
        d = store / rel
        backup(d, store)
        attrs = zattrs(d)
        attrs["_ARRAY_DIMENSIONS"] = names
        check_writable(d / ".zattrs", store)
        (d / ".zattrs").write_text(json.dumps(attrs, indent=2))
    if not precip:
        return
    import zarr  # only needed for the data rewrite
    g = zarr.open_group(str(store), mode="r+", zarr_format=2)
    for name in precip:
        for f in (store / name).iterdir():
            check_writable(f, store)
        backup(store / name, store)
        arr = g[name]
        arr[:] = (arr[:] / step_s).astype(arr.dtype)
        arr.attrs.update({"units": "kg m-2 s-1",
                          "xsnow_sample_note": f"converted from SNOWPACK sums per {step_s:.0f} s "
                                               "output step (PRECIP_RATES = FALSE, kg m-2)"})


def report(dims, ambiguous, precip, step_s=21600.0):
    for rel, names in dims.items():
        print(f"{rel}: missing _ARRAY_DIMENSIONS -> {names}")
    for rel in ambiguous:
        print(f"{rel}: missing _ARRAY_DIMENSIONS and its shape is ambiguous; fix by hand")
    for name in precip:
        print(f"{name}: sums per {step_s:.0f} s output step in kg m-2 -> rate in kg m-2 s-1")


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("store")
    p.add_argument("--apply", action="store_true", help="change the store (default: report only)")
    p.add_argument("--step-s", type=float, default=21600.0, help="output step in s (TS_DAYS_BETWEEN)")
    a = p.parse_args()
    dims, ambiguous, precip = find_fixes(a.store)
    report(dims, ambiguous, precip, a.step_s)
    if a.apply:
        apply_fixes(a.store, dims, precip, a.step_s)
    n = len(dims) + len(precip)
    print(f"{n} fix(es) {'applied' if a.apply else 'needed (dry run; add --apply)'}"
          + (f", {len(ambiguous)} left for a hand fix" if ambiguous else ""))


if __name__ == "__main__":
    main()
