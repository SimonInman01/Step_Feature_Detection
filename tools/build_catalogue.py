"""Derive a starter section catalogue from the ST headers of reference NC1 files.

    python3 tools/build_catalogue.py data/ -o catalogue/sections.json

This is a stand-in for the Master Catalogue: it only knows sections that appear
in the reference jobs, and it inherits whatever each exporter wrote. Replace the
output with the Master Catalogue export when available (same JSON shape).
"""
import argparse
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from stepfr import nc1  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("roots", nargs="+")
    ap.add_argument("-o", "--out", default="catalogue/sections.json")
    a = ap.parse_args()
    seen = {}
    plates = {}
    for root in a.roots:
        for f in glob.glob(os.path.join(root, "**", "*.nc1"), recursive=True):
            try:
                n = nc1.read(f)
            except Exception:
                continue
            h = n.header
            code, name = str(h.get("code", "")).strip(), str(h.get("profile", "")).strip()
            if not code or not name:
                continue
            if code == "B":
                m = re.match(r"^(CHS)\s*([\d.]+)\s*[*xX]\s*([\d.]+)", name)
                if m:  # exporter unrolled a tube to a plate - recover the tube section
                    D, t = float(m.group(2)), float(m.group(3))
                    key = ("RO", name)
                    seen.setdefault(key, {"name": name, "code": "RO", "h": D, "b": D, "tf": t, "tw": t,
                                          "r": 0.0, "source": "name:" + os.path.basename(f)})
                    continue
                t = float(h.get("b") or 0)
                if t > 0:
                    plates.setdefault(round(t, 2), {"name": "PL%g" % t, "code": "B", "kind": "plate",
                                                    "h": 0.0, "b": t, "tf": t, "tw": t, "r": 0.0,
                                                    "source": "nc1:" + os.path.basename(f)})
                continue
            dims = tuple(float(h.get(k) or 0) for k in ("h", "b", "tf", "tw", "r"))
            key = (code, name, dims)
            if key not in seen:
                seen[key] = {"name": name, "code": code, "h": dims[0], "b": dims[1], "tf": dims[2],
                             "tw": dims[3], "r": dims[4], "weight_per_m": h.get("weight_per_m"),
                             "paint_per_m": h.get("paint_per_m"), "source": "nc1:" + os.path.basename(f)}
    entries = sorted(seen.values(), key=lambda e: (e["code"], e["name"])) + sorted(plates.values(), key=lambda e: e["b"])
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w") as fo:
        json.dump({"note": "Derived from reference NC1 ST headers - stand-in for the Master Catalogue",
                   "sections": entries}, fo, indent=1)
    print("%d sections, %d plate thicknesses -> %s" % (len(seen), len(plates), a.out))


if __name__ == "__main__":
    main()
