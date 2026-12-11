"""Master Catalogue matching (±0.5 mm).

The catalogue is a JSON list of entries:
    {"name": "UC152*152*30", "code": "I", "h": 157.6, "b": 152.9, "tf": 9.4,
     "tw": 6.5, "r": 7.6, "source": "..."}
Codes follow DSTV: I, U, L, M (RHS/SHS), RO (CHS), RU (round bar), T, C, B (plate/flat).

catalogue/sections.json is built from the Master Library workbook by
tools/import_master_library.py. It has no root/corner radii, so an entry's r may be
null: the radius is then not checked, and the part says so (stock.catalogueNotes).
tools/build_catalogue.py still builds the NC1-derived stand-in (catalogue/standin_nc1.json).
"""
import json
import os

TOLERANCE_MM = 0.5

SHAPE_TO_CODE = {"I": "I", "U": "U", "L": "L", "T": "T", "RHS": "M", "CHS": "RO",
                 "ROUND": "RU", "PLATE": "B", "FLAT": "B"}

DEFAULT_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "catalogue", "sections.json")


class Catalogue(object):
    def __init__(self, entries, path=None, meta=None):
        self.entries = entries
        self.path = path
        self.meta = meta or {}
        self.country = self.meta.get("country")
        self.by_code = {}
        for e in entries:
            if e.get("incomplete") or e.get("suspect"):   # partial or corrupt rows would mislead
                continue
            self.by_code.setdefault(e["code"], []).append(e)

    @classmethod
    def load(cls, path=None):
        path = path or DEFAULT_PATH
        with open(path) as f:
            data = json.load(f)
        if isinstance(data, dict):
            return cls(data["sections"], path, data.get("meta"))
        return cls(data, path)

    def preference(self, e):
        """Lower is better, among entries already within tolerance: the chosen country's
        own products first, then products with a published / library source."""
        own = 0 if (not self.country or self.country in (e.get("countries") or [self.country])) else 1
        return (own, 1 if e.get("review") else 0)


SAME_SIZE = 0.05   # mm: candidates this close on size are the same nominal section


def _choose(cands, tol, cat):
    """cands: (size_worst, entry, devs, swapped, rdev). size_worst covers every compared
    dimension except the radius; rdev is the radius deviation, or None when the radius
    is unknown (or not compared).

    1. No candidate within tolerance on size -> the closest, outcome "size".
    2. Eligible: within tolerance on size and the radius fits; an entry whose radius is
       unknown is eligible only if no candidate fits the size better, so it can never
       stand in for a better-sized product whose radius was checked and failed.
    3. Choose by country preference, then checked radius before unknown, then size.
    4. Nothing eligible -> the best size fit, outcome "radius".
    Returns (choice, outcome, alternatives, twins)."""
    if not cands:
        return None, "none", [], []
    inside = [c for c in cands if c[0] <= tol + 1e-9]
    if not inside:
        # nearest on size alone, preferring the chosen country's products: a radius
        # mismatch is reported with it, never used to pick a worse-sized "nearest"
        return min(cands, key=lambda c: (round(c[0], 2), cat.preference(c[1]))), "size", [], []
    best_size = min(c[0] for c in inside)
    fits = lambda c: c[4] is not None and abs(c[4]) <= tol + 1e-9
    unknown = lambda c: c[4] is None
    same = [c for c in inside if c[0] <= best_size + SAME_SIZE]
    checked_and_failed = any(not unknown(c) and not fits(c) for c in same) and not any(fits(c) for c in same)
    eligible = [c for c in inside if fits(c) or
                (unknown(c) and c[0] <= best_size + SAME_SIZE and not checked_and_failed)]
    if not eligible:
        same.sort(key=lambda c: (cat.preference(c[1]), abs(c[4]) if c[4] is not None else 1e9, c[0]))
        return same[0], "radius", [], []
    # c[5], when present: distance of the measured radius from the standard's own radius,
    # used only to break ties (e.g. a Tekla 1.25t corner sits nearer EN 10210 than EN 10219)
    eligible.sort(key=lambda c: (cat.preference(c[1]), 0 if fits(c) else 1, c[0],
                                 abs(c[5]) if len(c) > 5 and c[5] is not None else 0.0))
    pick = eligible[0]
    names = []
    for c in eligible[1:]:
        if c[1]["name"] not in names and c[1]["name"] != pick[1]["name"]:
            names.append(c[1]["name"])
    twins = []
    for c in eligible[1:]:
        e = c[1]
        if cat.preference(e) != cat.preference(pick[1]) or abs(c[0] - pick[0]) > SAME_SIZE:
            continue
        undecided = unknown(c) or unknown(pick) or e.get("radius_rule") != pick[1].get("radius_rule")
        if len(c) > 5 and len(pick) > 5 and c[5] is not None and pick[5] is not None and \
                abs(abs(c[5]) - abs(pick[5])) > tol:
            continue            # the measured radius is clearly nearer the chosen product's standard
        if undecided and e.get("process") != pick[1].get("process") and e["name"] not in [t[0] for t in twins]:
            twins.append((e["name"], e.get("process")))
    return pick, "match", names, twins


