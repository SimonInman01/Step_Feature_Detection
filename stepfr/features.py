"""Feature recognition in the part frame, projected onto DSTV faces (views).

Each recogniser is small and named (`evidence.recogniser`) so the logic can be
followed later. Every face of the solid must be explained by the stock, a
recognised feature, or a contour; anything left over is reported as residue and
the part is flagged Pending / Needs Attention.
"""
import math

from . import vec as V

EPS = 0.05


class View(object):
    """A DSTV face: which local axis it looks along and how local (X,Y,Z) maps to (x,y)."""

    def __init__(self, name, normal_axis, y_axis, region, y_flip=False, y_size=0.0, through=None):
        self.name = name                # 'v','o','u','h'
        self.normal_axis = normal_axis  # 1 (Y) or 2 (Z): the view direction in local coords
        self.y_axis = y_axis            # 1 or 2: which local axis becomes DSTV y
        self.region = region            # (axis, lo, hi) restricting which material belongs to this face
        self.y_flip = y_flip
        self.y_size = y_size
        self.through = through          # material thickness along the view normal

    def to2d(self, p):
        y = p[self.y_axis]
        if self.y_flip:
            y = self.y_size - y
        return (p[0], y)

    def contains(self, p, tol=EPS):
        ax, lo, hi = self.region
        return lo - tol <= p[ax] <= hi + tol


def views_for(shape, dims, orient=None):
    """DSTV face set for each section shape, in the local frame (X len, Y depth, Z width)."""
    h, b = dims.get("h", 0.0), dims.get("b", 0.0)
    tf, tw = dims.get("tf", 0.0), dims.get("tw", 0.0)
    if shape == "PLATE":
        return [View("v", 2, 1, (2, -1e9, 1e9), through=b)]
    if shape in ("I", "U"):
        return [View("v", 2, 1, (2, -1e9, 1e9), through=tw),
                View("o", 1, 2, (1, h - tf, h), through=tf),
                View("u", 1, 2, (1, 0.0, tf), through=tf)]
    if shape == "RHS":
        t = tf
        # the wall slab must include the outer corner radius, or the wall's outline
        # loses the rounded edges and comes out short of the full section size
        w = max(t, dims.get("r", 0.0))
        # DSTV v is the front wall (towards the viewer: x right, y up -> z = b), h the back
        return [View("v", 2, 1, (2, b - w, b), through=t),
                View("h", 2, 1, (2, 0.0, w), through=t),
                View("o", 1, 2, (1, h - w, h), through=t),
                View("u", 1, 2, (1, 0.0, w), through=t)]
    if shape == "L":
        # derive_frame put Y along section axis a, Z along b. heel=(sa,sb) says which
        # extreme of a and b the leg backs sit on.
        sa, sb = orient["heel"]
        t = dims["t"]
        ea, eb = dims["leg_a"], dims["leg_b"]
        leg_perp_a = (1, ea - t, ea) if sa > 0 else (1, 0.0, t)   # leg lying across Z, seen along Y
        leg_perp_b = (2, eb - t, eb) if sb > 0 else (2, 0.0, t)   # leg lying across Y, seen along Z
        va = View(None, 1, 2, leg_perp_a, through=t)   # length eb
        vb = View(None, 2, 1, leg_perp_b, through=t)   # length ea
        if eb >= ea:
            va.name, vb.name = "v", "u"
        else:
            va.name, vb.name = "u", "v"
        return [va, vb]
    return []


# ---------------------------------------------------------------------------
# holes

def _cyl_group_key(f, frame):
    ax = V.canonical_dir(frame.dir_local(f.params["axis"]))
    o = frame.to_local(f.params["origin"])
    # project origin onto the plane perpendicular to the axis
    t = V.dot(o, ax)
    o = V.sub(o, V.mul(ax, t))
    return ax, o, f.params["radius"]


