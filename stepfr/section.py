"""Frame and cross-section derivation.

Works from the solid alone:
  1. long axis  - the candidate direction (plane normal cross-products, cylinder
                  axes) with the most 'lateral' surface area, longest extent wins ties
  2. section    - slice the solid with planes normal to the long axis at several
                  stations; the most frequent slice is the nominal section, so
                  copes and end cuts near the ends don't distort it
  3. classify   - fit I / U / L / T / RHS / CHS / flat templates to the slice and
                  measure h, b, tf, tw, r

Nothing here guesses: when a template does not fit, the section is reported as
'unknown' and the caller flags the part Pending.
"""
import math
from collections import Counter

from . import vec as V

ANG_TOL = 1e-4          # rad-ish tolerance for parallel/perpendicular tests
LIN_TOL = 0.05          # mm


class Frame(object):
    """Right-handed part frame: ex along length, ey/ez across the section."""

    def __init__(self, origin, ex, ey, ez):
        self.origin, self.ex, self.ey, self.ez = origin, ex, ey, ez

    def to_local(self, p):
        d = V.sub(p, self.origin)
        return (V.dot(d, self.ex), V.dot(d, self.ey), V.dot(d, self.ez))

    def dir_local(self, d):
        return (V.dot(d, self.ex), V.dot(d, self.ey), V.dot(d, self.ez))


# ---------------------------------------------------------------------------
# long axis

def _dedupe_dirs(dirs, tol=1e-5):
    out = []
    for d in dirs:
        d = V.canonical_dir(V.unit(d))
        if V.norm(d) < 0.5:
            continue
        if not any(V.parallel(d, o, tol) for o in out):
            out.append(d)
    return out


def lateral_area(faces, d, tol=ANG_TOL):
    tot = 0.0
    for f in faces:
        if f.kind == "plane":
            if abs(V.dot(f.params["axis"], d)) < tol:
                tot += f.area
        elif f.kind == "cylinder":
            if V.parallel(f.params["axis"], d, tol):
                tot += f.area
    return tot


def extent(points, d):
    ts = [V.dot(p, d) for p in points]
    return min(ts), max(ts)


def long_axis(part):
    faces = part.faces
    total = sum(f.area for f in faces) or 1.0
    planes = sorted([f for f in faces if f.kind == "plane"], key=lambda f: -f.area)
    normals = _dedupe_dirs([f.params["axis"] for f in planes])[:12]
    cands = list(normals)
    cands += [f.params["axis"] for f in faces if f.kind == "cylinder"]
    for i in range(len(normals)):
        for j in range(i + 1, len(normals)):
            c = V.cross(normals[i], normals[j])
            if V.norm(c) > 1e-3:
                cands.append(c)
    cands = _dedupe_dirs(cands)
    pts = list(part.points())
    scored = []
    for d in cands:
        lat = lateral_area(faces, d) / total
        lo, hi = extent(pts, d)
        scored.append((lat, hi - lo, d))
    if not scored:
        return None, 0.0
    best_lat = max(s[0] for s in scored)
    # prismatic members: lateral faces dominate. Among the near-best, take the longest.
    good = [s for s in scored if s[0] >= best_lat - 0.05]
    lat, length, d = max(good, key=lambda s: (round(s[1], 3), s[0]))
    return d, lat


# ---------------------------------------------------------------------------
# slicing

def _crossings(poly, d, t):
    """Points where a closed polyline crosses the plane d.p = t."""
    out = []
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        ta, tb = V.dot(a, d) - t, V.dot(b, d) - t
        if (ta < 0) != (tb < 0):
            s = ta / (ta - tb)
            out.append(V.add(a, V.mul(V.sub(b, a), s)))
    return out


class Seg(object):
    """A lateral plane face cut by the section plane: a 2D segment."""
    __slots__ = ("face", "n", "c", "lo", "hi")

    def __init__(self, face, n, c, lo, hi):
        self.face, self.n, self.c, self.lo, self.hi = face, n, c, lo, hi

    @property
    def length(self):
        return self.hi - self.lo


