"""Triage SVF leak warnings with (a) a local 1.5B coder model and (b) Claude Haiku via the Claude Code CLI.

usage: triage.py small   -> data/small.csv (verdict + confidence from next-token probabilities)
       triage.py strong  -> data/strong.csv (verdict + self-reported confidence, cost per call)
"""
import csv, json, os, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from common import ROOT, JROOT, anonymise, PROMPT

SAMPLE = ROOT / "data" / "sample.csv"


def rows():
    return list(csv.DictReader(open(SAMPLE)))


def small():
    import mlx.core as mx
    from mlx_lm import load
    model, tok = load("mlx-community/Qwen2.5-Coder-1.5B-Instruct-4bit")
    ids = {v: tok.encode(v, add_special_tokens=False) for v in ("TP", "FP")}
    assert all(len(x) == 1 for x in ids.values()), ids
    out = []
    for i, r in enumerate(rows()):
        code = anonymise(JROOT / r["file"], int(r["line"]), r["kind"])
        msgs = [{"role": "system", "content": "You triage static-analysis warnings. Answer with exactly one token: TP or FP."},
                {"role": "user", "content": PROMPT.format(code=code) + "\n\nAnswer TP or FP."}]
        p = tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False)
        x = mx.array(tok.encode(p, add_special_tokens=False))[None]
        logits = model(x)[0, -1].astype(mx.float32)
        lp = logits - mx.logsumexp(logits)
        a, b = lp[ids["TP"][0]].item(), lp[ids["FP"][0]].item()
        import math
        ptp = math.exp(a) / (math.exp(a) + math.exp(b))
        out.append(dict(id=r["id"], small_verdict="TP" if ptp >= 0.5 else "FP", small_p_tp=round(ptp, 4),
                        small_conf=round(max(ptp, 1 - ptp), 4), mass_on_two=round(math.exp(a) + math.exp(b), 4)))
        if i % 20 == 0:
            print(i, out[-1], file=sys.stderr, flush=True)
    write("small.csv", out)


def ask_haiku(r):
    code = anonymise(JROOT / r["file"], int(r["line"]), r["kind"])
    prompt = PROMPT.format(code=code) + '\n\nReply with JSON only: {"verdict": "TP" or "FP", "confidence": number between 0 and 1}'
    for attempt in range(3):
        try:
            p = subprocess.run(["claude", "-p", "--model", "haiku", "--tools", "", "--strict-mcp-config",
                                "--setting-sources", "", "--no-session-persistence", "--output-format", "json",
                                "--system-prompt", "You triage static-analysis warnings for C code. Output only JSON."],
                               input=prompt, capture_output=True, text=True, timeout=600,
                               env=dict(os.environ, MAX_THINKING_TOKENS="0"), cwd=str(ROOT / "data"))
            d = json.loads(p.stdout)
            txt = d["result"].strip().strip("`").removeprefix("json").strip()
            j = json.loads(txt[txt.find("{"): txt.rfind("}") + 1])
            return dict(id=r["id"], strong_verdict=j["verdict"].upper(), strong_conf=float(j["confidence"]),
                        cost_usd=d.get("total_cost_usd", 0), in_tok=d["usage"]["input_tokens"],
                        out_tok=d["usage"]["output_tokens"])
        except Exception as e:
            print("retry", r["id"], attempt, repr(e)[:200], file=sys.stderr, flush=True)
            time.sleep(20)
    return dict(id=r["id"], strong_verdict="ERR", strong_conf="", cost_usd=0, in_tok=0, out_tok=0)


def strong():
    cache = ROOT / "data" / "strong_raw.jsonl"
    done = {json.loads(l)["id"] for l in open(cache)} if cache.exists() else set()
    todo = [r for r in rows() if r["id"] not in done]
    print(f"{len(todo)} to ask", file=sys.stderr)
    with ThreadPoolExecutor(int(os.environ.get("PAR", "5"))) as ex, open(cache, "a") as f:
        for k, res in enumerate(ex.map(ask_haiku, todo)):
            f.write(json.dumps(res) + "\n"); f.flush()
            print(k, res, file=sys.stderr, flush=True)
    out = [json.loads(l) for l in open(cache)]
    write("strong.csv", [o for o in out if o["strong_verdict"] != "ERR"])


def write(name, out):
    with open(ROOT / "data" / name, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader(); w.writerows(out)


if __name__ == "__main__":
    {"small": small, "strong": strong}[sys.argv[1]]()
