"""Follow-up (23 Dec 2026): score the repeated-sample runs against the measures fixed in the README plan.
usage: analyze_v2.py [results dir]   -> <dir>/metrics_v2.json, <dir>/metrics_v2_table.csv, <dir>/agreement_router.png
Reads <dir>/samples_<model>_run<run>.jsonl. Haiku answers are the 13 Dec ones (data/strong.csv); no new Claude calls."""
import json, sys
from pathlib import Path
import numpy as np, pandas as pd, matplotlib
matplotlib.use("Agg"); import matplotlib.pyplot as plt
from common import ROOT

RES = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "results" / "v2"
B, SEED = 5000, 23
s = pd.read_csv(ROOT / "data" / "sample.csv").merge(pd.read_csv(ROOT / "data" / "strong.csv"), on="id", how="inner")
y = (s.label == "TP").values
strong = (s.strong_verdict == "TP").values
cost_per_call = s.cost_usd.mean()
rng = np.random.default_rng(SEED)
idx = rng.integers(0, len(y), size=(B, len(y)))


def ci(a):
    return [round(float(x), 3) for x in np.percentile(a, [2.5, 97.5])]


def auc(score, target):
    pos, neg = score[target], score[~target]
    if len(pos) == 0 or len(neg) == 0:
        return float("nan")
    return float(((pos[:, None] > neg[None, :]) + 0.5 * (pos[:, None] == neg[None, :])).mean())


def auc_ci(score, target):
    vals = [auc(score[i], target[i]) for i in idx[:1000]]
    return ci(np.array([v for v in vals if v == v]))


def load(path):
    d = {r["id"]: r for r in map(json.loads, open(path))}
    tp = np.array([d[i]["votes"].count("TP") for i in s.id]); fp = np.array([d[i]["votes"].count("FP") for i in s.id])
    k = np.array([d[i]["k"] for i in s.id])
    verdict = np.where(tp > fp, "TP", np.where(fp > tp, "FP", "abstain"))
    return dict(tp=tp, fp=fp, k=k, verdict=verdict, conf=np.maximum(tp, fp) / k, p_tp=tp / k,
                none_share=float(1 - (tp + fp).sum() / k.sum()))


def cv_router(conf, small_pred, small_ok):
    """Same rule as analyze.py: smallest tau whose training-fold accuracy is within 0.02 of Haiku-only."""
    folds = np.random.default_rng(0).permutation(len(y)) % 5
    taus = np.unique(np.r_[0.0, conf, 1.01])
    pred, sent = np.zeros(len(y), bool), np.zeros(len(y), bool)
    for f in range(5):
        tr, te = folds != f, folds == f
        target = (strong[tr] == y[tr]).mean() - 0.02
        ok = [t for t in taus if (np.where((conf[tr] < t) | ~small_ok[tr], strong[tr], small_pred[tr]) == y[tr]).mean() >= target]
        t = min(ok) if ok else 1.01
        se = (conf < t) | ~small_ok
        pred[te] = np.where(se, strong, small_pred)[te]; sent[te] = se[te]
    return pred, sent


runs = {p.stem.removeprefix("samples_"): load(p) for p in sorted(RES.glob("samples_*_run*.jsonl"))
        if sum(1 for _ in open(p)) == len(s)}
out = dict(n=int(len(y)), resamples=B, complete_runs=sorted(runs), haiku_only=dict(
    accuracy=round(float((strong == y).mean()), 3), ci95=ci((strong == y).astype(float)[idx].mean(1)),
    real_leaks_dismissed=int((y & ~strong).sum()), false_alarms_kept=int((~y & strong).sum())), runs={})
