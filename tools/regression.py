"""Regression gate over the paired STEP + NC1 jobs.

    python3 tools/regression.py

Fails (exit 1) if any job's match rate drops below its recorded floor, or if any
part is ever reported MIRRORED - a mirrored part is scrap that looks right.
Raise a floor when a change improves it; never lower one without a reason
written next to it.
"""
import collections
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from stepfr import catalogue, pipeline, validate  # noqa: E402

# Paired jobs are listed in tools/jobs.local.json (not in git: job data is client data).
# See tools/jobs.example.json for the shape. "slow" jobs run only with --all.
JOBS_FILE = os.path.join(ROOT, "tools", "jobs.local.json")


def load_jobs():
    if not os.path.exists(JOBS_FILE):
        raise SystemExit("no %s: copy tools/jobs.example.json and point it at your paired jobs" % JOBS_FILE)
    with open(JOBS_FILE) as f:
        return json.load(f)["jobs"]


def main():
    cat = catalogue.Catalogue.load()
    failed = False
    jobs = [j for j in load_jobs() if "--all" in sys.argv or not j.get("slow")]
    for j in jobs:
        name, step_glob, nc_dir, floor = j["name"], j["step_glob"], j["nc_dir"], j["floor"]
        steps = sorted(glob.glob(os.path.join(ROOT, step_glob)))
        if not steps:
            print("SKIP %s: no STEP files (unzip the job into data/)" % name)
            continue
        models = []
        for s in steps:
            models.extend(pipeline.interpret_file(s, cat))
        ncs = glob.glob(os.path.join(ROOT, nc_dir, "**", "*.nc1"), recursive=True)
        rows = validate.validate(models, ncs)
        res = collections.Counter(r["result"] for r in rows)
        comparable = sum(v for k, v in res.items() if not k.startswith(("no STEP", "not comparable")))
        rate = res["match"] / float(comparable or 1)
        mirrored = res.get("MIRRORED", 0)
        ok = rate >= floor and mirrored == 0
        failed |= not ok
        print("%-5s %s: %d/%d = %.1f%% (floor %.0f%%), mirrored %d" % (
            "PASS" if ok else "FAIL", name, res["match"], comparable, 100 * rate, 100 * floor, mirrored))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
