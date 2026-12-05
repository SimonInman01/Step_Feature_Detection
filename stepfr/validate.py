"""Ground-truth validation: interpreted STEP parts vs reference NC1 files.

Pairing: each reference NC1 is paired with the interpreted part of the same
section (or plate thickness) and length whose holes and contours agree best.

Orientation: a part can legitimately be laid in the machine either way round,
and exporters differ in which flange they call 'o' and which edge y is measured
from. Comparison is therefore tried under each combination of
    flip-x (reverse length), swap o<->u, flip y on web faces, flip y on flange faces
and the best is reported, together with the transform used, so a systematic
convention difference shows up as one dominant transform rather than as noise.
"""
import itertools
import os

from . import nc1

TOL = 0.5


class _Views(object):
    """Maps DSTV (face, x, y) <-> local 3D using the views stored in the model."""

    def __init__(self, model):
        st = model["stock"]
        m = st["measured"]
        self.L = st["length"]
        if st["shape"] == "L":
            self.ext = (m["leg_a"], m["leg_b"])
        else:
            self.ext = (m.get("h", 0.0), m.get("b", 0.0))
        self.views = model.get("views", [])

    def _mid(self, v):
        ax, lo, hi = v["region"]
        lo = max(lo, 0.0)
        hi = min(hi, self.ext[ax - 1])
        return (lo + hi) / 2

    def to3d(self, face, x, y):
        for v in self.views:
            if v["face"] == face:
                p = [x, 0.0, 0.0]
                p[v["yAxis"]] = y
                p[v["normalAxis"]] = self._mid(v)
                return p, v["normalAxis"]
        return None, None

    def to2d(self, p, nax):
        for v in self.views:
            ax, lo, hi = v["region"]
            if v["normalAxis"] == nax and lo - 0.05 <= p[ax] <= hi + 0.05:
                return v["face"], p[0], p[v["yAxis"]]
        return None, None, None


def transforms(model):
    """Rigid motions (det +1) and mirrors (det -1) of the part's bounding box."""
    st = model["stock"]
    m = st["measured"]
    ext = (m["leg_a"], m["leg_b"]) if st["shape"] == "L" else (m.get("h", 0.0), m.get("b", 0.0))
    swaps = (False, True) if abs(ext[0] - ext[1]) < 0.05 else (False,)
    out = []
    for sx in (1, -1):
        for sy in (1, -1):
            for sz in (1, -1):
                for sw in swaps:
                    det = sx * sy * sz * (-1 if sw else 1)
                    out.append(((sx, sy, sz, sw), det))
    return out


def _apply(p, nax, t, L, ext):
    sx, sy, sz, sw = t
    x, y, z = p
    if sx < 0:
        x = L - x
    if sy < 0:
        y = ext[0] - y
    if sz < 0:
        z = ext[1] - z
    if sw:
        y, z = z, y
        nax = {1: 2, 2: 1}[nax]
    return [x, y, z], nax


def _holes_score(ours, refs, t, vw):
    used = set()
    hit = 0
    for h in ours:
        p, nax = vw.to3d(h["face"], h["x"], h["y"])
        if p is None:
            continue
        p, nax = _apply(p, nax, t, vw.L, vw.ext)
        f, x, y = vw.to2d(p, nax)
        for i, r in enumerate(refs):
            if i in used:
                continue
            if r["face"] == f and abs(r["x"] - x) <= TOL and abs(r["y"] - y) <= TOL and abs(r["d"] - h["d"]) <= TOL:
                used.add(i)
                hit += 1
                break
    return hit


def _seg_dist(p, a, b):
    ax, ay = b[0] - a[0], b[1] - a[1]
    L2 = ax * ax + ay * ay
    if L2 == 0:
        return ((p[0] - a[0]) ** 2 + (p[1] - a[1]) ** 2) ** 0.5
    t = max(0.0, min(1.0, ((p[0] - a[0]) * ax + (p[1] - a[1]) * ay) / L2))
    return ((p[0] - a[0] - t * ax) ** 2 + (p[1] - a[1] - t * ay) ** 2) ** 0.5


def _on_outline(p, poly, tol=TOL):
    n = len(poly)
    return any(_seg_dist(p, poly[i], poly[(i + 1) % n]) <= tol for i in range(n))


def _contour_score(ours, refs, t, vw):
    """Reference contour vertices lying on our outline (same face), plus our
    vertices lying on the reference outline. Geometric equality, so an extra
    collinear vertex on either side does not count as a difference."""
    cand = {}
    for oface, opts in ours:
        tp = []
        for (x, y) in opts:
            p, nax = vw.to3d(oface, x, y)
            if p is None:
                continue
            p, nax = _apply(p, nax, t, vw.L, vw.ext)
            f, xx, yy = vw.to2d(p, nax)
            tp.append((f, (xx, yy)))
        if tp:
            cand.setdefault(tp[0][0], []).append([q for _, q in tp])
    total = hit = 0
    for rface, rpts in refs:
        rp = rpts[:-1] if len(rpts) > 1 and rpts[0][:2] == rpts[-1][:2] else rpts
        polys = cand.get(rface, [])
        for p in rp:
            total += 1
            if any(_on_outline(p, poly) for poly in polys):
                hit += 1
        for poly in polys:
            for q in poly:
                total += 1
                if _on_outline(q, rp):
                    hit += 1
    return hit, total


