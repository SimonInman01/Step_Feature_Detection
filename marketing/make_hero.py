"""Generate the modern Steel Interop Platform hero SVG (marketing/interop-platform-v2.svg)."""
import math
from pathlib import Path

W, H_CANVAS = 1600, 900

# ---------------- beam geometry (mm-ish units) ----------------
L, H, B = 640.0, 200.0, 150.0   # length, depth, flange width
TF, TW = 16.0, 10.0             # flange / web thickness
NOTCH_L, NOTCH_W = 70.0, 45.0   # corner notch at +x end: length along beam, cut into flange width

# camera: sees +x end, -y web face, +z top
d = (0.62, -0.62, 0.48)
n = math.sqrt(sum(c * c for c in d)); d = tuple(c / n for c in d)
r = (-d[1], d[0], 0.0); rn = math.hypot(r[0], r[1]); r = (r[0] / rn, r[1] / rn, 0.0)
u = (d[1] * r[2] - d[2] * r[1], d[2] * r[0] - d[0] * r[2], d[0] * r[1] - d[1] * r[0])

SCALE = 1.0
OX, OY = 0.0, 0.0


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def proj(p):
    return (OX + SCALE * dot(p, r), OY - SCALE * dot(p, u))


# boxes: (x0,x1,y0,y1,z0,z1)
boxes = [
    (0, L, -TW / 2, TW / 2, TF, H - TF),                                   # web
    (0, L - NOTCH_L, -B / 2, B / 2, H - TF, H),                            # top flange
    (L - NOTCH_L, L, -B / 2 + NOTCH_W, B / 2 - NOTCH_W, H - TF, H),        # top flange notched end
    (0, L - NOTCH_L, -B / 2, B / 2, 0, TF),                                # bottom flange
    (L - NOTCH_L, L, -B / 2 + NOTCH_W, B / 2 - NOTCH_W, 0, TF),            # bottom flange notched end
]

FACES = {  # normal -> gradient id
    (0, 0, 1): "gTop", (0, 0, -1): "gBot",
    (0, -1, 0): "gSide", (0, 1, 0): "gSide",
    (1, 0, 0): "gEnd", (-1, 0, 0): "gEnd",
}


def box_faces(b):
    x0, x1, y0, y1, z0, z1 = b
    return [
        ((0, 0, 1), [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]),
        ((0, 0, -1), [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)]),
        ((0, -1, 0), [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)]),
        ((0, 1, 0), [(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)]),
        ((1, 0, 0), [(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)]),
        ((-1, 0, 0), [(x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1)]),
    ]


def poly(pts):
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in (proj(p) for p in pts))


hole_id = [0]


def hole(center, normal, radius, depth, axes):
    """Through-hole: bore wall ellipse + see-through exit clipped to it."""
    a1, a2 = axes
    def ring(c):
        return [tuple(c[k] + radius * (math.cos(t) * a1[k] + math.sin(t) * a2[k]) for k in range(3))
                for t in (i * 2 * math.pi / 48 for i in range(48))]
    outer = ring(center)
    inner = ring(tuple(center[k] - normal[k] * depth for k in range(3)))
    hole_id[0] += 1
    cid = f"h{hole_id[0]}"
    return (f'<clipPath id="{cid}"><polygon points="{poly(outer)}"/></clipPath>'
            f'<polygon points="{poly(outer)}" fill="url(#gBore)"/>'
            f'<polygon points="{poly(inner)}" fill="#04050a" clip-path="url(#{cid})"/>'
            f'<polygon points="{poly(outer)}" fill="none" stroke="#ffffff" stroke-opacity="0.35" stroke-width="0.8"/>')


def web_holes():
    out = []
    for x in (95, 165, L - 175, L - 245):
        for z in (H / 2 - 38, H / 2 + 38):
            out.append(hole((x, -TW / 2, z), (0, -1, 0), 11, TW, ((1, 0, 0), (0, 0, 1))))
    return "".join(out)