table, curves = [], {}
for name, r in runs.items():
    valid = r["verdict"] != "abstain"
    pred = r["verdict"] == "TP"
    correct = (pred == y) & valid
    acc = correct.astype(float)
    p_router, sent = cv_router(r["conf"], pred, valid)
    rc = (p_router == y).astype(float)
    hc = (strong == y).astype(float)
    m = dict(
        accuracy=round(float(acc.mean()), 3), accuracy_ci95=ci(acc[idx].mean(1)),
        share_tp=round(float(pred.mean()), 3), share_abstain=round(float((~valid).mean()), 3),
        share_unparsed_samples=round(r["none_share"], 3),
        collapsed_to_one_class=bool(max(pred.mean(), (r["verdict"] == "FP").mean()) >= 0.95),
        conf_values=pd.Series(r["conf"]).round(2).value_counts().sort_index().to_dict(),
        auc_conf_for_correct=round(auc(r["conf"], correct), 3), auc_conf_for_correct_ci95=auc_ci(r["conf"], correct),
        auc_p_tp_for_label=round(auc(r["p_tp"], y), 3), auc_p_tp_for_label_ci95=auc_ci(r["p_tp"], y),
        router=dict(accuracy=round(float(rc.mean()), 3), share_sent_to_haiku=round(float(sent.mean()), 3),
                    haiku_usd_per_100=round(float(sent.mean() * cost_per_call * 100), 3),
                    diff_vs_haiku_only=round(float((rc - hc).mean()), 3), diff_ci95=ci((rc - hc)[idx].mean(1)),
                    real_leaks_dismissed=int((y & ~p_router).sum()), false_alarms_kept=int((~y & p_router).sum())))
    # added after the results were in, so descriptive only: no tuning, escalate unless all 5 samples agree
    un = (r["conf"] < 1) | ~valid
    p_un = np.where(un, strong, pred); uc = (p_un == y).astype(float)
    m["unanimous_rule_post_hoc"] = dict(
        accuracy=round(float(uc.mean()), 3), share_sent_to_haiku=round(float(un.mean()), 3),
        haiku_usd_per_100=round(float(un.mean() * cost_per_call * 100), 3),
        diff_vs_haiku_only=round(float((uc - hc).mean()), 3), diff_ci95=ci((uc - hc)[idx].mean(1)),
        real_leaks_dismissed=int((y & ~p_un).sum()), false_alarms_kept=int((~y & p_un).sum()))
    out["runs"][name] = m
    table.append(dict(run=name, accuracy=m["accuracy"], ci95=m["accuracy_ci95"], share_tp=m["share_tp"],
                      auc_conf_correct=m["auc_conf_for_correct"], auc_ci95=m["auc_conf_for_correct_ci95"],
                      router_acc=m["router"]["accuracy"], sent=m["router"]["share_sent_to_haiku"],
                      router_minus_haiku=m["router"]["diff_vs_haiku_only"], diff_ci95=m["router"]["diff_ci95"]))
    curves[name] = [(float(((r["conf"] < t) | ~valid).mean()), float((np.where((r["conf"] < t) | ~valid, strong, pred) == y).mean()))
                    for t in np.unique(np.r_[0.0, r["conf"], 1.01])]

out["repeat_runs"] = {}
for model in sorted({n.rsplit("_run", 1)[0] for n in runs}):
    if f"{model}_run0" in runs and f"{model}_run1" in runs:
        a, b = runs[f"{model}_run0"], runs[f"{model}_run1"]
        out["repeat_runs"][model] = dict(
            verdict_flip_share=round(float((a["verdict"] != b["verdict"]).mean()), 3),
            accuracy_run0=out["runs"][f"{model}_run0"]["accuracy"], accuracy_run1=out["runs"][f"{model}_run1"]["accuracy"],
            conf_correlation=round(float(np.corrcoef(a["conf"], b["conf"])[0, 1]), 3) if a["conf"].std() and b["conf"].std() else None)

RES.mkdir(parents=True, exist_ok=True)
json.dump(out, open(RES / "metrics_v2.json", "w"), indent=1, default=str)
pd.DataFrame(table).to_csv(RES / "metrics_v2_table.csv", index=False)
print(json.dumps(out, indent=1, default=str))

if curves:
    fig, ax = plt.subplots(figsize=(7.5, 4.6))
    for name, c in curves.items():
        c = sorted(c); ax.plot([x * 100 for x, _ in c], [v for _, v in c], marker=".", lw=1.2, label=f"{name}: agreement router, all thresholds")
    ax.axhline(out["haiku_only"]["accuracy"], color="#c44e52", ls="--", lw=1, label="Claude Haiku only (13 Dec answers)")
    ax.set_xlabel("% of warnings sent to Claude Haiku (cost)"); ax.set_ylabel(f"triage accuracy (n = {len(y)})")
    ax.set_ylim(0.4, 1.0); ax.grid(alpha=0.3); ax.legend(fontsize=7, loc="lower right")
    ax.set_title("Routing on agreement across 5 sampled answers (local models)", fontsize=10)
    fig.tight_layout(); fig.savefig(RES / "agreement_router.png", dpi=150)
