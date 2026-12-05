"""Run the interpreter over every STEP file in a folder and record each solid's status.

    python3 tools/sweep.py [FOLDER] [--catalogue cat.json] [-o sweep.csv]

FOLDER defaults to $STEPFR_SAMPLES. Run twice with different catalogues and compare
the CSVs (file, solid) to see which solids moved between Pending and ready.
"""
import argparse
import csv
import glob
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from stepfr import catalogue, pipeline  # noqa: E402

DEFAULT = os.environ.get("STEPFR_SAMPLES")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", nargs="?", default=DEFAULT)
    ap.add_argument("--catalogue")
    ap.add_argument("-o", "--out", default=os.path.join(ROOT, "out", "sweep.csv"))
    a = ap.parse_args()
    if not a.folder:
        raise SystemExit("give a folder of STEP files (or set STEPFR_SAMPLES)")
    cat = catalogue.Catalogue.load(a.catalogue)
    files = sorted((f for f in glob.glob(os.path.join(a.folder, "**", "*"), recursive=True)
                    if f.lower().endswith((".stp", ".step"))), key=os.path.getsize)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", newline="") as fo:
        w = csv.writer(fo)
        w.writerow(["file", "solid", "status", "shape", "code", "designation", "product", "catalogueStatus",
                    "worstDeviation", "attentionCodes", "catalogueReason", "catalogueNotes", "alternatives"])
        for f in files:
            t = time.time()
            rel = os.path.relpath(f, a.folder)
            try:
                models = pipeline.interpret_file(f, cat)
            except Exception as e:      # a file that will not read is reported, not skipped
                w.writerow([rel, "", "file error", "", "", "", "", "", "", "crash", repr(e)[:200], "", ""])
                print("%-60s ERROR %r" % (rel[:60], e), flush=True)
                continue
            for m in models:
                st = m.get("stock", {})
                att = m.get("attention", [])
                w.writerow([rel, m["part"]["solidEntityId"], m["status"], st.get("shape"), st.get("code"),
                            st.get("designation"), st.get("catalogueProduct"), st.get("catalogueStatus"),
                            max([abs(v) for v in (st.get("deviationsMm") or {}).values()] or [""]),
                            " ".join(sorted(set(x["code"] for x in att))),
                            " | ".join(x["message"] for x in att if x["code"] == "catalogue")[:300],
                            " | ".join(st.get("catalogueNotes") or []),
                            " ".join(st.get("catalogueAlternatives") or [])])
            print("%-60s %5d solids %6.1fs" % (rel[:60], len(models), time.time() - t), flush=True)


if __name__ == "__main__":
    main()
