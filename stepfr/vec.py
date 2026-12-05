"""Small 3-vector helpers (tuples) - no numpy dependency."""
import math


def add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def mul(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def norm(a):
    return math.sqrt(dot(a, a))


def unit(a):
    n = norm(a)
    if n < 1e-15:
        return (0.0, 0.0, 0.0)
    return (a[0] / n, a[1] / n, a[2] / n)


def parallel(a, b, tol=1e-6):
    """True if unit vectors a, b are parallel or anti-parallel."""
    return abs(abs(dot(a, b)) - 1.0) < tol


def perpendicular(a, b, tol=1e-6):
    return abs(dot(a, b)) < tol


def any_perp(a):
    """A unit vector perpendicular to unit vector a."""
    t = (1.0, 0.0, 0.0) if abs(a[0]) < 0.9 else (0.0, 1.0, 0.0)
    return unit(cross(a, t))


def canonical_dir(a):
    """Direction with sign fixed so the first non-zero component is positive."""
    for c in a:
        if abs(c) > 1e-9:
            return a if c > 0 else mul(a, -1.0)
    return a


def polygon_area_normal(pts):
    """Newell's method: vector area of a closed 3D polygon (not repeated end)."""
    nx = ny = nz = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1, z1 = pts[i]
        x2, y2, z2 = pts[(i + 1) % n]
        nx += (y1 - y2) * (z1 + z2)
        ny += (z1 - z2) * (x1 + x2)
        nz += (x1 - x2) * (y1 + y2)
    return (nx * 0.5, ny * 0.5, nz * 0.5)