def flange_holes():
    out = []
    for x in (260, 380):
        for y in (-B / 4 - 4, B / 4 + 4):
            out.append(hole((x, y, H), (0, 0, 1), 9, TF, ((1, 0, 0), (0, 1, 0))))
    return "".join(out)


def beam_svg():
    parts = []
    order = sorted(range(len(boxes)), key=lambda i: dot(
        ((boxes[i][0] + boxes[i][1]) / 2, (boxes[i][2] + boxes[i][3]) / 2, (boxes[i][4] + boxes[i][5]) / 2), d))
    for i in order:
        for nrm, pts in box_faces(boxes[i]):
            if dot(nrm, d) <= 0:
                continue
            parts.append(f'<polygon points="{poly(pts)}" fill="url(#{FACES[nrm]})" '
                         f'stroke="#e9f2ff" stroke-opacity="0.22" stroke-width="1" stroke-linejoin="round"/>')
        if i == 0:
            parts.append(web_holes())
        if i == 1:
            parts.append(flange_holes())
    return "\n".join(parts)


# ---------------- layout ----------------
FONT = "'Inter', 'SF Pro Display', -apple-system, 'Helvetica Neue', Arial, sans-serif"
MONO = "'JetBrains Mono', 'SF Mono', Menlo, Consolas, monospace"

INPUTS = [("DWG / DXF", "2D CAD", False), ("IFC", "OPEN BIM", False), ("STEP", "3D SOLID · AP203/214", False),
          ("NC1", "DSTV CNC", False), ("CIS/2", "STEEL PRODUCT MODEL", False), ("PDF", "DRAWINGS", False)]
OUTPUTS = [("DWG / DXF", "2D CAD", True), ("IFC", "OPEN BIM", False), ("STEP", "3D SOLID · AP203/214", True),
           ("NC1", "DSTV CNC", False), ("CIS/2", "STEEL PRODUCT MODEL", False), ("PDF", "DRAWINGS", True)]

HEAD1, HEAD2 = "Every steel format in.", "The right one out."
SUB = ("Parts &amp; Assemblies, translated through", "one fabrication-aware steel model.")