def compare(model, ref):
    """Score one interpreted part against one reference NC1 under every rigid
    motion of the stock box; mirrors are scored too but only win if strictly better."""
    vw = _Views(model)
    ours_h = [{"face": f["placement"]["face"], "x": f["placement"]["x"], "y": f["placement"]["y"],
               "d": f["diameter"]} for f in model["features"] if f["type"] == "hole" and "placement" in f]
    ours_c = [(f["face"], [tuple(p) for p in f["points"]]) for f in model["features"] if f["type"] == "outerContour"]
    ref_h = ref.holes()
    ref_c = [(f, expand_radii(pts)) for f, pts in ref.contours("AK")]
    best = None
    for t, det in transforms(model):
        hh = _holes_score(ours_h, ref_h, t, vw)
        ch, ct = _contour_score(ours_c, ref_c, t, vw)
        key = (hh + ch, det, hh, ch)
        if best is None or key > best[0]:
            best = (key, t, det, hh, ch, ct)
    _, t, det, hh, ch, ct = best
    return {"transform": t, "mirror": det < 0, "holes_matched": hh, "holes_ref": len(ref_h),
            "holes_ours": len(ours_h), "contour_vertices_matched": ch, "contour_vertices_ref": ct,
            "length_dev": round(vw.L - float(ref.header.get("length") or 0), 3)}


import math as _m


def _bbox(pts):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def compare_plate(model, ref):
    """Plates are compared free of in-plane orientation: the exporter's plate x-axis
    is its own modelling choice. Our outline and holes are tried rotated so each
    outline edge in turn lies along x (and flipped over), then shifted so the
    outline's box starts where the reference outline's box starts."""
    outer = [f for f in model["features"] if f["type"] == "outerContour"]
    if not outer:
        return None
    pts = [tuple(p) for p in outer[0]["points"]]
    holes = [(f["placement"]["x"], f["placement"]["y"], f["diameter"]) for f in model["features"]
             if f["type"] == "hole" and "placement" in f]
    inner = [[tuple(p) for p in f["points"]] for f in model["features"] if f["type"] == "innerContour"]
    ref_h = ref.holes()
    ref_ak = [pp for f, pts_ in ref.contours("AK") for pp in expand_radii(pts_)]
    ref_ik = [pp[:2] for f, pts_ in ref.contours("IK") for pp in pts_]
    ref_pts = ref_ak[:-1] if len(ref_ak) > 1 and ref_ak[0] == ref_ak[-1] else ref_ak
    if not ref_pts:
        return None
    rb = _bbox(ref_pts)
    angles = set([0.0, 90.0, 180.0, 270.0])
    for i in range(len(pts)):
        a, b = pts[i], pts[(i + 1) % len(pts)]
        if (a[0], a[1]) != (b[0], b[1]):
            ang = _m.degrees(_m.atan2(b[1] - a[1], b[0] - a[0]))
            angles.update([round(-ang, 6), round(180 - ang, 6)])
    best = None
    for flip in (False, True):
        for ang in angles:
            c, s_ = _m.cos(_m.radians(ang)), _m.sin(_m.radians(ang))

            def tf(p):
                x, y = p[0], (-p[1] if flip else p[1])
                return (c * x - s_ * y, s_ * x + c * y)
            tp = [tf(p) for p in pts]
            ob = _bbox(tp)
            dx, dy = rb[0] - ob[0], rb[1] - ob[1]
            tp = [(x + dx, y + dy) for x, y in tp]
            th = [(tf(h)[0] + dx, tf(h)[1] + dy, h[2]) for h in holes]
            ti = [(tf(q)[0] + dx, tf(q)[1] + dy) for lp in inner for q in lp]
            hh, used = 0, set()
            for x, y, d in th:
                for k, r in enumerate(ref_h):
                    if k not in used and abs(r["x"] - x) <= TOL and abs(r["y"] - y) <= TOL and abs(r["d"] - d) <= TOL:
                        used.add(k)
                        hh += 1
                        break
            ch = sum(1 for q in ref_pts if _on_outline(q, tp)) + sum(1 for q in tp if _on_outline(q, ref_pts))
            ih = sum(1 for q in ref_ik if any(abs(q[0] - x) <= TOL and abs(q[1] - y) <= TOL for x, y in ti))
            key = (hh + ch + ih, not flip, hh, ch)
            if best is None or key > best[0]:
                best = (key, ang, flip, hh, ch, ih)
    _, ang, flip, hh, ch, ih = best
    return {"transform": ("plate", round(ang, 2), flip), "mirror": False, "plate_flipped": flip,
            "holes_matched": hh, "holes_ref": len(ref_h), "holes_ours": len(holes),
            "contour_vertices_matched": ch + ih, "contour_vertices_ref": len(ref_pts) + len(pts) + len(ref_ik),
            "length_dev": None}