def _finish(res, choice, outcome, alts, twins, sec, tol, radius_label, measured_r):
    size_worst, e, devs, swapped, rdev = choice[:5]
    worst = max([size_worst] + ([abs(rdev)] if rdev is not None else []))
    res.update(entry=e, deviations={k: round(v, 3) for k, v in devs.items()}, swapped=swapped,
               worst=round(worst, 3))
    if alts:
        res["alternatives"] = alts[:5]
    if radius_label and e.get("r") is not None and e.get("radius_rule"):
        res["radiusRule"] = e["radius_rule"]
    if twins:
        res["notes"].append("same nominal size as %s (%s): the radius does not settle which - check the product"
                            % (", ".join(n for n, _ in twins[:3]),
                               "; ".join(sorted(set(p or "?" for _, p in twins)))))
    if radius_label and e.get("r") is None and measured_r is not None:
        res["notes"].append("%s not in the Master Catalogue: measured %.1f mm used, not checked"
                            % (radius_label, measured_r))
    if outcome == "match":
        if sec.exact:
            res["status"] = "matched"
    elif outcome == "radius":
        want = "%.2f" % e["r"]
        if e.get("r_min") is not None:
            want = "%.2f (permitted %.2f-%.2f)" % (e["r"], e["r_min"], e["r_max"])
        res["reasons"].append("size matches %s but the %s does not: measured %.2f mm, %s gives %s"
                              % (e["name"], radius_label, measured_r, e.get("radius_rule") or "catalogue", want))
    else:
        bad = ["%s %+.2f" % (k, v) for k, v in devs.items() if abs(v) > tol]
        res["reasons"].append("outside ±%.1f mm of nearest %s: %s" % (tol, e["name"], ", ".join(bad)))
    return res


def _radius_dev(val, e):
    """Deviation of a measured radius from the entry: zero inside the standard's permitted
    range (r_min..r_max) or within tolerance of the nominal, else the distance to the
    nearer of the two."""
    lo, hi = e.get("r_min"), e.get("r_max")
    dv = val - float(e["r"])
    if lo is None or hi is None:
        return dv
    if lo <= val <= hi:
        return 0.0
    out = val - lo if val < lo else val - hi
    return out if abs(out) < abs(dv) else dv


def _measured_vector(sec):
    """Dimensions compared for each shape, in catalogue terms. Returns list of
    (catalogue key, measured value, label)."""
    d = sec.dims
    if sec.shape in ("I", "U", "T"):
        return [("h", d["h"], "depth"), ("b", d["b"], "width"), ("tf", d["tf"], "flange thickness"),
                ("tw", d["tw"], "web thickness"), ("r", d["r"], "root radius")]
    if sec.shape == "RHS":
        return [("h", d["h"], "depth"), ("b", d["b"], "width"), ("tf", d["tf"], "wall thickness"),
                ("r", d["r"], "corner radius")]
    if sec.shape in ("CHS",):
        return [("h", d["h"], "outside diameter"), ("tf", d["tf"], "wall thickness")]
    if sec.shape == "ROUND":
        return [("h", d["h"], "diameter")]
    return []


TEKLA_HOLLOW_CORNER = 1.25   # x wall: Tekla models RHS/SHS corners at 1.25t (agreed 2026-12-05)


def is_tekla(source):
    return "tekla" in (source or "").lower()


