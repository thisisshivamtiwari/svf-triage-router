"""Follow-up (23 Dec 2026): confidence from repeated samples instead of self-report.
Each warning gets K sampled answers (short reasoning, then "Verdict: TP|FP"); the share of samples that agree
with the majority is the confidence. Local open models only (see README, Follow-up plan). Resumes from its output.
usage: sample_conf.py <model key> <run> [--limit N] [--k K] [--max-tokens T] [--repo HF_REPO] [--out FILE] [--view file|fn]
       -> results/v2/samples_<model key>_run<run>.jsonl"""
import argparse, json, re, sys, time
import mlx.core as mx
from mlx_lm import load, stream_generate
from mlx_lm.models.cache import make_prompt_cache, can_trim_prompt_cache, trim_prompt_cache
from mlx_lm.sample_utils import make_sampler
from common import ROOT, PROMPT, PROMPT_VIEW, neutral_function_view

MODELS = {"coder-1.5b": "mlx-community/Qwen2.5-Coder-1.5B-Instruct-4bit",
          "qwen3-4b": "mlx-community/Qwen3-4B-4bit"}
K, TEMP, TOP_P, MAX_TOKENS = 5, 0.8, 0.95, 384
SYSTEM = "You triage static-analysis warnings for C code."
ASK = ("\n\nThink it through briefly (a few sentences at most), then end with a last line that is exactly "
       "`Verdict: TP` or `Verdict: FP`.")
VERDICT = re.compile(r"verdict\W*(TP|FP)\b", re.I)


def parse(text):
    m = VERDICT.findall(text)
    return m[-1].upper() if m else "none"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model"); ap.add_argument("run", type=int)
    ap.add_argument("--limit", type=int); ap.add_argument("--k", type=int, default=K)
    ap.add_argument("--max-tokens", type=int, default=MAX_TOKENS)
    ap.add_argument("--repo"); ap.add_argument("--out")
    ap.add_argument("--view", choices=["file", "fn"], default="file", help="fn = follow-up 2, flagged function only")
    a = ap.parse_args()
    out = ROOT / (a.out or f"results/v2/samples_{a.model}_run{a.run}.jsonl")
    out.parent.mkdir(parents=True, exist_ok=True)
    done = {json.loads(l)["id"] for l in open(out)} if out.exists() else set()
    items = [json.loads(l) for l in open(ROOT / "data" / "prompts.jsonl")]
    sample_ids = {l.split(",")[0] for l in open(ROOT / "data" / "strong.csv")}   # the 198 scored warnings
    items = [(i, x) for i, x in enumerate(items) if x["id"] in sample_ids and x["id"] not in done][:a.limit]
    print(f"{a.model} run {a.run}: {len(items)} to do", file=sys.stderr, flush=True)
    if not items:
        return
    model, tok = load(a.repo or MODELS[a.model])
    sampler = make_sampler(temp=TEMP, top_p=TOP_P)
    for i, x in items:
        t0 = time.time()
        user = (PROMPT_VIEW.format(code=neutral_function_view(x["code"])) if a.view == "fn" else PROMPT.format(code=x["code"])) + ASK
        msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
        ids = tok.apply_chat_template(msgs, add_generation_prompt=True, enable_thinking=False)
        # Read the prompt once into a cache and roll it back after each sample.
        cache = make_prompt_cache(model)
        reuse = can_trim_prompt_cache(cache)
        if reuse:
            model(mx.array(ids[:-1])[None], cache=cache); mx.eval([c.state for c in cache])
            base = cache[0].offset
        samples = []
        for k in range(a.k):
            mx.random.seed(100_000 * a.run + 100 * i + k)
            if not reuse:
                cache = make_prompt_cache(model)
            text, n = "", 0
            for r in stream_generate(model, tok, ids[-1:] if reuse else ids, max_tokens=a.max_tokens,
                                     sampler=sampler, prompt_cache=cache):
                text += r.text; n = r.generation_tokens
            if reuse:
                trim_prompt_cache(cache, cache[0].offset - base)
            samples.append(dict(verdict=parse(text), tokens=n, text=text.strip()))
        votes = [s["verdict"] for s in samples]
        row = dict(id=x["id"], model=a.model, run=a.run, k=a.k, prompt_tokens=len(ids), votes=votes,
                   seconds=round(time.time() - t0, 1), samples=samples)
        with open(out, "a") as f:
            f.write(json.dumps(row) + "\n")
        print(x["id"], votes, row["seconds"], file=sys.stderr, flush=True)


if __name__ == "__main__":
    main()
