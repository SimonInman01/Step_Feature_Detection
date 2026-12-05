"""B-rep extraction: STEP entities -> parts made of faces, loops and sampled edges.

Everything leaving this module is in millimetres and radians, whatever units the
file declares. Each solid is reported in its own representation coordinates;
assembly placements are not applied, because all later reasoning is done in a
frame derived from the solid itself.
"""
import math

from . import vec as V
from .p21 import Ref, Typed

ARC_SEGMENTS_PER_RAD = 8.0 / math.pi * 2   # ~16 points per full circle half
BSPLINE_SAMPLES = 16


class UnitError(Exception):
    pass


class Loop(object):
    __slots__ = ("outer", "points", "edges")

    def __init__(self, outer, points, edges):
        self.outer = outer        # True for FACE_OUTER_BOUND (or the only bound)
        self.points = points      # sampled closed polyline, mm, no repeated end point
        self.edges = edges        # list of Edge in loop order


class Edge(object):
    __slots__ = ("id", "kind", "points", "params")

    def __init__(self, id_, kind, points, params=None):
        self.id = id_
        self.kind = kind          # 'line', 'circle', 'ellipse', 'bspline', 'other'
        self.points = points      # sampled in traversal order
        self.params = params or {}


class Face(object):
    __slots__ = ("id", "kind", "params", "sense", "loops", "_area", "_bbox")

    def __init__(self, id_, kind, params, sense, loops):
        self.id = id_
        self.kind = kind          # 'plane','cylinder','cone','torus','sphere','bspline','other'
        self.params = params
        self.sense = sense        # ADVANCED_FACE same_sense
        self.loops = loops
        self._area = None
        self._bbox = None

    # --- convenience -------------------------------------------------------
    @property
    def normal(self):
        """Outward unit normal of a plane face."""
        n = self.params["axis"]
        return n if self.sense else V.mul(n, -1.0)

    @property
    def origin(self):
        return self.params["origin"]

    @property
    def axis(self):
        return self.params["axis"]

    @property
    def radius(self):
        return self.params.get("radius")

    def points(self):
        for lp in self.loops:
            for p in lp.points:
                yield p

    @property
    def area(self):
        if self._area is None:
            self._area = _face_area(self)
        return self._area

    def __repr__(self):
        return "Face#%d(%s)" % (self.id, self.kind)


class Part(object):
    def __init__(self, solid_id, name, product, faces, unit_name, scale, void_shells=0):
        self.solid_id = solid_id
        self.name = name
        self.product = product          # PRODUCT id/name info dict
        self.faces = faces
        self.unit_name = unit_name
        self.scale = scale              # file units -> mm
        self.void_shells = void_shells
        self.instances = 1

    def points(self):
        for f in self.faces:
            for p in f.points():
                yield p

    def __repr__(self):
        return "Part(#%d %r, %d faces)" % (self.solid_id, self.name, len(self.faces))


# ---------------------------------------------------------------------------
# units

def _unit_of(step, uref):
    """Return (name, factor_to_mm_or_rad, kind) for a NAMED_UNIT reference."""
    e = step[uref]
    kind = "length" if e.has("LENGTH_UNIT") else "angle" if e.has("PLANE_ANGLE_UNIT") else "other"
    # CONVERSION_BASED_UNIT must win over a co-present SI_UNIT (INCH files carry both)
    cbu = e.part("CONVERSION_BASED_UNIT")
    if cbu is not None:
        name = cbu[0]
        mwu = step[cbu[1]]
        args = mwu.part("MEASURE_WITH_UNIT") or mwu.part("LENGTH_MEASURE_WITH_UNIT") \
            or mwu.part("PLANE_ANGLE_MEASURE_WITH_UNIT") or mwu.args
        val = args[0]
        if isinstance(val, Typed):
            val = val.args[0]
        _, base, _ = _unit_of(step, args[1])
        return name, float(val) * base, kind
    si = e.part("SI_UNIT")
    if si is not None:
        prefix, name = si[0], si[1]
        pf = {None: 1.0, "MILLI": 1e-3, "CENTI": 1e-2, "DECI": 1e-1, "KILO": 1e3, "MICRO": 1e-6}.get(
            str(prefix) if prefix else None, 1.0)
        if str(name) == "METRE":
            return ("MILLIMETRE" if pf == 1e-3 else "METRE*%g" % pf), pf * 1000.0, kind
        if str(name) == "RADIAN":
            return "RADIAN", pf, kind
        return str(name), pf, kind
    raise UnitError("unrecognised unit entity %r" % e)


