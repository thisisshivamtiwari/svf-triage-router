"""Small-model triage on the function-level view. usage: small_fn.py [N]  -> data/small_fn.csv"""
import csv, math, sys
import mlx.core as mx
from mlx_lm import load
from common import ROOT, JROOT, function_view, PROMPT_FN

N = int(sys.argv[1]) if len(sys.argv) > 1 else 10**9
model, tok = load("mlx-community/Qwen2.5-Coder-1.5B-Instruct-4bit")
ids = {v: tok.encode(v, add_special_tokens=False)[0] for v in ("TP", "FP")}
out = []
for i, r in enumerate(list(csv.DictReader(open(ROOT / "data" / "sample.csv")))[:N]):
    code = function_view(JROOT / r["file"], int(r["line"]), r["kind"])
    msgs = [{"role": "system", "content": "You triage static-analysis warnings. Answer with exactly one token: TP or FP."},
            {"role": "user", "content": PROMPT_FN.format(code=code) + "\n\nAnswer TP or FP."}]
    p = tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False)
    logits = model(mx.array(tok.encode(p, add_special_tokens=False))[None])[0, -1].astype(mx.float32)
    lp = logits - mx.logsumexp(logits)
    a, b = math.exp(lp[ids["TP"]].item()), math.exp(lp[ids["FP"]].item())
    ptp = a / (a + b)
    out.append(dict(id=r["id"], small_verdict="TP" if ptp >= 0.5 else "FP", small_p_tp=round(ptp, 4),
                    small_conf=round(max(ptp, 1 - ptp), 4), mass_on_two=round(a + b, 4)))
with open(ROOT / "data" / ("small_fn.csv" if N > 10**8 else "small_fn_probe.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(out[0])); w.writeheader(); w.writerows(out)