def recognise_holes(part, frame, views, length, stock_dims):
    """Concave cylinders (and coaxial cones) whose axis is a view normal."""
    groups = []
    for f in part.faces:
        if f.kind not in ("cylinder", "cone"):
            continue
        ax, o, r = _cyl_group_key(f, frame)
        nax = max((1, 2), key=lambda k: abs(ax[k]))
        if abs(ax[nax]) < 0.9999:          # more than ~0.8 deg off a face normal
            continue
        if abs(ax[nax]) < 1 - 1e-9:
            # nearly square: snap to the face normal, keep the tilt for the drift check
            tilt = math.sqrt(max(0.0, 1 - ax[nax] ** 2))
            snapped = [0.0, 0.0, 0.0]
            snapped[nax] = 1.0 if ax[nax] > 0 else -1.0
            ax = tuple(snapped)
        else:
            tilt = 0.0
        for g in groups:
            if V.parallel(g["axis"], ax, 1e-5) and V.norm(V.sub(g["origin"], o)) < 0.05:
                g["faces"].append(f)
                break
        else:
            groups.append({"axis": ax, "origin": o, "faces": [f], "tilt": tilt})
    # split coaxial groups into separate holes where their axial ranges don't touch
    # (e.g. aligned holes in the top and bottom flange share one axis)
    split = []
    for g in groups:
        ax = g["axis"]
        rng = []
        for f in g["faces"]:
            ts = [V.dot(frame.to_local(p), ax) for p in f.points()]
            rng.append((min(ts), max(ts), f))
        rng.sort(key=lambda r: r[0])
        cur = None
        for lo, hi, f in rng:
            if cur is not None and lo <= cur["hi"] + 0.01:
                cur["faces"].append(f)
                cur["hi"] = max(cur["hi"], hi)
            else:
                cur = {"axis": ax, "origin": g["origin"], "faces": [f], "hi": hi, "tilt": g.get("tilt", 0.0)}
                split.append(cur)
    groups = split
    holes, used = [], set()
    for g in groups:
        cyls = [f for f in g["faces"] if f.kind == "cylinder" and not f.sense]
        cones = [f for f in g["faces"] if f.kind == "cone"]
        if not cyls:
            continue
        radii = sorted(set(round(f.params["radius"], 4) for f in cyls))
        if len(radii) > 1:
            continue                    # counterbore etc: left to residue for now
        r = radii[0]
        # full circle coverage
        sweep = sum(_cyl_sweep(f, frame) for f in cyls)
        if sweep < 2 * math.pi - 0.05:
            continue                    # partial cylinder: contour arc, not a hole
        ax = g["axis"]
        nax = 1 if abs(ax[1]) > 0.999 else 2 if abs(ax[2]) > 0.999 else None
        if nax is None:
            continue                    # skewed hole: residue
        pts = [frame.to_local(p) for f in g["faces"] for p in f.points()]
        lo = min(p[nax] for p in pts)
        hi = max(p[nax] for p in pts)
        drift = g.get("tilt", 0.0) * (hi - lo)
        if drift > 0.1:
            continue                    # too far off square to call it a drilled hole: residue
        centre = list(g["origin"])
        centre[nax] = (lo + hi) / 2
        if g.get("tilt"):
            # true centre at mid-thickness: average the cylinder's points across the axis
            for k in (0, 1, 2):
                if k != nax:
                    vals = [p[k] for p in pts]
                    centre[k] = (min(vals) + max(vals)) / 2
        # x of centre: origin projection already has axis component removed; x is exact
        view = None
        for v in views:
            if v.normal_axis == nax and v.contains(centre, tol=max(EPS, (hi - lo) / 2 + EPS)):
                view = v
                break
        hole = {"type": "hole", "label": "Hole", "provenance": "recognised", "status": "ok",
                "diameter": round(2 * r, 3), "axialLength": round(hi - lo, 3),
                "depth": {"through": True},
                "local": {"centre": [round(c, 3) for c in centre], "axis": [round(c, 6) for c in ax]},
                "evidence": {"recogniser": "hole.round.through", "stepEntityIds": [f.id for f in g["faces"]],
                             "notes": "%d concave cylinder face(s) r=%.3f, sweep %.0f deg" %
                                      (len(cyls), r, math.degrees(sweep))}}
        if cones:
            c = cones[0]
            semi = c.params["semi_angle"]
            # countersink outer diameter: largest radius reached by the cone's points
            cr = max(V.norm(V.sub(_radial(frame.to_local(p), centre, ax), (0, 0, 0))) for p in c.points())
            hole["label"] = "Countersunk hole"
            hole["countersink"] = {"diameter": round(2 * cr, 3), "includedAngleDeg": round(math.degrees(2 * semi), 2)}
            hole["evidence"]["recogniser"] = "hole.countersunk"
        if view is None:
            hole["status"] = "needsAttention"
            hole["reason"] = "hole axis does not pass through a DSTV face of this section"
        else:
            if view.through and abs((hi - lo) - view.through) > 0.5:
                hole["depth"] = {"through": False, "depth": round(hi - lo, 3)}
                hole["status"] = "needsAttention"
                hole["reason"] = "hole length %.2f differs from material thickness %.2f (blind or counterbored?)" % (
                    hi - lo, view.through)
            x, y = view.to2d(centre)
            hole["placement"] = {"face": view.name, "x": round(x, 3), "y": round(y, 3)}
        if g.get("tilt"):
            hole["evidence"]["notes"] += "; axis %.3f deg off square, drift %.3f mm across the material" % (
                math.degrees(math.asin(min(1.0, g["tilt"]))), drift)
            # sliver faces the tilted cylinder left on the plate surfaces belong to the hole
            for f in part.faces:
                if f.kind == "plane" and f.area < math.pi * r * r:
                    lp = [frame.to_local(p) for p in f.points()]
                    if lp and all(math.hypot(*[q[k] - centre[k] for k in (0, 1, 2) if k != nax]) <= r + 0.5
                                  for q in lp):
                        used.add(f.id)
                        hole["evidence"]["stepEntityIds"].append(f.id)
        holes.append(hole)
        used.update(f.id for f in g["faces"])
    return holes, used