class Arc(object):
    __slots__ = ("face", "center", "r", "convex")

    def __init__(self, face, center, r, convex):
        self.face, self.center, self.r, self.convex = face, center, r, convex


class Slice(object):
    def __init__(self, t, segs, arcs, pts, other):
        self.t, self.segs, self.arcs, self.pts, self.other = t, segs, arcs, pts, other

    def signature(self, q=0.1):
        segs = sorted((round(s.n[0], 3), round(s.n[1], 3), round(s.c / q), round(s.length / q)) for s in self.segs)
        arcs = sorted((round(a.r / q), a.convex) for a in self.arcs)
        return (tuple(segs), tuple(arcs), self.other)


def slice_at(part, frame, t):
    """Slice in frame coordinates (y, z) at x = t."""
    d = frame.ex
    t_world = t + V.dot(frame.origin, d)
    segs, arcs, pts = [], [], []
    other = 0
    for f in part.faces:
        cps = []
        for lp in f.loops:
            cps.extend(_crossings(lp.points, d, t_world))
        if not cps:
            continue
        loc = [frame.to_local(p)[1:] for p in cps]
        pts.extend(loc)
        if f.kind == "plane" and abs(V.dot(f.params["axis"], d)) < ANG_TOL:
            n3 = frame.dir_local(f.normal)
            n = (n3[1], n3[2])
            nl = math.hypot(*n)
            n = (n[0] / nl, n[1] / nl)
            tang = (-n[1], n[0])
            o = frame.to_local(f.params["origin"])[1:]
            c = n[0] * o[0] + n[1] * o[1]
            ss = [tang[0] * p[0] + tang[1] * p[1] for p in loc]
            segs.append(Seg(f, n, c, min(ss), max(ss)))
        elif f.kind == "cylinder" and V.parallel(f.params["axis"], d, ANG_TOL):
            o = frame.to_local(f.params["origin"])[1:]
            arcs.append(Arc(f, o, f.params["radius"], f.sense))
        else:
            other += 1
    return Slice(t, segs, arcs, pts, other)


def nominal_slice(part, frame, length, stations=(0.5, 0.3, 0.7, 0.2, 0.8, 0.4, 0.6, 0.1, 0.9)):
    """Most common slice signature among stations; ties -> nearest mid-length."""
    slices = []
    for s in stations:
        sl = slice_at(part, frame, s * length)
        if sl.pts:
            slices.append(sl)
    if not slices:
        return None
    cnt = Counter(sl.signature() for sl in slices)
    best = cnt.most_common(1)[0][0]
    for sl in slices:
        if sl.signature() == best:
            sl.agreement = cnt[best] / float(len(slices))
            return sl


# ---------------------------------------------------------------------------
# classification

class Section(object):
    def __init__(self, shape, dims, axes, notes=None, exact=True):
        self.shape = shape            # 'I','U','L','T','RHS','CHS','FLAT','ROUND','unknown'
        self.dims = dims              # dict h,b,tf,tw,r (mm)
        self.axes = axes              # (dir_h, dir_b) unit 2D vectors in frame (y,z): depth & width
        self.notes = notes or []
        self.exact = exact
        self.orient = {}              # template-specific orientation facts

    def __repr__(self):
        return "Section(%s %s)" % (self.shape, {k: round(v, 2) for k, v in self.dims.items()})


def _dir_families(segs):
    """Group segment normals into +/- families, weighted by length."""
    fam = []
    for s in segs:
        for f in fam:
            if abs(abs(f[0][0] * s.n[0] + f[0][1] * s.n[1]) - 1) < 1e-4:
                f[1] += s.length
                break
        else:
            fam.append([s.n, s.length])
    fam.sort(key=lambda f: -f[1])
    return fam


def _proj(p, a):
    return p[0] * a[0] + p[1] * a[1]