def expand_radii(pts, n=8):
    """DSTV contour points carry a radius in column 3. The exporters in the
    reference set write a rounded corner as: tangent point, corner (both tagged
    with r), tangent point. Replace such a corner by the actual arc so the
    comparison is geometric. pts: [(x, y, r, ...)], closed (first == last)."""
    if len(pts) < 4:
        return [p[:2] for p in pts]
    closed = pts[0][:2] == pts[-1][:2]
    P = pts[:-1] if closed else list(pts)
    out = []
    m = len(P)

    def rad(p):
        return abs(p[2]) if len(p) > 2 else 0.0

    area = sum(P[i - 1][0] * P[i][1] - P[i][0] * P[i - 1][1] for i in range(m))
    corner = []
    for i in range(m):
        a, c, b = P[i - 1], P[i], P[(i + 1) % m]
        r = rad(c)
        turn = (c[0] - a[0]) * (b[1] - c[1]) - (c[1] - a[1]) * (b[0] - c[0])   # 0 when a, c, b are collinear
        corner.append(r > 0 and abs(turn) > 1e-6 * r * r
                      and abs(_m.hypot(c[0] - a[0], c[1] - a[1]) - r) < 0.05
                      and abs(_m.hypot(c[0] - b[0], c[1] - b[1]) - r) < 0.05)
    for i in range(m):
        a, c, b = P[i - 1], P[i], P[(i + 1) % m]
        r = rad(c)
        if r > 0:
            if corner[i]:
                o = (a[0] + b[0] - c[0], a[1] + b[1] - c[1])      # arc centre
                a0 = _m.atan2(a[1] - o[1], a[0] - o[0])
                a1 = _m.atan2(b[1] - o[1], b[0] - o[0])
                d = (a1 - a0 + _m.pi) % (2 * _m.pi) - _m.pi
                for k in range(1, n):
                    t = a0 + d * k / n
                    out.append((o[0] + r * _m.cos(t), o[1] + r * _m.sin(t)))
                continue
        out.append(c[:2])
        # plain form: arc from this point to the next, radius |r|
        if r > 0 and not corner[(i + 1) % m]:
            chord = _m.hypot(b[0] - c[0], b[1] - c[1])
            if 0 < chord <= 2 * r + 1e-6:
                # the sign follows the material, not the traversal: r < 0 bulges into
                # the part (concave), r > 0 away from it. With a clockwise outline the
                # part lies to the right, and bulging right is a counter-clockwise arc.
                ccw = (c[2] < 0) == (area < 0)
                mx, my = (c[0] + b[0]) / 2, (c[1] + b[1]) / 2
                h = _m.sqrt(max(0.0, r * r - chord * chord / 4))
                ux, uy = (b[0] - c[0]) / chord, (b[1] - c[1]) / chord
                sgn = 1 if ccw else -1                      # centre to the left for CCW
                o = (mx - uy * h * sgn, my + ux * h * sgn)
                a0 = _m.atan2(c[1] - o[1], c[0] - o[0])
                a1 = _m.atan2(b[1] - o[1], b[0] - o[0])
                d = (a1 - a0) % (2 * _m.pi)
                if not ccw:
                    d -= 2 * _m.pi
                for k in range(1, n):
                    t = a0 + d * k / n
                    out.append((o[0] + r * _m.cos(t), o[1] + r * _m.sin(t)))
    return out + [out[0]] if closed else out


PAIR_TOL = 0.6     # mm, per section dimension, for pairing a reference with a solid


def _section_key(model):
    st = model["stock"]
    if st.get("code") == "B":
        return ("B", round(st["measured"].get("b", 0), 1))
    return (st.get("code"),)


def _model_dims(model):
    """Measured section as (h, b, tf, tw) in NC1 header terms; None where not measured."""
    st = model["stock"]
    d = st.get("measured") or {}
    code = st.get("code")
    if code == "L":
        legs = sorted([d.get("leg_a", 0), d.get("leg_b", 0)], reverse=True)
        return (legs[0], legs[1], d.get("t"), None)
    if code == "M":
        return (d.get("h"), d.get("b"), d.get("tf"), None)
    if code == "RO":
        return (d.get("h"), None, d.get("tf"), None)
    if code == "RU":
        return (d.get("h"), None, None, None)
    return (d.get("h"), d.get("b"), d.get("tf"), d.get("tw"))