def context_units(step, ctx_ref):
    """(length_name, mm_per_unit, rad_per_angle_unit) for a representation context."""
    ctx = step[ctx_ref]
    guac = ctx.part("GLOBAL_UNIT_ASSIGNED_CONTEXT")
    length = ("MILLIMETRE", 1.0)
    angle = 1.0
    if guac:
        for u in guac[0]:
            name, f, kind = _unit_of(step, u)
            if kind == "length":
                length = (name, f)
            elif kind == "angle":
                angle = f
    return length[0], length[1], angle


# ---------------------------------------------------------------------------
# geometry

def _point(step, ref, s):
    c = step[ref].args[1]
    c = list(c) + [0.0] * (3 - len(c))
    return (c[0] * s, c[1] * s, c[2] * s)


def _dir(step, ref):
    if ref is None:
        return None
    return V.unit(tuple(list(step[ref].args[1]) + [0.0] * (3 - len(step[ref].args[1]))))


def _placement(step, ref, s):
    a = step[ref].args
    origin = _point(step, a[1], s)
    z = _dir(step, a[2]) if len(a) > 2 and a[2] is not None else (0.0, 0.0, 1.0)
    x = _dir(step, a[3]) if len(a) > 3 and a[3] is not None else None
    if x is None or V.norm(V.cross(z, x)) < 1e-9:
        x = V.any_perp(z)
    else:  # orthogonalise
        x = V.unit(V.sub(x, V.mul(z, V.dot(x, z))))
    y = V.cross(z, x)
    return origin, x, y, z


def _surface(step, ref, s, ang):
    e = step[ref]
    t = e.type
    if t == "PLANE":
        o, x, y, z = _placement(step, e.args[1], s)
        return "plane", {"origin": o, "axis": z, "x": x, "y": y}
    if t == "CYLINDRICAL_SURFACE":
        o, x, y, z = _placement(step, e.args[1], s)
        return "cylinder", {"origin": o, "axis": z, "x": x, "y": y, "radius": float(e.args[2]) * s}
    if t == "CONICAL_SURFACE":
        o, x, y, z = _placement(step, e.args[1], s)
        return "cone", {"origin": o, "axis": z, "x": x, "y": y, "radius": float(e.args[2]) * s,
                        "semi_angle": float(e.args[3]) * ang}
    if t == "TOROIDAL_SURFACE":
        o, x, y, z = _placement(step, e.args[1], s)
        return "torus", {"origin": o, "axis": z, "x": x, "y": y,
                         "major": float(e.args[2]) * s, "minor": float(e.args[3]) * s}
    if t == "SPHERICAL_SURFACE":
        o, x, y, z = _placement(step, e.args[1], s)
        return "sphere", {"origin": o, "axis": z, "radius": float(e.args[2]) * s}
    if "B_SPLINE_SURFACE" in t:
        return "bspline", {}
    return "other", {"type": t}


def _circle_frame(step, e, s):
    o, x, y, z = _placement(step, e.args[1], s)
    return o, x, y, z


def _angle_on(o, x, y, p):
    d = V.sub(p, o)
    return math.atan2(V.dot(d, y), V.dot(d, x))


def _sample_arc(o, x, y, r1, r2, a0, a1, n):
    pts = []
    for i in range(n + 1):
        t = a0 + (a1 - a0) * i / n
        pts.append(V.add(o, V.add(V.mul(x, r1 * math.cos(t)), V.mul(y, r2 * math.sin(t)))))
    return pts