def classify(sl):
    if sl is None:
        return Section("unknown", {}, None, ["no section could be cut"], False)
    segs, arcs = sl.segs, sl.arcs
    if not segs and arcs:
        return _classify_round(sl)
    fam = _dir_families(segs)
    if not fam:
        return Section("unknown", {}, None, ["section has no planar faces"], False)
    a = fam[0][0]
    a = (abs(a[0]), a[1] if a[0] != 0 else abs(a[1]))
    if abs(a[0]) < 1e-9:
        a = (0.0, 1.0)
    b = (-a[1], a[0])
    oblique = [s for s in segs if min(abs(_proj(s.n, a)), abs(_proj(s.n, b))) > 1e-3]
    lo_a = min(_proj(p, a) for p in sl.pts)
    hi_a = max(_proj(p, a) for p in sl.pts)
    lo_b = min(_proj(p, b) for p in sl.pts)
    hi_b = max(_proj(p, b) for p in sl.pts)
    ext_a, ext_b = hi_a - lo_a, hi_b - lo_b

    def side(axis, sign, at, tol=0.05):
        """Total length of segments facing `sign*axis` lying at coordinate `at`."""
        out = []
        for s in segs:
            if _proj(s.n, axis) * sign > 1 - 1e-4 and abs(s.c * sign - at) < tol + 1e-9:
                out.append(s)
        return out

    def facing(axis, sign):
        return [s for s in segs if _proj(s.n, axis) * sign > 1 - 1e-4]

    # coverage of each extreme
    cov = {}
    for name, axis, lo, hi, other_ext in (("a", a, lo_a, hi_a, ext_b), ("b", b, lo_b, hi_b, ext_a)):
        cov[name + "+"] = sum(s.length for s in side(axis, +1, hi)) / other_ext
        cov[name + "-"] = sum(s.length for s in side(axis, -1, lo)) / other_ext

    concave = [r for r in arcs if not r.convex]
    convex = [r for r in arcs if r.convex]
    hollow = _is_hollow(sl, a, b, lo_a, hi_a, lo_b, hi_b)
    notes = []
    if oblique:
        notes.append("%d oblique section face(s) (tapered flange or bespoke)" % len(oblique))

    full = lambda x: x > 0.6
    small = lambda x: x < 0.45

    # --- hollow sections ----------------------------------------------------
    if hollow:
        t = _wall(segs)
        r_out = max([r.r for r in convex], default=0.0)
        h, w = (ext_a, ext_b) if ext_a >= ext_b else (ext_b, ext_a)
        axes = (a, b) if ext_a >= ext_b else (b, a)
        sec = Section("RHS", {"h": h, "b": w, "tf": t, "tw": t, "r": r_out}, axes, notes, not oblique)
        return sec

    # --- solid rectangle: flat / plate ---------------------------------------
    if len(segs) == 4 and not arcs and all(full(cov[k]) for k in cov):
        h, w = (ext_a, ext_b) if ext_a >= ext_b else (ext_b, ext_a)
        axes = (a, b) if ext_a >= ext_b else (b, a)
        return Section("FLAT", {"h": h, "b": w, "tf": w, "tw": w, "r": 0.0}, axes, notes, True)

    for (A, B, ca, cb, lA, hA, lB, hB) in ((a, b, "a", "b", lo_a, hi_a, lo_b, hi_b),
                                           (b, a, "b", "a", lo_b, hi_b, lo_a, hi_a)):
        eA, eB = hA - lA, hB - lB
        # I: both A-extremes full (flanges), both B-extremes small (flange tips)
        if full(cov[ca + "+"]) and full(cov[ca + "-"]) and small(cov[cb + "+"]) and small(cov[cb + "-"]):
            tf1 = _thick_from(segs, A, +1, hA)
            tf2 = _thick_from(segs, A, -1, lA)
            webs_p = [s for s in facing(B, +1) if s.c < hB - 0.5]
            webs_m = [s for s in facing(B, -1) if abs(-s.c - lB) > 0.5]
            tw = _pair_gap(webs_p, webs_m)
            if tf1 and tf2 and tw:
                r = _median([x.r for x in concave])
                sec = Section("I", {"h": eA, "b": eB, "tf": (tf1 + tf2) / 2, "tw": tw, "r": r},
                              (A, B), notes, not oblique and abs(tf1 - tf2) < 0.05)
                if abs(tf1 - tf2) > 0.05:
                    sec.notes.append("unequal flanges %.2f / %.2f" % (tf1, tf2))
                return sec
        # U: both A-extremes full (flange outsides); one B-extreme full (web back), other small (toes)
        for sgn in (+1, -1):
            back = cb + ("+" if sgn > 0 else "-")
            toes = cb + ("-" if sgn > 0 else "+")
            if full(cov[ca + "+"]) and full(cov[ca + "-"]) and full(cov[back]) and small(cov[toes]):
                back_at = hB if sgn > 0 else lB
                tw = _thick_from(segs, B, sgn, back_at)
                tf1 = _thick_from(segs, A, +1, hA)
                tf2 = _thick_from(segs, A, -1, lA)
                if tw and tf1 and tf2:
                    r = _median([x.r for x in concave])
                    sec = Section("U", {"h": eA, "b": eB, "tf": (tf1 + tf2) / 2, "tw": tw, "r": r},
                                  (A, B), notes, not oblique)
                    sec.orient["web_side"] = sgn      # web back faces +B (1) or -B (-1)
                    return sec
        # T: one A-extreme full (flange top), other A-extreme small (stem toe); both B small
        for sgn in (+1, -1):
            top = ca + ("+" if sgn > 0 else "-")
            toe = ca + ("-" if sgn > 0 else "+")
            if full(cov[top]) and small(cov[toe]) and small(cov[cb + "+"]) and small(cov[cb + "-"]):
                tf = _thick_from(segs, A, sgn, hA if sgn > 0 else lA)
                webs_p = [s for s in facing(B, +1) if abs(s.c - hB) > 0.5]
                webs_m = [s for s in facing(B, -1) if abs(-s.c - lB) > 0.5]
                tw = _pair_gap(webs_p, webs_m)
                if tf and tw:
                    r = _median([x.r for x in concave])
                    sec = Section("T", {"h": eA, "b": eB, "tf": tf, "tw": tw, "r": r}, (A, B), notes, not oblique)
                    sec.orient["flange_side"] = sgn
                    return sec
    # L: one a-extreme full and one b-extreme full, opposite extremes small
    for sa in (+1, -1):
        for sb in (+1, -1):
            ka = "a" + ("+" if sa > 0 else "-")
            kb = "b" + ("+" if sb > 0 else "-")
            oa = "a" + ("-" if sa > 0 else "+")
            ob = "b" + ("-" if sb > 0 else "+")
            if full(cov[ka]) and full(cov[kb]) and small(cov[oa]) and small(cov[ob]):
                ta = _thick_from(segs, a, sa, hi_a if sa > 0 else lo_a)
                tb = _thick_from(segs, b, sb, hi_b if sb > 0 else lo_b)
                if ta and tb:
                    r = _median([x.r for x in concave])
                    # leg along b has its back facing a (ka), so its length is ext_b
                    sec = Section("L", {"leg_a": ext_a, "leg_b": ext_b, "t": (ta + tb) / 2, "r": r},
                                  (a, b), notes, not oblique and abs(ta - tb) < 0.05)
                    sec.orient["heel"] = (sa, sb)
                    sec.orient["ext"] = (lo_a, hi_a, lo_b, hi_b)
                    if abs(ta - tb) > 0.05:
                        sec.notes.append("unequal leg thickness %.2f / %.2f" % (ta, tb))
                    return sec
    return Section("unknown", {"ext_a": ext_a, "ext_b": ext_b}, (a, b),
                   notes + ["no section template fits (coverage %s)" %
                            {k: round(v, 2) for k, v in cov.items()}], False)