def _ref_dims(ref):
    h = ref.header
    f = lambda k: float(h.get(k)) if h.get(k) not in (None, "") else None
    code = str(h.get("code"))
    if code == "L":
        legs = sorted([f("h") or 0, f("b") or 0], reverse=True)
        return (legs[0], legs[1], f("tf"), None)
    if code == "M":
        return (f("h"), f("b"), f("tf"), None)
    return (f("h"), f("b"), f("tf"), f("tw"))


def same_section(model, ref):
    a, b = _model_dims(model), _ref_dims(ref)
    orders = [a]
    if model["stock"].get("code") == "M":
        orders.append((a[1], a[0]) + tuple(a[2:]))
    for o in orders:
        if all(x is None or y is None or abs(x - y) <= PAIR_TOL for x, y in zip(o, b)) and \
                o[0] is not None and b[0] is not None:
            return True
    return False


def _ref_key(ref):
    h = ref.header
    code = str(h.get("code"))
    prof = str(h.get("profile"))
    if code == "B" and prof.upper().startswith("CHS"):
        return ("RO",)
    if code == "B":
        return ("B", round(float(h.get("b") or 0), 1))
    return (code,)


def _plate_box_key(thickness, pts):
    b = _bbox(pts)
    return (round(thickness, 1),) + tuple(sorted((round(b[2] - b[0], 1), round(b[3] - b[1], 1))))


def validate(models, nc_paths):
    by_key = {}
    plate_boxes = set()
    for m in models:
        if "stock" not in m:
            continue
        by_key.setdefault(_section_key(m), []).append(m)
        if m["stock"].get("code") == "B":
            for f in m["features"]:
                if f["type"] == "outerContour":
                    k = _plate_box_key(m["stock"]["measured"]["b"], f["points"])
                    plate_boxes.add(k)
                    plate_boxes.update([(k[0], round(k[1] + d1, 1), round(k[2] + d2, 1))
                                        for d1 in (-0.1, 0.1) for d2 in (-0.1, 0.1)])
    results = []
    for path in sorted(nc_paths):
        ref = nc1.read(path)
        key = _ref_key(ref)
        L = float(ref.header.get("length") or 0)
        if key[0] == "B":
            # plates: our frame and the exporter's may differ by an in-plane rotation, so
            # pair on thickness and hole count, then let compare_plate find the rotation
            nh = len(ref.holes())
            cands = [m for m in by_key.get(key, [])
                     if sum(1 for f in m["features"] if f["type"] == "hole") == nh]
        else:
            cands = [m for m in by_key.get(key, []) if abs(m["stock"]["length"] - L) <= TOL
                     and same_section(m, ref)]
        row = {"nc": os.path.basename(path), "profile": ref.header.get("profile"), "code": ref.header.get("code"),
               "length": L, "candidates": len(cands)}
        if key[0] == "RO":
            row["result"] = "not comparable: reference unrolls the tube to a plate"
            results.append(row)
            continue
        if not cands:
            row["result"] = "no STEP part with this section and length"
            results.append(row)
            continue
        scored = []
        for m in cands:
            c = compare_plate(m, ref) if key[0] == "B" else compare(m, ref)
            if c is None:
                continue
            score = (c["holes_matched"] + c["contour_vertices_matched"], not c["mirror"])
            scored.append((score, m, c))
        scored.sort(key=lambda s: s[0], reverse=True)
        if not scored:
            row["result"] = "no comparable STEP part"
            results.append(row)
            continue
        score, m, c = scored[0]
        row.update(c)
        row["solid"] = m["part"]["solidEntityId"]
        row["status"] = m["status"]
        row["attention"] = [a["message"] for a in m.get("attention", [])][:5]
        exact = (c["holes_matched"] == c["holes_ref"] == c["holes_ours"]
                 and c["contour_vertices_matched"] == c["contour_vertices_ref"])
        if key[0] == "B" and not exact:
            ak = [p[:2] for f, pts_ in ref.contours("AK") for p in pts_]
            if ak and _plate_box_key(float(ref.header.get("b") or 0), ak) not in plate_boxes:
                row["result"] = "no STEP part with this section and length"
                row["note"] = "no plate of this thickness and outline size in the STEP"
                results.append(row)
                continue
        holes_ok = c["holes_matched"] == c["holes_ref"] == c["holes_ours"]
        cont_ok = c["contour_vertices_matched"] == c["contour_vertices_ref"]
        if c["mirror"] and (holes_ok and cont_ok):
            row["result"] = "MIRRORED"
        else:
          row["result"] = "match" if holes_ok and cont_ok else (
            "holes differ" if not holes_ok and cont_ok else "contour differs" if holes_ok else "holes+contour differ")
        results.append(row)
    return results
