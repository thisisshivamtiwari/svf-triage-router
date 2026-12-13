"""Stratified sample of SVF warnings: 100 TP + 100 FP, at most 1 warning per (case, label)."""
import csv, random
from common import ROOT
random.seed(13)
w = list(csv.DictReader(open(ROOT / "data" / "svf_warnings.csv")))
out = []
for lab in ("TP", "FP"):
    pool = [r for r in w if r["label"] == lab]
    random.shuffle(pool)
    seen, pick = set(), []
    for r in pool:
        if r["case"] in seen:
            continue
        seen.add(r["case"]); pick.append(r)
        if len(pick) == 100:
            break
    out += pick
random.shuffle(out)
for i, r in enumerate(out):
    r["id"] = f"w{i:03d}"
    v = int(r["case"].rsplit("_", 1)[-1])
    r["interprocedural"] = int(v >= 21)  # Juliet flow variants >= 21 pass data across functions
with open(ROOT / "data" / "sample.csv", "w", newline="") as f:
    cw = csv.DictWriter(f, fieldnames=["id", "case", "file", "kind", "line", "function", "label", "interprocedural"])
    cw.writeheader(); cw.writerows(out)
import collections
print(len(out), collections.Counter((r["label"], r["kind"], r["interprocedural"]) for r in out))