def _radial(p, c, ax):
    d = V.sub(p, c)
    return V.sub(d, V.mul(ax, V.dot(d, ax)))


def _cyl_sweep(f, frame):
    """Angular extent of a cylinder face, from the sweep of its circular edges
    (exact), falling back to angular sampling when the face has no circle edges."""
    sweeps = [e.params.get("sweep", 0.0) for lp in f.loops for e in lp.edges if e.kind == "circle"]
    if sweeps:
        return min(max(sweeps), 2 * math.pi)
    o, x, y = f.params["origin"], f.params["x"], f.params["y"]
    angs = sorted(math.atan2(V.dot(V.sub(p, o), y), V.dot(V.sub(p, o), x)) for p in f.points())
    if len(angs) < 2:
        return 0.0
    gaps = [angs[i + 1] - angs[i] for i in range(len(angs) - 1)] + [angs[0] + 2 * math.pi - angs[-1]]
    return 2 * math.pi - max(gaps)


# ---------------------------------------------------------------------------
# outer contours (AK) by silhouette scanning

def _crossings2d(poly, axis, c):
    out = []
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        ta, tb = a[axis] - c, b[axis] - c
        if (ta < 0) != (tb < 0):
            s = ta / (ta - tb)
            out.append(tuple(a[k] + (b[k] - a[k]) * s for k in range(3)))
    return out


def _intervals(xs_groups):
    ivs = sorted((min(g), max(g)) for g in xs_groups if g)
    merged = []
    for lo, hi in ivs:
        if merged and lo <= merged[-1][1] + 0.01:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    return merged