def match(sec, cat, tol=TOLERANCE_MM, source=None):
    """Returns a dict:
        status: 'matched' | 'pending'
        entry: catalogue entry (matched or nearest)
        deviations: {label: measured - catalogue}
        reasons: [why pending]
        orientation: for L/RHS, whether measured axes are swapped vs catalogue h/b
    """
    code = SHAPE_TO_CODE.get(sec.shape)
    res = {"status": "pending", "entry": None, "deviations": {}, "reasons": [], "notes": [], "swapped": False,
           "code": code, "tolerance": tol}
    if code is None:
        res["reasons"].append("section shape not recognised: %s" % "; ".join(sec.notes or [sec.shape]))
        return res
    if not sec.exact:
        res["reasons"].append("section measured with caveats: %s" % "; ".join(sec.notes))
    if code == "B":
        return _match_plate(sec, cat, tol, res)
    cands = cat.by_code.get(code, [])
    if code == "L":
        return _match_angle(sec, cands, tol, res, cat)
    vec = _measured_vector(sec)
    scored = []
    for e in cands:
        for swapped in ((False, True) if code == "M" else (False,)):
            devs = {}
            size_worst = 0.0
            rdev = None
            for key, val, label in vec:
                ref_key = {"h": "b", "b": "h"}.get(key, key) if swapped else key
                if e.get(ref_key) is None or val is None:
                    continue            # only r may be missing: complete rows are enforced on load
                if key == "r":
                    rdev = _radius_dev(val, e)
                    if code == "M" and is_tekla(source) and e.get("tf"):
                        tk = val - TEKLA_HOLLOW_CORNER * float(e["tf"])
                        if abs(tk) < abs(rdev):
                            rdev = tk
                    devs[label] = rdev
                else:
                    devs[label] = val - float(e[ref_key])
                    size_worst = max(size_worst, abs(devs[label]))
            std = _radius_dev(sec.dims["r"], e) if e.get("r") is not None and sec.dims.get("r") is not None else None
            scored.append((size_worst, e, devs, swapped, rdev, std))
    if not scored:
        res["reasons"].append("no catalogue entries for code %s" % code)
        return res
    choice, outcome, alts, twins = _choose(scored, tol, cat)
    rlabel = {"RHS": "corner radius"}.get(sec.shape, "root radius") if sec.shape in ("I", "U", "T", "RHS") else None
    res = _finish(res, choice, outcome, alts, twins, sec, tol, rlabel, sec.dims.get("r"))
    e, r = choice[1], sec.dims.get("r")
    if code == "M" and outcome == "match" and is_tekla(source) and r is not None and e.get("r") is not None \
            and abs(_radius_dev(r, e)) > tol + 1e-9:
        res["radiusRule"] = "Tekla 1.25t"
        res["notes"].append("corner radius %.2f mm is Tekla's 1.25t, not %s (%.2f): accepted for Tekla models"
                            % (r, e.get("radius_rule") or "catalogue", e["r"]))
    return res


def _match_angle(sec, cands, tol, res, cat):
    d = sec.dims
    legs = sorted([d["leg_a"], d["leg_b"]], reverse=True)
    scored = []
    for e in cands:
        devs = {"long leg": legs[0] - e["h"], "short leg": legs[1] - e["b"], "thickness": d["t"] - e["tf"]}
        size_worst = max(abs(v) for v in devs.values())
        rdev = None
        if e.get("r") is not None and d.get("r") is not None:
            rdev = devs["root radius"] = _radius_dev(d["r"], e)
        scored.append((size_worst, e, devs, False, rdev))
    if not scored:
        res["reasons"].append("no catalogue angles")
        return res
    choice, outcome, alts, twins = _choose(scored, tol, cat)
    return _finish(res, choice, outcome, alts, twins, sec, tol, "root radius", d.get("r"))


def _match_plate(sec, cat, tol, res):
    t = sec.dims["b"]
    cands = [e for e in cat.by_code.get("B", []) if e.get("kind", "plate") == "plate"]
    scored = [(abs(t - e["tf"]), e, {"thickness": t - e["tf"]}, False, 0.0) for e in cands]
    if not scored:
        res["reasons"].append("no plate thicknesses in catalogue")
        return res
    choice, _, alts, _ = _choose(scored, tol, cat)
    worst, e = choice[0], choice[1]          # plates: thickness only, process does not apply
    res.update(entry=e, deviations={"thickness": round(choice[2]["thickness"], 3)}, worst=round(worst, 3))
    if worst <= tol + 1e-9:
        res["status"] = "matched"
    else:
        res["reasons"].append("plate thickness %.2f not in catalogue (nearest %s)" % (t, e["name"]))
    return res
