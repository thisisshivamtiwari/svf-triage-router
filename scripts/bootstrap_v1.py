"""Follow-up (23 Dec 2026): 95% bootstrap intervals for the 13 Dec arms, with no new model calls.
Resamples the 198 warnings 5,000 times. The confidence router is left out: its threshold is chosen by
cross-validation inside analyze.py, so a plain resample of its predictions would understate its spread.
usage: bootstrap_v1.py   -> results/v2/bootstrap_v1.json"""
import json
import numpy as np, pandas as pd
from common import ROOT

B, SEED = 5000, 23
s = pd.read_csv(ROOT / "data" / "sample.csv").merge(pd.read_csv(ROOT / "data" / "small.csv"), on="id") \
      .merge(pd.read_csv(ROOT / "data" / "strong.csv"), on="id", how="inner")
y = (s.label == "TP").values
small = (s.small_verdict == "TP").values
strong = (s.strong_verdict == "TP").values
meta_sent = (s.kind == "PartialLeak").values
inter_sent = (s.interprocedural == 1).values
arms = {
    "SVF only (keep every warning)": np.ones(len(y), bool),
    "Qwen2.5-Coder-1.5B only": small,
    "Claude Haiku only": strong,
    "Router: PartialLeak -> Haiku, NeverFree kept": np.where(meta_sent, strong, True),
    "Router: inter-procedural -> Haiku, rest 1.5B": np.where(inter_sent, strong, small),
    "Reference: warning-kind rule (NeverFree = real)": (s.kind == "NeverFree").values,
}
correct = {k: (v == y).astype(float) for k, v in arms.items()}

rng = np.random.default_rng(SEED)
idx = rng.integers(0, len(y), size=(B, len(y)))


def ci(a):
    lo, hi = np.percentile(a, [2.5, 97.5])
    return [round(float(lo), 3), round(float(hi), 3)]


out = dict(n=int(len(y)), resamples=B, seed=SEED, arms={})
for k, c in correct.items():
    out["arms"][k] = dict(accuracy=round(float(c.mean()), 3), ci95=ci(c[idx].mean(1)))
base = correct["Claude Haiku only"]
out["paired_vs_haiku_only"] = {}
for k in ("Router: PartialLeak -> Haiku, NeverFree kept", "Router: inter-procedural -> Haiku, rest 1.5B"):
    d = (correct[k] - base)[idx].mean(1)
    out["paired_vs_haiku_only"][k] = dict(diff=round(float((correct[k] - base).mean()), 3), ci95=ci(d),
                                         share_resamples_below_zero=round(float((d <= 0).mean()), 4))
(ROOT / "results" / "v2").mkdir(parents=True, exist_ok=True)
json.dump(out, open(ROOT / "results" / "v2" / "bootstrap_v1.json", "w"), indent=1)
print(json.dumps(out, indent=1))
