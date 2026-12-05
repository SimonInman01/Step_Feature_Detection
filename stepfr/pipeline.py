"""STEP -> part models (Feature Parameter Store) -> NC1.

One part model per solid, schema 'stepfr.partmodel/1.1' (the 1.0 shape from the
earlier work plus explicit review state):

    status: "ready" | "pending"         - pending = Needs Attention, never exported silently
    attention: [ {code, message, ...} ] - every reason the part is pending
"""
import hashlib
import math
import os

from . import brep, catalogue, features, nc1, p21, section
from . import vec as V

SCHEMA = "stepfr.partmodel/1.1"


def _r(v, n=3):
    return round(float(v), n)


def interpret_file(path, cat=None):
    cat = cat or catalogue.Catalogue.load()
    step = p21.read(path)
    out = []
    for part in brep.parts(step):
        try:
            out.append(interpret_part(part, step, path, cat))
        except Exception as e:      # never drop a solid silently
            out.append({"schema": SCHEMA, "status": "pending",
                        "part": {"solidEntityId": part.solid_id, "name": part.name},
                        "attention": [{"code": "crash", "message": "interpreter failed: %r" % e}]})
    return out


def interpret_part(part, step, path, cat):
    attention = []
    for fid, why in getattr(part, "broken_faces", []):
        attention.append({"code": "step.read", "message": "face could not be read: %s" % why, "stepEntityIds": [fid]})
    frame, length, sl, sec, info = section.derive_frame(part)
    m = catalogue.match(sec, cat, source=step.originating_system)
    if m["status"] != "matched":
        for r in m["reasons"]:
            attention.append({"code": "catalogue", "message": r})
    if info.get("slice_agreement", 1) < 0.5 and not info.get("plate"):
        attention.append({"code": "section.unstable",
                          "message": "cross-section differs along the length at most stations (%.0f%% agree)"
                                     % (100 * info["slice_agreement"])})
    shape = sec.shape
    dims = dict(sec.dims)
    views = features.views_for(shape, dims, sec.orient) if shape not in ("unknown", "CHS", "ROUND") else []
    if shape in ("CHS", "ROUND"):
        attention.append({"code": "tube.features",
                          "message": "tube features (saddles, tube end cuts) are not recognised yet"})
    if shape == "T":
        attention.append({"code": "section.T", "message": "T sections: DSTV face mapping not verified"})

    holes, hole_faces = features.recognise_holes(part, frame, views, length, dims)
    for h in holes:
        if h["status"] != "ok":
            attention.append({"code": "hole", "message": h.get("reason", "hole needs attention"),
                              "stepEntityIds": h["evidence"]["stepEntityIds"]})

    # contours per view
    local_loops = [[frame.to_local(p) for p in lp.points] for f in part.faces for lp in f.loops]
    contours = []
    if shape == "PLATE":
        outer, inner = features.plate_outline(part, frame, hole_faces)
        views_loop = []
        if outer:
            outer = features.orient_ccw_from_origin(outer)
            straight = len(outer) == 4 and not any(v[2] for v in outer)
            contours.append({"type": "outerContour", "face": "v",
                             "label": "Rectangular plate" if straight else "Outer contour",
                             "status": "ok", "points": [[_r(x), _r(y)] for x, y, _ in outer],
                             "radii": [_r(r) for _, _, r in outer],
                             "evidence": {"recogniser": "contour.plate.loop", "notes": "outer loop of the plate face"}})
        else:
            attention.append({"code": "contour", "message": "plate face has no outer loop"})
        for k, lp in enumerate(inner):
            lp = features.orient_ccw_from_origin(lp)
            contours.append({"type": "innerContour", "face": "v", "label": "Opening", "status": "ok",
                             "points": [[_r(x), _r(y)] for x, y, _ in lp], "radii": [_r(r) for _, _, r in lp],
                             "evidence": {"recogniser": "innerContour.plate.loop",
                                          "notes": "inner loop of the plate face that is not a round hole"}})
    for v in (views if shape != "PLATE" else []):
        if shape == "L":
            y_extent = dims["leg_a"] if v.y_axis == 1 else dims["leg_b"]
        else:
            y_extent = dims["h"] if v.y_axis == 1 else dims["b"]
        poly, problems = features.silhouette(local_loops, v, y_extent)
        if poly is None:
            attention.append({"code": "contour", "message": "; ".join(problems)})
            continue
        poly = features.rotate_to_start(poly)
        straight = features.is_rectangle(poly, length, y_extent)
        contours.append({"type": "outerContour", "face": v.name,
                         "label": "Straight ends" if straight else "Outer contour",
                         "status": "needsAttention" if problems else "ok",
                         "points": [[_r(x), _r(y)] for x, y in poly],
                         "evidence": {"recogniser": "contour.silhouette", "notes": "; ".join(problems)}})
        for p in problems:
            attention.append({"code": "contour", "message": p})

    residue = features.attribute_faces(part, frame, views, hole_faces) if views else []
    for f, why in residue:
        attention.append({"code": "residue", "message": why, "stepEntityIds": [f.id], "surface": f.kind})

    entry = m.get("entry") or {}
    model = {
        "schema": SCHEMA,
        "status": "ready" if not attention else "pending",
        "units": {"length": "mm", "angle": "deg"},
        "part": {
            "name": part.name, "solidEntityId": part.solid_id, "instances": part.instances,
            "source": {"file": os.path.basename(path), "schema": step.schema,
                       "originatingSystem": step.originating_system, "lengthUnit": part.unit_name,
                       "mmPerUnit": part.scale},
        },
        "stock": {
            "shape": shape, "code": m.get("code"), "designation": entry.get("name"),
            "catalogueStatus": m["status"], "length": _r(length, 2),
            "measured": {k: _r(v) for k, v in dims.items()},
            "catalogue": {k: entry.get(k) for k in ("h", "b", "tf", "tw", "r", "weight_per_m", "paint_per_m")}
            if entry else None,
            "deviationsMm": m.get("deviations"), "toleranceMm": m.get("tolerance"),
            "catalogueProduct": entry.get("product"), "catalogueNotes": m.get("notes") or [],
            "catalogueAlternatives": m.get("alternatives") or [], "radiusRule": m.get("radiusRule"),
            "notes": sec.notes,
        },
        "lcs": {"origin": [_r(c) for c in frame.origin], "xAxis": [_r(c, 6) for c in frame.ex],
                "yAxis": [_r(c, 6) for c in frame.ey], "zAxis": [_r(c, 6) for c in frame.ez]},
        "views": [{"face": v.name, "normalAxis": v.normal_axis, "yAxis": v.y_axis,
                   "region": [v.region[0], _r(max(v.region[1], -1e6)), _r(min(v.region[2], 1e6))],
                   "through": v.through} for v in views],
        "features": holes + contours,
        "residue": [{"stepEntityId": f.id, "surface": f.kind, "why": why} for f, why in residue],
        "attention": attention,
    }
    model["signature"] = signature(model)
    return model