def _classify_round(sl):
    convex = [r for r in sl.arcs if r.convex]
    concave = [r for r in sl.arcs if not r.convex]
    if not convex:
        return Section("unknown", {}, None, ["only concave arcs in section"], False)
    ro = max(r.r for r in convex)
    if concave:
        ri = max(r.r for r in concave)
        return Section("CHS", {"h": 2 * ro, "b": 2 * ro, "tf": ro - ri, "tw": ro - ri, "r": 0.0},
                       ((1.0, 0.0), (0.0, 1.0)), [], True)
    return Section("ROUND", {"h": 2 * ro, "b": 2 * ro, "tf": 0.0, "tw": 0.0, "r": ro},
                   ((1.0, 0.0), (0.0, 1.0)), [], True)


def _thick_from(segs, axis, sign, at, tol=0.05):
    """Distance from the extreme face (normal sign*axis at `at`) to the nearest
    face facing the other way that overlaps it - i.e. the plate thickness there."""
    outer = [s for s in segs if _proj(s.n, axis) * sign > 1 - 1e-4 and abs(s.c * sign - at) < tol]
    inner = [s for s in segs if _proj(s.n, axis) * sign < -1 + 1e-4]
    best = None
    for o in outer:
        for i in inner:
            # inner face position along axis: c_i = n_i . p = -sign*(axis.p)
            pos_i = -i.c * sign
            gap = abs(at - pos_i)
            if (at - pos_i) * sign <= 0.01:
                continue
            if best is None or gap < best:
                best = gap
    return best