def build(c):
    """c: layout config dict. Returns SVG text."""
    global SCALE, OX, OY
    W, HC = c["W"], c["H"]
    hole_id[0] = 0
    k = c["beam_w"] / 640
    # fit beam
    pts2 = []
    for b in boxes:
        for _, f in box_faces(b):
            pts2 += [(dot(p, r), -dot(p, u)) for p in f]
    minx = min(p[0] for p in pts2); maxx = max(p[0] for p in pts2)
    miny = min(p[1] for p in pts2); maxy = max(p[1] for p in pts2)
    SCALE = c["beam_w"] / (maxx - minx)
    CX, CY = c["beam_c"]
    OX = CX - SCALE * (minx + maxx) / 2
    OY = CY - SCALE * (miny + maxy) / 2
    in_port, out_port = proj((0, 0, H / 2)), proj((L, 0, H / 2))

    PW, PH, GAP, TOP = c["pw"], c["ph"], c["gap"], c["top"]
    IN_X, OUT_X = c["in_x"], W - c["in_x"] - PW
    s = PH / 60

    def pill(x, y, name, sub, side, star):
        accent = "#22d3ee" if side == "in" else "#ff7a1a"
        stroke = ('stroke="#ffd23f" stroke-opacity="0.9" stroke-dasharray="5 4"' if star
                  else 'stroke="#ffffff" stroke-opacity="0.14"')
        port_x = x + PW if side == "in" else x
        star_svg = (f'<tspan fill="#ffd23f" font-size="{20 * s:.1f}" dx="{6 * s:.1f}" dy="{-6 * s:.1f}">✱</tspan>'
                    if star else "")
        return f'''
  <g>
    <rect x="{x}" y="{y}" width="{PW}" height="{PH}" rx="{PH / 2}" fill="#ffffff" fill-opacity="0.045" {stroke}/>
    <circle cx="{x + 28 * s:.1f}" cy="{y + PH / 2}" r="{5 * s:.1f}" fill="{accent}" filter="url(#soft)"/>
    <text x="{x + 48 * s:.1f}" y="{y + 29 * s:.1f}" fill="#ffffff" font-size="{21 * s:.1f}" font-weight="700" letter-spacing="0.5">{name}{star_svg}</text>
    <text x="{x + 48 * s:.1f}" y="{y + 46 * s:.1f}" fill="#8b93a7" font-family="{MONO}" font-size="{10.5 * s:.1f}" letter-spacing="{1.5 * s:.1f}">{sub}</text>
    <circle cx="{port_x}" cy="{y + PH / 2}" r="{4 * s:.1f}" fill="#07080d" stroke="{accent}" stroke-width="2"/>
  </g>'''

    def streams(side):
        paths, pulses = [], []
        for i in range(6):
            y = TOP + i * GAP + PH / 2
            if side == "in":
                sx, sy, ex, ey = IN_X + PW, y, in_port[0], in_port[1]
            else:
                sx, sy, ex, ey = out_port[0], out_port[1], OUT_X, y
            dx = ex - sx
            c1, c2 = sx + 0.75 * dx, ex - 0.8 * dx
            dpath = f"M{sx:.1f} {sy:.1f} C{c1:.1f} {sy:.1f} {c2:.1f} {ey:.1f} {ex:.1f} {ey:.1f}"
            grad = "url(#gIn)" if side == "in" else "url(#gOut)"
            paths.append(f'<path d="{dpath}" stroke="{grad}"/>')
            dur = 1.4 + (i * 0.23) % 0.8
            pulses.append(f'<path d="{dpath}"><animate attributeName="stroke-dashoffset" from="120" to="0" '
                          f'dur="{dur:.2f}s" repeatCount="indefinite"/></path>')
        return "".join(paths), "".join(pulses)

    in_paths, in_pulses = streams("in")
    out_paths, out_pulses = streams("out")

    # headline block
    hx, anchor = c["head_x"], c["head_anchor"]
    hs = c["head_size"]
    ey = c["eyebrow_y"]
    bar_x = hx - 28 if anchor == "middle" else hx
    head = f'''
  <text x="{hx}" y="{ey}" text-anchor="{anchor}" fill="#8b93a7" font-family="{MONO}" font-size="{c['eyebrow_size']}" letter-spacing="4">STEEL INTEROP PLATFORM</text>
  <rect x="{bar_x}" y="{ey + 12}" width="56" height="3" rx="1.5" fill="url(#gHead)"/>
  <text x="{hx}" y="{c['h1_y']}" text-anchor="{anchor}" fill="#ffffff" font-size="{hs}" font-weight="800" letter-spacing="{-hs / 36:.1f}">{HEAD1}</text>
  <text x="{hx}" y="{c['h2_y']}" text-anchor="{anchor}" font-size="{hs}" font-weight="800" letter-spacing="{-hs / 36:.1f}" fill="url(#gHead)">{HEAD2}</text>'''
    sx_, sy_, sa, ss = c["sub_x"], c["sub_y"], c["sub_anchor"], c["sub_size"]
    if c.get("sub_one_line"):
        head += f'\n  <text x="{sx_}" y="{sy_}" text-anchor="{sa}" fill="#c7cbd6" font-size="{ss}">{SUB[0]} {SUB[1]}</text>'
    else:
        head += (f'\n  <text x="{sx_}" y="{sy_}" text-anchor="{sa}" fill="#c7cbd6" font-size="{ss}">{SUB[0]}</text>'
                 f'\n  <text x="{sx_}" y="{sy_ + ss * 1.5:.0f}" text-anchor="{sa}" fill="#c7cbd6" font-size="{ss}">{SUB[1]}</text>')

    fx, fy = W / 1600, HC / 900
    gr = min(fx, fy)
    ls = c["label_size"]
    fs = c["foot_size"]
    pad = c["in_x"]

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {HC}" width="{W}" height="{HC}" font-family="{FONT}">
  <defs>
    <linearGradient id="gTop" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#f4f7fb"/><stop offset="0.55" stop-color="#b8c2d1"/><stop offset="1" stop-color="#8a95a8"/>
    </linearGradient>
    <linearGradient id="gSide" x1="0" y1="0" x2="1" y2="0.4">
      <stop offset="0" stop-color="#5c6577"/><stop offset="0.45" stop-color="#9aa5b8"/><stop offset="0.6" stop-color="#c9d1de"/><stop offset="1" stop-color="#6b7488"/>
    </linearGradient>
    <linearGradient id="gEnd" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#ffb070"/><stop offset="0.5" stop-color="#ff7a1a"/><stop offset="1" stop-color="#c2410c"/>
    </linearGradient>
    <linearGradient id="gBot" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#2a2f3a"/><stop offset="1" stop-color="#3a4150"/></linearGradient>
    <linearGradient id="gBore" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#2b303b"/><stop offset="1" stop-color="#5a6274"/></linearGradient>
    <linearGradient id="gIn" gradientUnits="userSpaceOnUse" x1="{IN_X + PW}" y1="0" x2="{in_port[0]:.0f}" y2="0">
      <stop offset="0" stop-color="#22d3ee"/><stop offset="1" stop-color="#7c5cff"/>
    </linearGradient>
    <linearGradient id="gOut" gradientUnits="userSpaceOnUse" x1="{out_port[0]:.0f}" y1="0" x2="{OUT_X}" y2="0">
      <stop offset="0" stop-color="#ffd23f"/><stop offset="1" stop-color="#ff7a1a"/>
    </linearGradient>
    <linearGradient id="gHead" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0" stop-color="#22d3ee"/><stop offset="0.5" stop-color="#7c5cff"/><stop offset="1" stop-color="#ff7a1a"/>
    </linearGradient>
    <filter id="blurBg" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="{120 * gr:.0f}"/></filter>
    <filter id="soft" x="-200%" y="-200%" width="500%" height="500%">
      <feGaussianBlur stdDeviation="3" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>
    <filter id="glow" x="-200%" y="-200%" width="500%" height="500%">
      <feGaussianBlur stdDeviation="5" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>
    <filter id="shadow" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="{26 * k:.0f}"/></filter>
    <pattern id="dots" width="24" height="24" patternUnits="userSpaceOnUse"><circle cx="1" cy="1" r="1" fill="#ffffff" fill-opacity="0.07"/></pattern>
    <radialGradient id="fade" cx="0.5" cy="0.55" r="0.65"><stop offset="0" stop-color="#fff"/><stop offset="1" stop-color="#000"/></radialGradient>
    <mask id="dotMask"><rect width="{W}" height="{HC}" fill="url(#fade)"/></mask>
  </defs>

  <rect width="{W}" height="{HC}" fill="#06070b"/>
  <g filter="url(#blurBg)">
    <circle cx="{IN_X + PW * 0.9:.0f}" cy="{CY:.0f}" r="{260 * gr:.0f}" fill="#0891b2" opacity="0.30"/>
    <circle cx="{CX:.0f}" cy="{CY - 50 * k:.0f}" r="{300 * gr:.0f}" fill="#6d28d9" opacity="0.35"/>
    <circle cx="{OUT_X + PW * 0.1:.0f}" cy="{CY + 40 * k:.0f}" r="{260 * gr:.0f}" fill="#ea580c" opacity="0.28"/>
  </g>
  <rect width="{W}" height="{HC}" fill="url(#dots)" mask="url(#dotMask)"/>
{head}

  <text x="{IN_X}" y="{TOP - ls * 1.8:.0f}" fill="#22d3ee" font-family="{MONO}" font-size="{ls}" letter-spacing="3">IN  ·  PARTS &amp; ASSEMBLIES</text>
  <text x="{OUT_X + PW}" y="{TOP - ls * 1.8:.0f}" text-anchor="end" fill="#ff7a1a" font-family="{MONO}" font-size="{ls}" letter-spacing="3">PARTS &amp; ASSEMBLIES  ·  OUT</text>

  <g fill="none" stroke-width="2" filter="url(#soft)" opacity="0.9">{in_paths}</g>
  <g fill="none" stroke="#e0fbff" stroke-width="2.5" stroke-linecap="round" stroke-dasharray="10 110">{in_pulses}</g>

  <ellipse cx="{CX}" cy="{CY + 170 * k:.0f}" rx="{340 * k:.0f}" ry="{40 * k:.0f}" fill="#000" opacity="0.55" filter="url(#shadow)"/>
  <g>
{beam_svg()}
  </g>

  <g fill="none" stroke-width="2" filter="url(#soft)" opacity="0.95">{out_paths}</g>
  <g fill="none" stroke="#fff4d6" stroke-width="2.5" stroke-linecap="round" stroke-dasharray="10 110">{out_pulses}</g>
  <circle cx="{out_port[0]:.1f}" cy="{out_port[1]:.1f}" r="{max(4, 7 * k):.1f}" fill="#fff4d6" filter="url(#glow)"/>

  {''.join(pill(IN_X, TOP + i * GAP, nm, sb, "in", st) for i, (nm, sb, st) in enumerate(INPUTS))}
  {''.join(pill(OUT_X, TOP + i * GAP, nm, sb, "out", st) for i, (nm, sb, st) in enumerate(OUTPUTS))}

  <text x="{pad}" y="{c['foot_y']}" fill="#5d6477" font-family="{MONO}" font-size="{fs}" letter-spacing="{fs / 4:.1f}">DWG · DXF · IFC · STEP · NC1 · CIS/2 · PDF</text>
  <text x="{W - pad}" y="{c['foot_y']}" text-anchor="end" fill="#ffd23f" font-size="{fs + 2}" font-weight="600">✱ <tspan fill="#c7cbd6" font-weight="500">Subject to material confirmation</tspan></text>
