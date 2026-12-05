"""Command line.

    python3 -m stepfr interpret PART.stp [-o out/] [--catalogue cat.json] [--allow-pending]
    python3 -m stepfr validate  PART.stp [MORE.stp ...] NC_DIR [-o out/]
    python3 -m stepfr catalogue NC_DIR [NC_DIR ...] [-o catalogue/sections.json]

interpret writes, under out/<step name>/:
    parts.json      every solid's part model (Feature Parameter Store)
    marks.csv       identical solids grouped into marks, with status
    attention.csv   the Pending / Needs Attention queue: one row per reason
    nc/<mark>.nc1   DSTV for every READY mark (and, with --allow-pending, review
                    copies of pending marks named *.NOT-FOR-MANUFACTURE.nc1)
"""
import argparse
import collections
import csv
import glob
import json
import os
import sys
import time

from . import catalogue, nc1, pipeline, validate


def _marks(models):
    groups = collections.OrderedDict()
    for m in models:
        key = m.get("signature") or ("crash-%s" % m["part"]["solidEntityId"])
        groups.setdefault(key, []).append(m)
    marks = []
    for i, (sig, ms) in enumerate(groups.items(), 1):
        st = ms[0].get("stock", {})
        prefix = {"B": "F", "RO": "T"}.get(st.get("code"), "M")
        marks.append({"mark": "%s%04d" % (prefix, i), "signature": sig, "models": ms,
                      "quantity": sum(m["part"].get("instances", 1) for m in ms)})
    return marks


def cmd_interpret(a):
    cat = catalogue.Catalogue.load(a.catalogue)
    t = time.time()
    models = pipeline.interpret_file(a.step, cat)
    base = os.path.join(a.out, os.path.splitext(os.path.basename(a.step))[0])
    os.makedirs(os.path.join(base, "nc"), exist_ok=True)
    marks = _marks(models)
    for mk in marks:
        for m in mk["models"]:
            m["mark"] = mk["mark"]
    with open(os.path.join(base, "parts.json"), "w") as f:
        json.dump({"step": os.path.abspath(a.step), "catalogue": cat.path, "parts": models}, f, indent=1)
    n_ready = n_pending = written = 0
    with open(os.path.join(base, "marks.csv"), "w", newline="") as f, \
            open(os.path.join(base, "attention.csv"), "w", newline="") as g:
        w = csv.writer(f)
        w.writerow(["mark", "quantity", "status", "shape", "designation", "catalogue", "length", "holes",
                    "solids", "nc1"])
        ag = csv.writer(g)
        ag.writerow(["mark", "solid", "code", "message", "stepEntityIds"])
        for mk in marks:
            m = mk["models"][0]
            st = m.get("stock", {})
            holes = sum(1 for x in m.get("features", []) if x["type"] == "hole")
            ready = m["status"] == "ready"
            n_ready += ready
            n_pending += not ready
            ncname = ""
            if "stock" in m and (ready or a.allow_pending):
                text, reasons = pipeline.to_nc1(dict(m, part=dict(m["part"], instances=mk["quantity"])),
                                                mark=mk["mark"], allow_pending=a.allow_pending)
                if text:
                    ncname = mk["mark"] + (".nc1" if not reasons else ".NOT-FOR-MANUFACTURE.nc1")
                    with open(os.path.join(base, "nc", ncname), "w") as fo:
                        fo.write(text)
                    written += 1
            w.writerow([mk["mark"], mk["quantity"], m["status"], st.get("shape"), st.get("designation"),
                        st.get("catalogueStatus"), st.get("length"), holes,
                        " ".join(str(x["part"]["solidEntityId"]) for x in mk["models"]), ncname])
            for at in m.get("attention", []):
                ag.writerow([mk["mark"], m["part"]["solidEntityId"], at["code"], at["message"],
                             " ".join(str(i) for i in at.get("stepEntityIds", []))])
    print("%s: %d solids -> %d marks: %d ready, %d pending; %d NC1 written; %.1fs\n  -> %s" % (
        os.path.basename(a.step), len(models), len(marks), n_ready, n_pending, written, time.time() - t, base))


def cmd_validate(a):
    cat = catalogue.Catalogue.load(a.catalogue)
    *steps, a.nc_dir = a.paths
    if not steps:
        raise SystemExit("validate needs at least one STEP file and an NC folder")
    a.step = steps[0] if len(steps) == 1 else os.path.basename(os.path.dirname(os.path.abspath(steps[0])))
    models = []
    for st in steps:
        t = time.time()
        ms = pipeline.interpret_file(st, cat)
        print("  %s: %d solids, %.0fs" % (os.path.basename(st), len(ms), time.time() - t), flush=True)
        models.extend(ms)
    ncs = sorted(glob.glob(os.path.join(a.nc_dir, "**", "*.nc1"), recursive=True) +
                 glob.glob(os.path.join(a.nc_dir, "**", "*.nc"), recursive=True))
    rows = validate.validate(models, ncs)
    os.makedirs(a.out, exist_ok=True)
    base = os.path.join(a.out, os.path.splitext(os.path.basename(a.step))[0] + ".validation")
    with open(base + ".json", "w") as f:
        json.dump(rows, f, indent=1, default=str)
    cols = ["nc", "profile", "code", "length", "result", "status", "holes_matched", "holes_ref", "holes_ours",
            "contour_vertices_matched", "contour_vertices_ref", "transform", "solid", "note"]
    with open(base + ".csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in rows:
            w.writerow([r.get(c, "") for c in cols])
    res = collections.Counter(r["result"] for r in rows)
    comparable = sum(v for k, v in res.items() if not k.startswith(("no STEP", "not comparable")))
    print("%d reference files: %s" % (len(rows), dict(res)))
    if comparable:
        print("match rate over comparable references: %d / %d = %.1f%%" % (
            res["match"], comparable, 100.0 * res["match"] / comparable))
    bad_ready = [r for r in rows if r.get("status") == "ready" and r["result"] not in ("match",)
                 and not r["result"].startswith(("no STEP", "not comparable"))]
    print("READY parts that disagree with their reference: %d (investigate each - see %s.csv)" % (
        len(bad_ready), base))


def cmd_catalogue(a):
    sys.argv = ["build_catalogue"] + a.roots + ["-o", a.out]
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.join(here, "tools"))
    import build_catalogue
    build_catalogue.main()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="stepfr", description="STEP (AP203/AP214) feature interpreter")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("interpret")
    p.add_argument("step")
    p.add_argument("-o", "--out", default="out")
    p.add_argument("--catalogue")
    p.add_argument("--allow-pending", action="store_true",
                   help="also write review copies of pending parts, bannered NOT FOR MANUFACTURE")
    p.set_defaults(fn=cmd_interpret)
    p = sub.add_parser("validate", help="validate STEP [STEP ...] NC_DIR")
    p.add_argument("paths", nargs="+", metavar="STEP... NC_DIR")
    p.add_argument("-o", "--out", default="out")
    p.add_argument("--catalogue")
    p.set_defaults(fn=cmd_validate)
    p = sub.add_parser("catalogue")
    p.add_argument("roots", nargs="+")
    p.add_argument("-o", "--out", default="catalogue/sections.json")
    p.set_defaults(fn=cmd_catalogue)
    a = ap.parse_args(argv)
    if not getattr(a, "fn", None):
        ap.print_help()
        return 2
    a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