def _pair_gap(pos_facing, neg_facing):
    """Smallest positive gap between a +B-facing face and a -B-facing face behind it."""
    best = None
    for p in pos_facing:
        for m in neg_facing:
            gap = p.c - (-m.c)
            if gap > 0.05 and (best is None or gap < best):
                best = gap
    return best


def _wall(segs):
    best = None
    for s1 in segs:
        for s2 in segs:
            if s1.n[0] * s2.n[0] + s1.n[1] * s2.n[1] < -1 + 1e-4:
                gap = s1.c + s2.c
                if gap > 0.05 and (best is None or gap < best):
                    best = gap
    return best or 0.0


def _is_hollow(sl, a, b, lo_a, hi_a, lo_b, hi_b):
    """Tube test: faces whose outward normal points at the section centre and whose
    span straddles the centre line, in all four directions (+a,-a,+b,-b)."""
    ca = (lo_a + hi_a) / 2
    cb = (lo_b + hi_b) / 2
    cx, cy = ca * a[0] + cb * b[0], ca * a[1] + cb * b[1]
    dirs = set()
    for s in sl.segs:
        tang = (-s.n[1], s.n[0])
        mid = (s.lo + s.hi) / 2
        px = s.n[0] * s.c + tang[0] * mid
        py = s.n[1] * s.c + tang[1] * mid
        if s.n[0] * (cx - px) + s.n[1] * (cy - py) > 0.5:
            ctan = cx * tang[0] + cy * tang[1]
            if s.lo < ctan < s.hi:
                dirs.add((round(s.n[0], 2), round(s.n[1], 2)))
    if len(dirs) >= 4:
        return True
    # round-cornered tube with only concave inner arcs and no inner flats is caught by CHS path
    return False