</svg>
'''


LAYOUTS = {
    # name: config
    "hero-1600x900": dict(
        W=1600, H=900, beam_w=640, beam_c=(800, 540),
        pw=250, ph=60, gap=84, top=300, in_x=80,
        head_x=80, head_anchor="start", head_size=54, eyebrow_y=92, eyebrow_size=14, h1_y=170, h2_y=230,
        sub_x=1520, sub_y=150, sub_anchor="end", sub_size=17,
        label_size=12, foot_y=860, foot_size=12),
    "linkedin-1200x627": dict(
        W=1200, H=627, beam_w=430, beam_c=(600, 398),
        pw=200, ph=48, gap=64, top=196, in_x=48,
        head_x=48, head_anchor="start", head_size=38, eyebrow_y=50, eyebrow_size=11, h1_y=104, h2_y=148,
        sub_x=1152, sub_y=96, sub_anchor="end", sub_size=14,
        label_size=10, foot_y=600, foot_size=10),
    "square-1080x1080": dict(
        W=1080, H=1080, beam_w=420, beam_c=(540, 690),
        pw=220, ph=54, gap=100, top=378, in_x=50,
        head_x=540, head_anchor="middle", head_size=56, eyebrow_y=78, eyebrow_size=13, h1_y=168, h2_y=232,
        sub_x=540, sub_y=284, sub_anchor="middle", sub_size=17, sub_one_line=True,
        label_size=11, foot_y=1040, foot_size=11),
    "portrait-1080x1350": dict(
        W=1080, H=1350, beam_w=460, beam_c=(540, 870),
        pw=220, ph=58, gap=136, top=470, in_x=50,
        head_x=540, head_anchor="middle", head_size=64, eyebrow_y=100, eyebrow_size=14, h1_y=205, h2_y=280,
        sub_x=540, sub_y=340, sub_anchor="middle", sub_size=19,
        label_size=12, foot_y=1300, foot_size=12),
}

if __name__ == "__main__":
    import sys
    outdir = Path(__file__).with_name("social")
    outdir.mkdir(exist_ok=True)
    for name, cfg in LAYOUTS.items():
        p = outdir / f"interop-{name}.svg"
        p.write_text(build(cfg))
        print(p)
