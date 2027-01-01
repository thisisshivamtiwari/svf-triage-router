"""Follow-up 2 (1 Jan 2027): paired comparison of the function view (results/v3) with the whole-file runs of
23 Dec (results/v2), same model and seeds, plus the split by intra- vs inter-procedural warnings.
usage: compare_v3.py  -> results/v3/compare_v3.json"""
import json
import numpy as np, pandas as pd
from common import ROOT

s = pd.read_csv(ROOT / "data" / "sample.csv").merge(pd.read_csv(ROOT / "data" / "strong.csv"), on="id", how="inner")
y = (s.label == "TP").values
inter = s.interprocedural.astype(int).values.astype(bool)
rng = np.random.default_rng(23)
idx = rng.integers(0, len(y), size=(5000, len(y)))


def verdicts(path):
    d = {r["id"]: r["votes"] for r in map(json.loads, open(path))}
    tp = np.array([d[i].count("TP") for i in s.id]); fp = np.array([d[i].count("FP") for i in s.id])
    return np.where(tp > fp, "TP", np.where(fp > tp, "FP", "abstain"))


def ok(v):
    return (v == np.where(y, "TP", "FP"))


out = {}
for run in (0, 1):
    f, w = ROOT / f"results/v3/samples_qwen3-4b-fn_run{run}.jsonl", ROOT / f"results/v2/samples_qwen3-4b_run{run}.jsonl"
    if not f.exists():
        continue
    vf, vw = verdicts(f), verdicts(w)
    d = ok(vf).astype(float) - ok(vw).astype(float)
    boot = d[idx].mean(1)
    sub = {}
    for name, m in (("intra", ~inter), ("inter", inter)):
        sub[name] = dict(n=int(m.sum()), acc_fn=round(float(ok(vf)[m].mean()), 3), acc_file=round(float(ok(vw)[m].mean()), 3),
                         leaks_dismissed_fn=int(((vf != "TP") & y & m).sum()), leaks_dismissed_file=int(((vw != "TP") & y & m).sum()))
    out[f"run{run}"] = dict(acc_fn=round(float(ok(vf).mean()), 3), acc_file=round(float(ok(vw).mean()), 3),
                            paired_diff=round(float(d.mean()), 3), paired_diff_ci=[round(float(x), 3) for x in np.percentile(boot, [2.5, 97.5])],
                            fp_share_fn=round(float((vf == "FP").mean()), 3), tp_share_fn=round(float((vf == "TP").mean()), 3),
                            abstain_fn=int((vf == "abstain").sum()), verdict_changed_vs_file=int((vf != vw).sum()), by_kind=sub)
(ROOT / "results/v3").mkdir(parents=True, exist_ok=True)
json.dump(out, open(ROOT / "results/v3/compare_v3.json", "w"), indent=2)
print(json.dumps(out, indent=2))