def signature(model):
    """Geometry fingerprint used to group identical solids into one mark."""
    st = model["stock"]
    hs = sorted((h["placement"]["face"], round(h["placement"]["x"], 1), round(h["placement"]["y"], 1),
                 round(h["diameter"], 1)) for h in model["features"]
                if h["type"] == "hole" and "placement" in h)
    cs = sorted((c["type"], c["face"], tuple(tuple(round(v, 1) for v in p) for p in c["points"]))
                for c in model["features"] if c["type"] in ("outerContour", "innerContour"))
    raw = repr((st["designation"], round(st["length"], 1), hs, cs))
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


# ---------------------------------------------------------------------------
# NC1 export

def to_nc1(model, mark=None, order="", grade="", allow_pending=False):
    """Returns (text, refused_reasons). Pending parts are refused unless
    allow_pending, in which case the file carries a NOT FOR MANUFACTURE banner."""
    st = model["stock"]
    reasons = [a["message"] for a in model.get("attention", [])]
    if reasons and not allow_pending:
        return None, reasons
    code = st.get("code") or "?"
    cat = st.get("catalogue") or {}
    meas = st["measured"]
    if code == "B":
        h, b, tf, tw, r = meas["h"], meas["b"], meas["b"], meas["b"], 0.0
    elif code == "L":
        h, b = cat.get("h"), cat.get("b")
        tf = tw = cat.get("tf")
        r = cat.get("r")
    else:
        h, b, tf, tw, r = (cat.get(k) for k in ("h", "b", "tf", "tw", "r"))
    if code != "B" and r is None:
        r = meas.get("r")           # Master Catalogue has no radii: write the measured one
    mark = mark or model["part"]["name"]
    if code == "B":
        weight = 7850.0 * (h / 1000.0) * (b / 1000.0)            # kg per metre of plate length
        paint = 2 * (h + b) / 1000.0                              # m2 per metre
    else:
        weight = cat.get("weight_per_m") or 0.0
        paint = cat.get("paint_per_m") or 0.0
    # every header line must carry a value: readers (ours included) skip blank lines
    header = {"order": order or "-", "drawing": mark, "phase": 1, "piece": mark, "grade": grade or "-",
              "quantity": model["part"].get("instances", 1), "profile": st.get("designation") or "-",
              "code": code, "length": st["length"], "h": h or 0, "b": b or 0, "tf": tf or 0, "tw": tw or 0,
              "r": r or 0, "weight_per_m": weight, "paint_per_m": paint}
    comments = []
    if reasons:
        comments.append("NOT FOR MANUFACTURE - part is PENDING / NEEDS ATTENTION:")
        comments.extend("  - " + r[:120] for r in reasons[:20])
    blocks = []
    for c in model["features"]:
        if c["type"] in ("outerContour", "innerContour") and c["status"] == "ok":
            radii = c.get("radii") or [0.0] * len(c["points"])
            pts = [(p[0], p[1], r) for p, r in zip(c["points"], radii)]
            pts = pts + [(pts[0][0], pts[0][1], 0.0)]
            ref = "u" if code == "B" else "s"
            blocks.append(("AK" if c["type"] == "outerContour" else "IK", nc1.contour_lines(c["face"], pts, ref)))
    hole_lines = []
    for hl in model["features"]:
        if hl["type"] == "hole" and "placement" in hl:
            p = hl["placement"]
            depth = None if hl["depth"].get("through") else hl["depth"].get("depth")
            hole_lines.append(nc1.hole_line(p["face"], p["x"], p["y"], hl["diameter"], "s", depth))
    if hole_lines:
        blocks.append(("BO", hole_lines))
    return nc1.write(header, blocks, comments), reasons