def silhouette(part_local_loops, view, y_extent):
    """Outer contour of the material belonging to `view`, as a closed polyline in
    DSTV (x, y). Returns (points, problems)."""
    ya = view.y_axis
    levels = set()
    for loop in part_local_loops:
        for p in loop:
            if view.contains(p) and -EPS <= p[ya] <= y_extent + EPS:
                levels.add(round(p[ya], 4))
    levels.update([0.0, y_extent])
    levels = sorted(l for l in levels if -EPS <= l <= y_extent + EPS)
    samples = []
    for i, l in enumerate(levels):
        probes = []
        if i > 0:
            probes.append(l - min(0.01, (l - levels[i - 1]) / 3))
        if i < len(levels) - 1:
            probes.append(l + min(0.01, (levels[i + 1] - l) / 3))
        for c in probes:
            groups = []
            for loop in part_local_loops:
                cr = [p for p in _crossings2d(loop, ya, c) if view.contains(p)]
                if cr:
                    groups.append([p[0] for p in cr])
            ivs = _intervals(groups)
            samples.append((c, ivs))
    problems = []
    if any(len(iv) > 1 for _, iv in samples):
        problems.append("material on face %s is split along the length at some level (mid-length cut-out)"
                        % view.name)
    left, right = [], []
    for c, ivs in samples:
        if not ivs:
            continue
        left.append((ivs[0][0], c))
        right.append((ivs[-1][1], c))
    if not left:
        return None, ["no material found for face %s" % view.name]
    # snap probe levels back to true levels
    def snap(y):
        best = min(levels, key=lambda l: abs(l - y))
        return best if abs(best - y) < 0.02 else y
    poly = _simplify(left + right[::-1], tol=0.02)
    poly = _simplify([(x, snap(y)) for x, y in poly])
    if view.y_flip:
        poly = [(x, view.y_size - y) for x, y in poly]
    return poly, problems


def _simplify(poly, tol=0.01):
    # drop duplicates
    out = []
    for p in poly:
        if not out or abs(p[0] - out[-1][0]) > tol or abs(p[1] - out[-1][1]) > tol:
            out.append(p)
    if len(out) > 1 and abs(out[0][0] - out[-1][0]) <= tol and abs(out[0][1] - out[-1][1]) <= tol:
        out.pop()
    # drop collinear
    changed = True
    while changed and len(out) > 3:
        changed = False
        for i in range(len(out)):
            a, b, c = out[i - 1], out[i], out[(i + 1) % len(out)]
            cross = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            ln = math.hypot(c[0] - a[0], c[1] - a[1]) or 1.0
            if abs(cross) / ln < tol:
                out.pop(i)
                changed = True
                break
    return out


def rotate_to_start(poly):
    """Start at the vertex nearest (0,0), counter-clockwise."""
    area = sum(poly[i - 1][0] * poly[i][1] - poly[i][0] * poly[i - 1][1] for i in range(len(poly)))
    if area < 0:
        poly = poly[::-1]
    k = min(range(len(poly)), key=lambda i: (round(poly[i][0] ** 2 + poly[i][1] ** 2, 3)))
    return poly[k:] + poly[:k]


def is_rectangle(poly, L, W, tol=0.05):
    if len(poly) != 4:
        return False
    corners = {(0.0, 0.0), (L, 0.0), (L, W), (0.0, W)}
    return all(any(abs(p[0] - c[0]) < tol and abs(p[1] - c[1]) < tol for c in corners) for p in poly)


# ---------------------------------------------------------------------------
# plates: the outline is read straight from the plate face's loops (exact)

