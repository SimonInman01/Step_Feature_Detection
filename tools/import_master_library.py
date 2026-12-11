"""Convert the Master Library workbook into catalogue/sections.json.

    python3 tools/import_master_library.py "catalogue/source/Master_Library 3.xlsx" \
        --properties catalogue/source/conversions/Master_Library.xlsx [--country UK] [-o ...]

One catalogue entry per Master Library product. The designation is the product's
primary name in the chosen country (e.g. UK: UB203*133*25), else its global name.

Section properties come from columns Q-X (Radius 1, Radius 2, Flange slope, Hole
gauges w1-w3, Area, Surface per metre). They are read from the main workbook if it
has them, else from --properties (the "Catalogue conversions" Master_Library.xlsx).
Rows are joined on shape group + process + h, b, ts, tg, since product codes were
renumbered between versions; the global name is the fallback.
  * r          = Radius 1: root radius (open sections) / outside corner (hollow).
                 Rectangular / square hollow rows citing EN 10219 or EN 10210 take the
                 standard's corner instead (see hollow_corner), with the permitted range
                 (r_min, r_max) for EN 10219. Other standards keep Radius 1, if any.
  * r_inner    = Radius 2: toe radius (open) / inside corner (hollow)
  * paint_per_m (m2/m) = Surface per metre (mm2/mm) / 1000
Rows whose wall or thickness is impossible for their size (the GOST names that were
split wrongly, e.g. PK10X0.8_32931_2015 read as wall 2015) are marked "suspect"
and never matched.
"""
import argparse
import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import xlsx  # noqa: E402

GROUP_CODE = {
    "I / H section": "I", "Channel": "U", "Angle": "L", "Tee": "T", "T bar": "T",
    "Rectangular / square hollow": "M", "Circular hollow": "RO", "Round bar": "RU",
    "Flat bar": "B", "Square bar": "B", "Plate": "B",
}


def cold_rolled_code(process):
    p = process.lower()
    if "hollow" in p:
        return "M"
    if "angle" in p:
        return "L"
    if "zed" in p or " z " in p + " ":
        return "Z"
    if "u section" in p:
        return "U"
    return "C"          # C / sigma / eaves / floor beams / studs: no recogniser yet


def primary_name(names, country):
    for part in (names or "").split(";"):
        part = part.strip()
        if part.startswith(country + ":"):
            return part.split(":", 1)[1].strip()
    return None


def any_primary_name(names):
    """First country's own name, e.g. 'W30X99' for a US-only product."""
    for part in (names or "").split(";"):
        if ":" in part:
            return part.split(":", 1)[1].strip()
    return None


PROPS = [("r", "Radius 1"), ("r_inner", "Radius 2"), ("flange_slope_pct", "Flange slope"),
         ("gauge_w1", "Hole gauge w1"), ("gauge_w2", "Hole gauge w2"), ("gauge_w3", "Hole gauge w3"),
         ("area_mm2", "Area"), ("surface_mm2_per_mm", "Surface per metre")]


def prop_columns(hdr):
    out = {}
    for key, prefix in PROPS:
        for i, name in enumerate(hdr):
            if str(name or "").startswith(prefix):
                out[key] = i
    return out


def load_properties(path):
    """(group, process, h, b, ts, tg) -> props, and global name -> props."""
    rows = xlsx.read(path)["Master_Library"]
    pc = prop_columns(rows[0])
    by_key, by_name, conflicts = {}, {}, set()
    for r in rows[1:]:
        g = lambda i: r[i] if i < len(r) else None
        props = {k: g(i) for k, i in pc.items()}
        if all(v is None for v in props.values()):
            continue
        key = tuple(g(i) for i in (2, 3, 6, 7, 8, 9))
        if key in by_key and by_key[key] != props:
            conflicts.add(key)
        by_key.setdefault(key, props)
        by_name.setdefault(g(1), props)
    for k in conflicts:                 # same size, different properties: do not guess
        by_key.pop(k, None)
    return by_key, by_name, len(conflicts)


def hollow_corner(standard, process, t):
    """Corner radii for rectangular / square hollow sections from the product standard.
    Returns dict(r, r_inner, r_min, r_max, radius_rule) or None when no rule is known.
      EN 10219-2 (cold-formed): r_o = 2t (t<=6), 2.5t (6<t<=10), 3t (t>10);
                                permitted 1.6-2.4t, 2.0-3.0t, 2.4-3.6t; r_i = r_o - t
      EN 10210-2 (hot-finished): r_o = 1.5t, r_i = 1.0t (no range: +/-0.5 mm applies)
    """
    if not t:
        return None
    st, pr = (standard or "").upper(), (process or "").lower()
    if "10219" in st or ("SWE" in st and "COLD" in st):
        k, lo, hi = (2.0, 1.6, 2.4) if t <= 6 else (2.5, 2.0, 3.0) if t <= 10 else (3.0, 2.4, 3.6)
        return {"r": round(k * t, 3), "r_inner": round((k - 1) * t, 3), "r_min": round(lo * t, 3),
                "r_max": round(hi * t, 3), "radius_rule": "EN 10219-2"}
    if "10210" in st or ("SWE" in st and "WELDED" in st and "hot" in pr):
        return {"r": round(1.5 * t, 3), "r_inner": round(1.0 * t, 3), "radius_rule": "EN 10210-2"}
    return None