def _median(xs):
    xs = sorted(xs)
    if not xs:
        return 0.0
    return xs[len(xs) // 2]


# ---------------------------------------------------------------------------
# top level

def _is_plate_like(sec):
    """A flat, or a slice that is two full parallel faces with ragged/oblique edges."""
    if sec.shape == "FLAT":
        return True
    if sec.shape == "unknown" and "ext_a" in sec.dims:
        ea, eb = sec.dims["ext_a"], sec.dims["ext_b"]
        return min(ea, eb) < 0.34 * max(ea, eb) and any("a+" in n or "b+" in n for n in sec.notes) and \
            _two_full_faces(sec)
    return False


def _two_full_faces(sec):
    for n in sec.notes:
        if n.startswith("no section template fits"):
            cov = eval(n[n.index("{"):n.rindex("}") + 1])
            return (cov["a+"] > 0.9 and cov["a-"] > 0.9) or (cov["b+"] > 0.9 and cov["b-"] > 0.9)
    return False


def plate_frame(part):
    """Plate frame: ez = thickness normal (largest plane face), ex/ey from the
    minimum-area rectangle of the outline over the directions of its straight edges.
    Returns (ex, ey, ez)."""
    planes = [f for f in part.faces if f.kind == "plane"]
    big = max(planes, key=lambda f: f.area)
    n = V.canonical_dir(big.params["axis"])
    pts = list(part.points())
    cands = []
    for lp in big.loops:
        if not lp.outer:
            continue
        for e in lp.edges:
            if e.kind == "line":
                d = V.sub(e.points[-1], e.points[0])
                L = V.norm(d)
                if L > 1e-6:
                    d = V.unit(V.sub(d, V.mul(n, V.dot(d, n))))
                    cands.append((d, L))
    if not cands:
        cands = [(V.any_perp(n), 1.0)]
    best = None
    for d, L in cands:
        w = V.cross(n, d)
        a0, a1 = extent(pts, d)
        b0, b1 = extent(pts, w)
        area = (a1 - a0) * (b1 - b0)
        key = (round(area, 1), -L)
        if best is None or key < best[0]:
            best = (key, d, w, a1 - a0, b1 - b0)
    _, d, w, ea, eb = best
    if eb > ea + 1e-6:
        d, w = w, V.mul(d, -1.0)
    ex = V.canonical_dir(d)
    ez = n
    ey = V.cross(ez, ex)
    return ex, ey, ez


def derive_frame(part):
    """Returns (frame, length, slice, section, info) or raises ValueError.

    The frame origin is the low corner of the part's box in that frame, so local
    coordinates run x: 0..length, y: 0..depth (h), z: 0..width (b)."""
    d, lat = long_axis(part)
    if d is None:
        raise ValueError("no planar or cylindrical faces to derive an axis from")
    pts = list(part.points())
    lo, hi = extent(pts, d)
    length = hi - lo
    ey0 = V.any_perp(d)
    ez0 = V.cross(d, ey0)
    frame = Frame(V.mul(d, lo), d, ey0, ez0)
    sl = nominal_slice(part, frame, length)
    sec = classify(sl)
    info = {"lateral_fraction": lat, "slice_agreement": getattr(sl, "agreement", 0.0) if sl else 0.0}
    if _is_plate_like(sec):
        ex, ey, ez = plate_frame(part)
        thick = min(sec.dims.get("b", 9e9), sec.dims.get("ext_a", 9e9), sec.dims.get("ext_b", 9e9)) \
            if sec.shape != "FLAT" else sec.dims["b"]
        ez_lo, ez_hi = extent(pts, ez)
        thick = ez_hi - ez_lo
        x0, x1 = extent(pts, ex)
        y0, y1 = extent(pts, ey)
        frame = Frame(V.add(V.add(V.mul(ex, x0), V.mul(ey, y0)), V.mul(ez, ez_lo)), ex, ey, ez)
        sec = Section("PLATE", {"h": y1 - y0, "b": thick, "tf": thick, "tw": thick, "r": 0.0},
                      ((1.0, 0.0), (0.0, 1.0)), sec.notes if sec.shape != "unknown" else [], True)
        info["plate"] = True
        return frame, x1 - x0, sl, sec, info
    if sec.axes is not None:
        ah, ab = sec.axes
        ey = V.unit(V.add(V.mul(ey0, ah[0]), V.mul(ez0, ah[1])))     # depth direction
        ez = V.cross(d, ey)
        if sec.shape == "L":
            # DSTV measures angle legs from the heel: point ey/ez away from the heel.
            sa, sb = sec.orient["heel"]
            if sa > 0:
                ey = V.mul(ey, -1.0)
            if sb > 0:
                ez = V.mul(ez, -1.0)
            sec.orient["heel"] = (-1, -1)
            # Handedness: DSTV has x to the right, the v leg up and the u leg running
            # towards the viewer, i.e. cross(x, v_dir) = +u_dir (calibrated against unequal
            # angles in the reference NC1 - equal angles cannot tell the two apart). The v leg is the
            # longer one (views_for: leg_b >= leg_a -> the leg extending along Z is v).
            if sec.dims["leg_b"] >= sec.dims["leg_a"]:
                v_dir, u_dir = ez, ey
            else:
                v_dir, u_dir = ey, ez
            if V.dot(V.cross(d, v_dir), u_dir) < 0:
                d = V.mul(d, -1.0)
                lo, hi = -hi, -lo
        y0, _ = extent(pts, ey)
        z0, _ = extent(pts, ez)
        frame = Frame(V.add(V.add(V.mul(d, lo), V.mul(ey, y0)), V.mul(ez, z0)), d, ey, ez)
    return frame, length, sl, sec, info