def _bspline_points(step, e, s):
    """Evaluate a B_SPLINE_CURVE_WITH_KNOTS (optionally rational) at a few parameters."""
    bs = e.part("B_SPLINE_CURVE") or e.args
    if e.type == "B_SPLINE_CURVE_WITH_KNOTS":
        a = e.args
        degree, cps, mults, knots = a[1], a[2], a[6], a[7]
        weights = None
    else:
        # complex instance: the name lives in REPRESENTATION_ITEM, so B_SPLINE_CURVE's
        # own attributes start at degree
        degree, cps = bs[0], bs[1]
        k = e.part("B_SPLINE_CURVE_WITH_KNOTS")
        if k is None:
            return [_point(step, c, s) for c in cps]
        mults, knots = k[0], k[1]
        r = e.part("RATIONAL_B_SPLINE_CURVE")
        weights = [float(w) for w in r[0]] if r else None
    P = [_point(step, c, s) for c in cps]
    U = []
    for m, k in zip(mults, knots):
        U.extend([float(k)] * int(m))
    p = int(degree)
    if len(U) != len(P) + p + 1:
        return P
    u0, u1 = U[p], U[len(U) - p - 1]
    out = []
    for i in range(BSPLINE_SAMPLES + 1):
        u = u0 + (u1 - u0) * i / BSPLINE_SAMPLES
        out.append(_deboor(p, U, P, weights, u))
    return out


def _deboor(p, U, P, W, u):
    n = len(P) - 1
    # find span
    if u >= U[n + 1]:
        k = n
    else:
        k = p
        while k < n and not (U[k] <= u < U[k + 1]):
            k += 1
    if W:
        d = [(P[j][0] * W[j], P[j][1] * W[j], P[j][2] * W[j], W[j]) for j in range(k - p, k + 1)]
    else:
        d = [(P[j][0], P[j][1], P[j][2], 1.0) for j in range(k - p, k + 1)]
    for r in range(1, p + 1):
        for j in range(p, r - 1, -1):
            i = j + k - p
            den = U[i + 1 + p - r] - U[i]
            a = 0.0 if den == 0 else (u - U[i]) / den
            d[j] = tuple((1 - a) * d[j - 1][c] + a * d[j][c] for c in range(4))
    w = d[p][3] or 1.0
    return (d[p][0] / w, d[p][1] / w, d[p][2] / w)


def _curve_basis(step, ref):
    """Unwrap SURFACE_CURVE / SEAM_CURVE / TRIMMED_CURVE to the 3D basis curve entity."""
    e = step[ref]
    for _ in range(5):
        t = e.type
        if t in ("SURFACE_CURVE", "SEAM_CURVE", "INTERSECTION_CURVE"):
            e = step[e.args[1]]
        elif t == "TRIMMED_CURVE":
            e = step[e.args[1]]
        else:
            break
    return e


def _edge(step, ref, s, cache):
    """Sample an EDGE_CURVE from its start vertex to its end vertex."""
    hit = cache.get(ref)
    if hit is not None:
        return hit
    ec = step[ref]
    a = ec.args
    v1 = _point(step, step[a[1]].args[1], s)
    v2 = _point(step, step[a[2]].args[1], s)
    same = str(a[4]) == "T"
    c = _curve_basis(step, a[3])
    t = c.type
    params = {}
    if t == "LINE":
        kind, pts = "line", [v1, v2]
    elif t in ("CIRCLE", "ELLIPSE"):
        o, x, y, z = _circle_frame(step, c, s)
        if t == "CIRCLE":
            r1 = r2 = float(c.args[2]) * s
        else:
            r1, r2 = float(c.args[2]) * s, float(c.args[3]) * s
        a1 = _angle_on(o, x, y, v1)
        a2 = _angle_on(o, x, y, v2)
        closed = V.norm(V.sub(v1, v2)) < 1e-6
        if same:
            if closed:
                a2 = a1 + 2 * math.pi
            while a2 <= a1 + 1e-12:
                a2 += 2 * math.pi
        else:
            if closed:
                a2 = a1 - 2 * math.pi
            while a2 >= a1 - 1e-12:
                a2 -= 2 * math.pi
        n = max(2, int(abs(a2 - a1) * 16 / (2 * math.pi)) + 1)
        pts = _sample_arc(o, x, y, r1, r2, a1, a2, n)
        pts[0], pts[-1] = v1, v2
        kind = "circle" if t == "CIRCLE" else "ellipse"
        params = {"center": o, "axis": z, "radius": r1, "sweep": abs(a2 - a1)}
    elif "B_SPLINE_CURVE" in t:
        pts = _bspline_points(step, c, s)
        if V.norm(V.sub(pts[0], v1)) > V.norm(V.sub(pts[-1], v1)):
            pts.reverse()
        pts[0], pts[-1] = v1, v2
        kind = "bspline"
    else:
        kind, pts = "other", [v1, v2]
    edge = Edge(int(ref), kind, pts, params)
    cache[ref] = edge
    return edge