def suspect(group, h, b, ts):
    """True if the wall / leg thickness cannot belong to this size."""
    if ts is None or h is None or group in ("Flat bar", "Plate", "Square bar", "Round bar"):
        return False
    small = min(x for x in (h, b) if x) if (b or h) else None
    if group == "Circular hollow":
        return ts > 0.5 * h
    return small is not None and ts >= 0.5 * small


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("xlsx")
    ap.add_argument("--country", default="UK")
    ap.add_argument("--properties", help="workbook carrying columns Q-X, if the main one does not")
    ap.add_argument("-o", "--out", default=os.path.join(ROOT, "catalogue", "sections.json"))
    a = ap.parse_args()

    rows = xlsx.read(a.xlsx)["Master_Library"]
    hdr = rows[0]
    col = {name: i for i, name in enumerate(hdr)}

    def g(r, name):
        i = col[name]
        return r[i] if i < len(r) else None

    own = prop_columns(hdr)
    by_key, by_name, n_conflicts = ({}, {}, 0)
    if a.properties:
        by_key, by_name, n_conflicts = load_properties(a.properties)

    out, skipped, stats = [], collections.Counter(), collections.Counter()
    for r in rows[1:]:
        group, process = g(r, "Shape group"), g(r, "Process") or ""
        code = cold_rolled_code(process) if group == "Cold-rolled section (maker)" else GROUP_CODE.get(group)
        if code is None:
            skipped["unknown shape group %s" % group] += 1
            continue
        h, b = g(r, "h / OD / long leg (mm)"), g(r, "b / short leg (mm)")
        ts, tg = g(r, "ts / wall (mm)"), g(r, "tg (mm)")
        countries = [c.strip() for c in str(g(r, "Applied to (country codes)") or "").split(",") if c.strip()]
        names = g(r, "Primary name in each country")
        name = primary_name(names, a.country) or any_primary_name(names) or g(r, "Global name")
        e = {"name": name, "code": code, "product": g(r, "Product code"), "global_name": g(r, "Global name"),
             "group": group, "process": process, "countries": countries,
             "review": g(r, "Review flag") or None, "standard": g(r, "Standard"), "source": "Master_Library"}
        if code in ("I", "U", "T"):
            e.update(h=h, b=b, tw=ts, tf=tg)
        elif code == "L":
            e.update(h=h, b=b, tf=ts, tw=ts)
        elif code == "M":
            e.update(h=h, b=b, tf=ts, tw=ts)
        elif code == "RO":
            e.update(h=h, b=h, tf=ts, tw=ts)
        elif code == "RU":
            e.update(h=h, b=h)
        elif group == "Plate":
            e.update(kind="plate", h=0.0, b=ts, tf=ts, tw=ts)
        elif group == "Square bar":
            e.update(kind="flat", h=h, b=h, tf=h, tw=h)
        elif group == "Flat bar":
            e.update(kind="flat", h=h, b=ts, tf=ts, tw=ts)
        else:                                   # cold-rolled C / Z: kept for naming, no recogniser
            e.update(h=h, b=b, tf=ts, tw=ts)
        needed = {"I": "h b tw tf", "U": "h b tw tf", "T": "h b tw tf", "L": "h b tf", "M": "h b tf",
                  "RO": "h tf", "RU": "h"}.get(code, "")
        missing = [k for k in needed.split() if e.get(k) is None]
        if missing:
            e["incomplete"] = missing       # never matched: a partial entry would accept anything
            stats["incomplete (not matchable)"] += 1
        if not missing and suspect(group, h, b, ts):
            e["suspect"] = "thickness %s impossible for %sx%s" % (ts, h, b)
            stats["suspect (not matchable)"] += 1
        if own:
            props = {k: (r[i] if i < len(r) else None) for k, i in own.items()}
        else:
            props = by_key.get((group, g(r, "Process"), h, b, ts, tg)) or by_name.get(g(r, "Global name")) or {}
        for k, _ in PROPS:
            e[k] = props.get(k)
        for k, _ in PROPS:
            if e[k] is not None:
                stats["has " + k] += 1
        if e.get("r") is not None:
            e["radius_rule"] = "Master Library radius 1"
        if code == "M":
            rule = hollow_corner(g(r, "Standard"), process, ts)
            if rule:
                if e.get("r") is not None and abs(e["r"] - rule["r"]) > 1e-6:
                    e["r_workbook"] = e["r"]
                e.update(rule)
                stats["hollow radius by " + rule["radius_rule"]] += 1
        e["weight_per_m"] = g(r, "Mass kg/m")
        surf = e.get("surface_mm2_per_mm")
        e["paint_per_m"] = round(surf / 1000.0, 4) if surf else None
        stats[code] += 1
        out.append(e)

    meta = {"source": os.path.basename(a.xlsx), "properties": os.path.basename(a.properties or a.xlsx),
            "country": a.country, "products": len(out), "property_conflicts_dropped": n_conflicts,
            "note": "r = Radius 1 (root for open sections, outside corner for hollow); hollow-section "
                    "corners by EN 10219-2 / EN 10210-2 where the row cites them (radius_rule); "
                    "paint_per_m = Surface per metre / 1000."}
    with open(a.out, "w") as f:
        json.dump({"meta": meta, "sections": out}, f, indent=0)
    print("%d entries -> %s" % (len(out), a.out))
    for k, v in sorted(stats.items()):
        print("  %-30s %d" % (k, v))
    for k, v in skipped.items():
        print("  skipped: %s: %d" % (k, v))


if __name__ == "__main__":
    main()