def plate_outline(part, frame, hole_faces):
    """Returns (outer, inner) where outer is a list of contour vertices
    [(x, y, radius_to_next)] and inner a list of such lists for openings that
    are not recognised holes. radius_to_next is 0 for a straight segment, else
    +r for an arc turning counter-clockwise (left) from this vertex to the next,
    -r for clockwise."""
    ez = frame.ez
    faces = [f for f in part.faces if f.kind == "plane" and V.parallel(f.params["axis"], ez, 1e-5)]
    if not faces:
        return None, []
    # the face at the low side of the thickness (z = 0 in the frame): DSTV 'v' looks at it
    face = min(faces, key=lambda f: (round(frame.to_local(f.params["origin"])[2], 3), -f.area))
    hole_edge_ids = set()
    for f in part.faces:
        if f.id in hole_faces:
            for lp in f.loops:
                hole_edge_ids.update(e.id for e in lp.edges)
    outer, inner = None, []
    for lp in face.loops:
        if lp.edges and all(e.id in hole_edge_ids for e in lp.edges):
            continue
        verts = []
        for e in lp.edges:
            a = frame.to_local(e.points[0])
            rad = 0.0
            if e.kind == "circle":
                b = frame.to_local(e.points[-1])
                mid = frame.to_local(e.points[len(e.points) // 2])
                turn = (b[0] - a[0]) * (mid[1] - a[1]) - (b[1] - a[1]) * (mid[0] - a[0])
                r = e.params["radius"]
                # mid point to the right of the chord a->b means the arc bulges right: CCW
                rad = r if turn < 0 else -r
                if e.params.get("sweep", 0) > math.pi + 1e-6:
                    # DSTV arcs are minor arcs: split a major arc at its midpoint
                    verts.append((a[0], a[1], rad))
                    a = mid
            elif e.kind not in ("line",):
                for p in e.points[:-1]:
                    q = frame.to_local(p)
                    verts.append((q[0], q[1], 0.0))
                continue
            verts.append((a[0], a[1], rad))
        if not lp.edges:
            verts = [(frame.to_local(p)[0], frame.to_local(p)[1], 0.0) for p in lp.points]
        verts = _drop_collinear3(verts)
        if lp.outer:
            outer = verts
        else:
            inner.append(verts)
    return outer, inner


def _drop_collinear3(v, tol=0.01):
    out = list(v)
    changed = True
    while changed and len(out) > 3:
        changed = False
        for i in range(len(out)):
            a, b, c = out[i - 1], out[i], out[(i + 1) % len(out)]
            if a[2] or b[2]:
                continue
            cross = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            ln = math.hypot(c[0] - a[0], c[1] - a[1]) or 1.0
            if abs(cross) / ln < tol:
                out.pop(i)
                changed = True
                break
    return out


def orient_ccw_from_origin(verts):
    """Counter-clockwise, starting at the vertex nearest (0,0). Arc radii keep
    their meaning (sign flips when the traversal is reversed)."""
    area = sum(verts[i - 1][0] * verts[i][1] - verts[i][0] * verts[i - 1][1] for i in range(len(verts)))
    if area < 0:
        n = len(verts)
        # reversing: the arc from i to i+1 becomes the arc from i+1 to i, sign flips
        rev = []
        for i in range(n - 1, -1, -1):
            prev_r = verts[i - 1][2]
            rev.append((verts[i][0], verts[i][1], -prev_r))
        verts = rev
    k = min(range(len(verts)), key=lambda i: round(verts[i][0] ** 2 + verts[i][1] ** 2, 3))
    return verts[k:] + verts[:k]


# ---------------------------------------------------------------------------
# face attribution

def attribute_faces(part, frame, views, hole_faces):
    """Which faces are not explained by stock, holes or perpendicular through-cuts."""
    residue = []
    for f in part.faces:
        if f.id in hole_faces:
            continue
        if f.kind == "plane":
            n = frame.dir_local(f.normal)
            if abs(n[0]) < 1e-4:
                continue                    # lateral stock face (or longitudinal cut - seen in contours)
            if any(abs(n[v.normal_axis]) < 1e-4 for v in views) or not views:
                continue                    # through-cut square to some face: in that face's contour
            residue.append((f, "plane cut not square to any DSTV face (bevel / weld preparation / skewed cut)"))
        elif f.kind == "cylinder":
            ax = frame.dir_local(f.params["axis"])
            if abs(abs(ax[0]) - 1) < 1e-4:
                continue                    # root fillet / tube wall / longitudinal radius
            if any(abs(abs(ax[v.normal_axis]) - 1) < 1e-4 for v in views):
                continue                    # radiused corner of a contour cut, square to a face
            residue.append((f, "cylindrical surface not aligned with the length or any DSTV face"))
        else:
            residue.append((f, "%s surface not handled by any recogniser" % f.kind))
    return residue