def _face(step, ref, s, ang, ecache):
    e = step[ref]
    if e.type not in ("ADVANCED_FACE", "FACE_SURFACE"):
        if e.type == "ORIENTED_FACE":
            f = _face(step, e.args[2], s, ang, ecache)
            f.sense = not f.sense if str(e.args[3]) == "F" else f.sense
            return f
        raise ValueError("unsupported face type %s" % e.type)
    bounds, surf, same = e.args[1], e.args[2], str(e.args[3]) == "T"
    kind, params = _surface(step, surf, s, ang)
    loops = []
    for b in bounds:
        fb = step[b]
        outer = fb.type == "FACE_OUTER_BOUND"
        orient = str(fb.args[2]) == "T"
        lp = step[fb.args[1]]
        if lp.type == "VERTEX_LOOP":
            p = _point(step, step[lp.args[1]].args[1], s)
            loops.append(Loop(outer, [p], []))
            continue
        if lp.type == "POLY_LOOP":
            pts = [_point(step, r, s) for r in lp.args[1]]
            loops.append(Loop(outer, pts if orient else pts[::-1], []))
            continue
        edges, pts = [], []
        for oe_ref in lp.args[1]:
            oe = step[oe_ref]
            ed = _edge(step, oe.args[3], s, ecache)
            fwd = str(oe.args[4]) == "T"
            ep = ed.points if fwd else ed.points[::-1]
            edges.append(Edge(ed.id, ed.kind, ep, ed.params))
            pts.extend(ep[:-1])
        if not orient:
            pts.reverse()
            edges.reverse()
        loops.append(Loop(outer, pts, edges))
    if loops and not any(l.outer for l in loops):
        # files that use FACE_BOUND for every loop: the loop with the largest area is outer
        if len(loops) == 1:
            loops[0].outer = True
        else:
            big = max(loops, key=lambda l: V.norm(V.polygon_area_normal(l.points)) if len(l.points) > 2 else 0)
            big.outer = True
    return Face(int(ref), kind, params, same, loops)


def _face_area(f):
    if f.kind == "plane":
        n = f.params["axis"]
        tot = 0.0
        for lp in f.loops:
            if len(lp.points) < 3:
                continue
            a = abs(V.dot(V.polygon_area_normal(lp.points), n))
            tot += a if lp.outer else -a
        return max(tot, 0.0)
    if f.kind in ("cylinder", "cone"):
        ax, o, r = f.params["axis"], f.params["origin"], f.params["radius"]
        ts = [V.dot(V.sub(p, o), ax) for p in f.points()]
        if not ts:
            return 0.0
        h = max(ts) - min(ts)
        x, y = f.params["x"], f.params["y"]
        angs = sorted(math.atan2(V.dot(V.sub(p, o), y), V.dot(V.sub(p, o), x)) for p in f.points())
        gap = max([angs[i + 1] - angs[i] for i in range(len(angs) - 1)] + [angs[0] + 2 * math.pi - angs[-1]])
        return r * (2 * math.pi - gap) * h
    # rough: bounding extent product
    pts = list(f.points())
    if len(pts) < 3:
        return 0.0
    return V.norm(V.polygon_area_normal(pts))


# ---------------------------------------------------------------------------
# product structure

def _product_of_rep(step):
    """Map representation id -> product dict, following SDR and rep relationships."""
    rep_prod = {}
    for sdr in step.of_type("SHAPE_DEFINITION_REPRESENTATION"):
        try:
            pds = step[sdr.args[0]]
            pd = step[pds.args[2]]
            if pd.type not in ("PRODUCT_DEFINITION", "PRODUCT_DEFINITION_WITH_ASSOCIATED_DOCUMENTS"):
                continue
            pdf = step[pd.args[2]]
            prod = step[pdf.args[2]]
            rep_prod[int(sdr.args[1])] = {"id": prod.args[0], "name": prod.args[1],
                                          "description": prod.args[2], "pd": int(pd.id)}
        except Exception:
            continue
    # SHAPE_REPRESENTATION_RELATIONSHIP without transformation links a shape rep to its brep rep
    for rid in step.ids_of("SHAPE_REPRESENTATION_RELATIONSHIP"):
        e = step[rid]
        if e.has("REPRESENTATION_RELATIONSHIP_WITH_TRANSFORMATION"):
            continue
        a = e.part("SHAPE_REPRESENTATION_RELATIONSHIP") or e.part("REPRESENTATION_RELATIONSHIP")
        if not a:
            continue
        r1, r2 = int(a[2]), int(a[3])
        if r1 in rep_prod and r2 not in rep_prod:
            rep_prod[r2] = rep_prod[r1]
        elif r2 in rep_prod and r1 not in rep_prod:
            rep_prod[r1] = rep_prod[r2]
    return rep_prod


