"""Score every triage arm on the labelled sample and draw the cost/accuracy figure.
usage: analyze.py <small csv name>   (small.csv = whole-file prompt, small_fn.csv = function-level prompt)"""
import json, sys
import numpy as np, pandas as pd, matplotlib
matplotlib.use("Agg"); import matplotlib.pyplot as plt
from common import ROOT

SMALL = sys.argv[1] if len(sys.argv) > 1 else "small_fn.csv"
s = pd.read_csv(ROOT / "data" / "sample.csv").merge(pd.read_csv(ROOT / "data" / SMALL), on="id") \
      .merge(pd.read_csv(ROOT / "data" / "strong.csv"), on="id", how="inner")   # drops the Haiku calls that failed 3x
y = (s.label == "TP").values
cost_per_call = s.cost_usd.mean()


def m(pred, sent=None):
    pred = np.asarray(pred); tp = (pred & y).sum(); fp = (pred & ~y).sum(); fn = (~pred & y).sum()
    prec = tp / max(tp + fp, 1); rec = tp / max(tp + fn, 1)
    sent = np.zeros(len(y), bool) if sent is None else np.asarray(sent)
    return dict(accuracy=round(float((pred == y).mean()), 3), f1=round(float(2 * prec * rec / max(prec + rec, 1e-9)), 3),
                real_leaks_dismissed=int(fn), false_alarms_kept=int(fp),
                share_sent_to_haiku=round(float(sent.mean()), 3),
                haiku_usd_per_100=round(float(sent.mean() * cost_per_call * 100), 3))


small = (s.small_verdict == "TP").values; strong = (s.strong_verdict == "TP").values
arms = {"SVF only (keep every warning)": m(np.ones(len(y), bool)),
        "Warning-kind rule (NeverFree=real, PartialLeak=false)": m((s.kind == "NeverFree").values),
        "Qwen2.5-Coder-1.5B only (local)": m(small),
        "Claude Haiku only": m(strong, np.ones(len(y), bool))}


def router(tau, conf=None):
    conf = s.small_conf.values if conf is None else conf
    sent = conf < tau
    return np.where(sent, strong, small), sent


# Threshold chosen by 5-fold CV: smallest tau whose training-fold accuracy is within 0.02 of Haiku-only.
rng = np.random.default_rng(0); folds = rng.permutation(len(y)) % 5
taus = np.unique(np.r_[0.0, s.small_conf.values, 1.01])
pred_cv, sent_cv, chosen = np.zeros(len(y), bool), np.zeros(len(y), bool), []
for k in range(5):
    tr, te = folds != k, folds == k
    target = (strong[tr] == y[tr]).mean() - 0.02
    ok = [t for t in taus if (np.where(s.small_conf.values[tr] < t, strong[tr], small[tr]) == y[tr]).mean() >= target]
    t = min(ok) if ok else 1.01; chosen.append(float(t))
    p, se = router(t); pred_cv[te] = p[te]; sent_cv[te] = se[te]
arms["Router: escalate when 1.5B confidence is low (tau by 5-fold CV)"] = m(pred_cv, sent_cv)
meta_sent = (s.kind == "PartialLeak").values
arms["Router: escalate on SVF metadata (PartialLeak -> Haiku, NeverFree kept)"] = m(np.where(meta_sent, strong, True), meta_sent)
inter_sent = (s.interprocedural == 1).values
arms["Router: escalate inter-procedural flows only (1.5B for the rest)"] = m(np.where(inter_sent, strong, small), inter_sent)

curve = []
for t in taus:
    p, se = router(t); curve.append(dict(tau=float(t), share=float(se.mean()), acc=float((p == y).mean())))
cv = pd.DataFrame(curve)
pos, neg = s.small_p_tp[y], s.small_p_tp[~y]
auc = float(np.mean([(a > b) + 0.5 * (a == b) for a in pos for b in neg]))
out = dict(n=int(len(y)), real=int(y.sum()), false=int((~y).sum()), small_file=SMALL, haiku_mean_usd_per_call=round(float(cost_per_call), 5),
           haiku_total_usd=round(float(s.cost_usd.sum()), 3), small_auc_p_tp=round(auc, 3),
           small_conf_range=[round(float(s.small_conf.min()), 3), round(float(s.small_conf.max()), 3)],
           haiku_conf_values=s.strong_conf.value_counts().to_dict(), cv_taus=chosen, arms=arms)
json.dump(out, open(ROOT / "results" / "metrics.json", "w"), indent=1, default=str)
pd.DataFrame([dict(arm=k, **v) for k, v in arms.items()]).to_csv(ROOT / "results" / "metrics_table.csv", index=False)
print(json.dumps({k: v for k, v in out.items() if k != "arms"}, indent=1, default=str))
print(pd.DataFrame([dict(arm=k[:60], **v) for k, v in arms.items()]).to_string(index=False))

fig, ax = plt.subplots(figsize=(7.5, 4.6))
ax.plot(cv.share * 100, cv.acc, color="#4c72b0", lw=1.5, label="confidence router, all thresholds")
mk = {"SVF only": ("s", "#8c8c8c"), "Warning-kind": ("D", "#937860"), "Qwen2.5": ("v", "#dd8452"), "Claude Haiku only": ("^", "#c44e52"),
      "Router: escalate when": ("o", "#4c72b0"), "Router: escalate on SVF": ("P", "#55a868"), "Router: escalate inter": ("X", "#8172b3")}
for k, v in arms.items():
    sym, col = next(val for key, val in mk.items() if k.startswith(key))
    ax.scatter(v["share_sent_to_haiku"] * 100, v["accuracy"], marker=sym, color=col, s=70, zorder=3, label=k)
ax.set_xlabel("% of warnings sent to Claude Haiku (cost)"); ax.set_ylabel(f"triage accuracy (n = {len(y)}, half real leaks)")
ax.set_ylim(0.4, 1.02); ax.legend(fontsize=6.3, loc="lower right"); ax.grid(alpha=0.3)
ax.set_title("Triage of SVF Saber leak warnings on Juliet CWE-401", fontsize=10)
fig.tight_layout(); fig.savefig(ROOT / "results" / "cost_vs_accuracy.png", dpi=150)
