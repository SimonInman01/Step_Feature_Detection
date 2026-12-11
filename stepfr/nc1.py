"""DSTV NC1 reader and writer.

Reading never relies on line numbers: '**' comment lines vary in count between
exporters, so they are stripped first and the ST header is read positionally
from what remains.
"""
import re

HEADER_FIELDS = [
    "order", "drawing", "phase", "piece", "grade", "quantity", "profile", "code",
    "length", "h", "b", "tf", "tw", "r", "weight_per_m", "paint_per_m",
    "web_start_cut", "web_end_cut", "flange_start_cut", "flange_end_cut",
]
NUMERIC = set(HEADER_FIELDS[8:])
BLOCK_CODES = ("ST", "EN", "AK", "IK", "BO", "SI", "SC", "TO", "UE", "PU", "KO", "KA", "LP", "RT", "WA",
               "BR", "VO", "NU", "FP", "LK", "RO", "SO", "IV", "KL", "KN", "EB", "VB", "GR", "FB", "BF", "KS",
               "E0", "E1", "E2", "E3", "E4", "E5", "E6", "E7", "E8", "E9")
_VAL = re.compile(r"([+-]?(?:\d+\.?\d*|\.\d+))([a-zA-Z]*)")
FACES = ("v", "o", "u", "h")


class Nc1(object):
    def __init__(self):
        self.header = {}
        self.blocks = []        # list of (code, [line, ...]) with raw line text
        self.path = None

    # ---- parsed views ----------------------------------------------------
    def holes(self):
        """[(face, x, y, d, depth, ref, extra)] from every BO block."""
        out = []
        for code, lines in self.blocks:
            if code != "BO":
                continue
            for ln in lines:
                face, vals = parse_line(ln)
                if face is None or len(vals) < 3:
                    continue
                (x, xs), (y, ys), (d, ds) = vals[0], vals[1], vals[2]
                depth = vals[3][0] if len(vals) > 3 else 0.0
                extra = vals[4:]
                out.append({"face": face, "x": x, "y": y, "d": d, "depth": depth,
                            "ref": xs or "", "suffix_d": ds, "extra": extra})
        return out

    def contours(self, code="AK"):
        """[(face, [(x, y, ...), ...])] for AK / IK blocks."""
        out = []
        for c, lines in self.blocks:
            if c != code:
                continue
            face = None
            pts = []
            for ln in lines:
                f, vals = parse_line(ln)
                if f is not None:
                    if pts and face is not None and code == "IK":
                        out.append((face, pts))
                        pts = []
                    face = f
                if vals:
                    pts.append(tuple(v for v, _ in vals))
            if face is not None:
                out.append((face, pts))
        return out


def parse_line(ln):
    s = ln.strip()
    face = None
    if s and s[0] in FACES and (len(s) == 1 or s[1] in " \t"):
        face = s[0]
        s = s[1:]
    vals = [(float(m.group(1)), m.group(2)) for m in _VAL.finditer(s)]
    return face, vals


def read(path):
    with open(path, "r", encoding="latin-1", errors="replace") as f:
        text = f.read()
    n = parse(text)
    n.path = path
    return n


def parse(text):
    n = Nc1()
    code = None
    cur = None
    for raw in text.splitlines():
        line = raw.rstrip()
        s = line.strip()
        if not s or s.startswith("**"):
            continue
        # block codes start in column 0; header values (which can be 'RO', 'SO', 'C'...) are indented
        if line.startswith(s) and (s in BLOCK_CODES or (len(s) == 2 and s.isupper() and s.isalpha())):
            code = s
            cur = []
            n.blocks.append((code, cur))
            continue
        if cur is not None:
            cur.append(line)
    for c, lines in n.blocks:
        if c == "ST":
            for name, val in zip(HEADER_FIELDS, [l.strip() for l in lines]):
                if name in NUMERIC:
                    try:
                        val = float(val.split(",")[0])
                    except ValueError:
                        pass
                n.header[name] = val
            break
    n.blocks = [(c, l) for c, l in n.blocks if c != "ST"]
    return n


# ---------------------------------------------------------------------------
# writing

def num(v, dec=2, width=10):
    s = ("%." + str(dec) + "f") % v
    if s.startswith("-") and float(s) == 0:
        s = s[1:]
    return s.rjust(width)


def write(header, blocks, comments=()):
    """header: dict with HEADER_FIELDS keys. blocks: list of (code, [line strings]).
    comments: '**' lines written after the ST tag (legal DSTV comments)."""
    out = ["ST"]
    for c in comments:
        out.append("** " + c)
    out.append("  " + str(header.get("order", "")))
    out.append("  " + str(header.get("drawing", "")))
    out.append("  " + str(header.get("phase", 1)))
    out.append("  " + str(header.get("piece", "")))
    out.append("  " + str(header.get("grade", "")))
    out.append("  " + str(header.get("quantity", 1)))
    out.append("  " + str(header.get("profile", "")))
    out.append("  " + str(header.get("code", "")))
    for k, dec in (("length", 2), ("h", 2), ("b", 2), ("tf", 2), ("tw", 2), ("r", 2),
                   ("weight_per_m", 3), ("paint_per_m", 3),
                   ("web_start_cut", 3), ("web_end_cut", 3), ("flange_start_cut", 3), ("flange_end_cut", 3)):
        out.append(num(float(header.get(k, 0.0) or 0.0), dec, 11))
    for i in range(4):                  # text info 1-4 (DSTV ST fields 21-24), as Tekla writes them
        out.append("  " + str(header.get("text%d" % (i + 1), "")).rstrip() if header.get("text%d" % (i + 1)) else "")
    for code, lines in blocks:
        out.append(code)
        out.extend(lines)
    out.append("EN")
    return "\n".join(out) + "\n"


def contour_lines(face, pts, ref="s"):
    """AK/IK body lines. pts: [(x, y)] closed (first repeated at end)."""
    lines = []
    for i, p in enumerate(pts):
        x, y = p[0], p[1]
        r = p[2] if len(p) > 2 else 0.0
        rest = num(r, 2, 11) + "".join(num(0.0, 2, 11) for _ in range(4))
        if i == 0:
            lines.append("  %s%s%s%s%s" % (face, num(x, 2, 11), ref, num(y, 2, 10), rest))
        else:
            lines.append("   %s%s%s" % (num(x, 2, 11), num(y, 2, 11), rest))
    return lines


def hole_line(face, x, y, d, ref="s", depth=None):
    s = "  %s%s%s%s%s" % (face, num(x, 2, 11), ref, num(y, 2, 10), num(d, 2, 11))
    if depth:
        s += num(depth, 2, 11)
    return s