def _instance_counts(step):
    """PRODUCT_DEFINITION id -> number of times it is used in the assembly tree (flattened)."""
    children = {}
    parents = set()
    for e in step.of_type("NEXT_ASSEMBLY_USAGE_OCCURRENCE"):
        children.setdefault(int(e.args[3]), []).append(int(e.args[4]))
        parents.add(int(e.args[4]))
    roots = [p for p in children if p not in parents]
    counts = {}

    def walk(pd, mult, depth=0):
        if depth > 50:
            return
        for c in children.get(pd, []):
            counts[c] = counts.get(c, 0) + mult
            walk(c, mult, depth + 1)
    for r in roots:
        counts[r] = counts.get(r, 0) + 1
        walk(r, 1)
    return counts


SOLID_TYPES = ("MANIFOLD_SOLID_BREP", "BREP_WITH_VOIDS", "FACETED_BREP")


def parts(step, include_surface_models=True):
    """Yield one Part per solid in the file."""
    rep_prod = _product_of_rep(step)
    counts = _instance_counts(step)
    solid_rep = {}
    for t in ("ADVANCED_BREP_SHAPE_REPRESENTATION", "FACETED_BREP_SHAPE_REPRESENTATION",
              "SHAPE_REPRESENTATION", "MANIFOLD_SURFACE_SHAPE_REPRESENTATION"):
        for rid in step.ids_of(t):
            e = step[rid]
            a = e.part(t) or e.args
            for item in a[1]:
                solid_rep.setdefault(int(item), (rid, a[2]))
    ids = []
    for t in SOLID_TYPES:
        ids.extend(step.ids_of(t))
    if include_surface_models:
        ids.extend(step.ids_of("SHELL_BASED_SURFACE_MODEL"))
    for sid in sorted(set(ids)):
        e = step[sid]
        rep = solid_rep.get(sid)
        if rep is None:
            # solid not in any representation (rare) - fall back to first context in the file
            ctx = None
            for t in ("GEOMETRIC_REPRESENTATION_CONTEXT",):
                for cid in step.ids_of(t):
                    ctx = cid
                    break
            rep = (None, ctx)
        unit_name, scale, ang = context_units(step, rep[1]) if rep[1] is not None else ("MILLIMETRE", 1.0, 1.0)
        shells = []
        voids = 0
        if e.type in ("MANIFOLD_SOLID_BREP", "FACETED_BREP"):
            shells = [e.args[1]]
        elif e.type == "BREP_WITH_VOIDS":
            shells = [e.args[1]] + list(e.args[2])
            voids = len(e.args[2])
        elif e.type == "SHELL_BASED_SURFACE_MODEL":
            shells = list(e.args[1])
        ecache = {}
        faces = []
        broken = []
        for sh in shells:
            she = step[sh]
            if she.type == "ORIENTED_CLOSED_SHELL":
                she = step[she.args[2]]
            for fr in she.args[1]:
                try:
                    faces.append(_face(step, fr, scale, ang, ecache))
                except Exception as ex:      # keep going: the face is reported, not dropped
                    broken.append((int(fr), repr(ex)[:120]))
        prod = rep_prod.get(rep[0]) if rep[0] is not None else None
        name = (prod or {}).get("name") or e.args[0] or ("solid#%d" % sid)
        p = Part(sid, name, prod, faces, unit_name, scale, voids)
        p.broken_faces = broken
        if prod and prod.get("pd") in counts:
            p.instances = counts[prod["pd"]]
        p.kind = e.type
        yield p
