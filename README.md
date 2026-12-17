# svf-triage-router

Static analysers find real bugs but also raise many false alarms, and someone has to triage them.
An LLM can help with that, but a strong model costs money on every warning. This is a one-day
pilot of the obvious idea: let a small local model triage the easy warnings and escalate the
rest to a stronger model. I tested it on memory-leak warnings from SVF.

I built it before applying to Prof Yulei Sui's UNSW Taste of Research project *"Agentic Software
Engineering for Code Analysis and Verification"*. The closest recent work from his group is APG
(Zhong, Zhang, Sui and Cheng, *Agentic Static-Analysis Infrastructure on LLVM-IR Graph Databases*,
arXiv:2611.02349), which exposes SVF analyses as small capabilities that LLM agents can query.
This pilot looks at the other direction: an LLM reading SVF's output, and how much of that
reading needs a strong model.

## Setup

- **Analyser.** SVF's Saber leak checker (`saber -leak`), from a prebuilt macOS arm64 SVF build,
  on LLVM bitcode compiled with Apple clang 21 (`-O0 -g`, optnone disabled).
- **Cases.** All 628 single-file C test cases in Juliet C/C++ 1.3, CWE-401 (memory leak).
  - Saber raised 834 warnings: 414 in `bad` functions and 420 in `good` functions.
  - A warning counts as a real leak (TP) if the flagged allocation sits in a Juliet `bad`
    function, and as a false positive (FP) if it sits in a `good` one.
  - Saber flagged the bad function in 408 of the 628 cases (65%).
- **Sample.** 100 TP and 100 FP warnings, at most one per case and label, seed 13
  (`scripts/make_sample.py`). Two Haiku calls failed three times each and were dropped (both on
  false-positive warnings), leaving **n = 198 (100 real, 98 false)**.
- **What the models see.** The whole test-case file with comments, `main()` and every name
  containing bad/good/G2B/B2G removed, and the flagged line marked
  (`scripts/common.py`). Saber's warning kind (NeverFree or PartialLeak) is hidden on purpose
  (see Results).
- **Arms.**
  - **Small:** Qwen2.5-Coder-1.5B-Instruct (MLX 4-bit, local). P(TP) is read from the next-token
    probabilities of "TP" vs "FP", and confidence = max(P, 1 − P).
  - **Strong:** Claude Haiku through the Claude Code CLI, with JSON output and self-reported
    confidence. The cost per call is the CLI's reported API-equivalent cost.
  - **Routers:**
    - escalate when the small model's confidence is below τ, with τ picked by 5-fold
      cross-validation (the smallest τ that keeps accuracy within 2 points of Haiku-only);
    - escalate by SVF metadata (PartialLeak warnings go to Haiku, NeverFree warnings are kept);
    - escalate inter-procedural flows (Juliet variants 21 and up) and leave the rest to the small
      model.

## Results

| arm | accuracy | F1 | real leaks dismissed | false alarms kept | sent to Haiku | Haiku USD per 100 warnings |
|---|---|---|---|---|---|---|
| SVF only (keep every warning) | 0.505 | 0.671 | 0 | 98 | 0% | 0 |
| Qwen2.5-Coder-1.5B only | 0.495 | 0.000 | 100 | 0 | 0% | 0 |
| Claude Haiku only | 0.722 | 0.758 | 14 | 41 | 100% | 0.45 |
| Router: low 1.5B confidence → Haiku (τ by CV) | 0.702 | 0.735 | 18 | 41 | 97% | 0.44 |
| Router: PartialLeak → Haiku, NeverFree kept | 0.783 | 0.820 | 2 | 41 | 51% | 0.23 |
| Router: inter-procedural → Haiku, rest 1.5B | 0.556 | 0.267 | 84 | 4 | 12% | 0.05 |
| *Reference: warning-kind rule (NeverFree = real)* | *0.985* | *0.985* | *3* | *0* | *0%* | *0* |

![cost vs accuracy](results/cost_vs_accuracy.png)

What I take from this:

1. **The small model gave no usable signal.** Qwen2.5-Coder-1.5B called every one of the 198
   warnings a false positive. Its P(TP) ranks real leaks below false ones (AUC 0.43), and its
   confidence sits in a narrow 0.89–0.92 band. A confidence router built on it ends up sending
   97% of warnings to Haiku and does slightly worse than Haiku alone.
2. **Haiku alone reached 72% accuracy** at about USD 0.45 per 100 warnings. Its self-reported
   confidence was 0.95 on 197 of 198 calls, so it can't be used for routing either.
3. **The useful routing signal came from the analyser, not from either model.** Sending only
   PartialLeak warnings to Haiku and keeping every NeverFree warning gave 78% accuracy at half
   the cost of Haiku-only.
4. **Caveat on the reference row.** On Juliet, SVF's warning kind almost decides the label by
   itself (98.5%). That is a property of how Juliet's good functions are written, not something
   I would expect on real code. It is why I hid the kind from the models, and why the
   metadata router needs testing on real projects before it means much.

## Limitations

- **Correction, 17 December 2026.** The Claude calls on this page went through a Claude Code account that adds its own
  standing instructions to every request, on top of the prompt shown here. They ask for caution and for checking
  things. This page did not say so before. It affects only the Haiku arm and the routes that use it: Haiku may have
  kept more warnings, or stated its confidence differently, than it would by default. The local 1.5B results are not
  affected.
- Juliet is synthetic. Its `good` functions are written to look almost identical to the `bad`
  ones, which is not what real false positives look like.
- n = 198 and a single run per arm, so differences of a few points are within noise.
- The 1.5B model saw whole files, often long ones. I also tried showing it only the function
  containing the flagged allocation (`scripts/small_fn.py`, `results/metrics_function_level.json`).
  It still called all 198 warnings false positives (AUC 0.38), so the shorter view did not help.
- Haiku's "confidence" is self-reported. A better router would use sampled agreement or log
  probabilities.
- The labels come from Juliet's bad/good naming. I did not audit them by hand.

## Reproduce

```bash
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python mlx-lm pandas numpy matplotlib
# put SVF (bin/saber, lib/), z3 and Juliet C/C++ 1.3 under _tools/ (see the paths at the top of scripts/run_svf.py)
.venv/bin/python scripts/run_svf.py          # data/svf_warnings.csv, data/svf_cases.csv
cd scripts
../.venv/bin/python make_sample.py           # data/sample.csv
../.venv/bin/python triage.py small          # data/small.csv (Apple silicon, MLX)
../.venv/bin/python triage.py strong         # data/strong.csv (needs the Claude Code CLI)
../.venv/bin/python analyze.py small.csv     # results/ (small_fn.py + analyze.py small_fn.csv for the function-level view)
```

All derived CSVs are in `data/`, so `analyze.py` runs without SVF or any model.

## Licence

MIT for the code. Juliet is published by NIST SARD, SVF is under its own licence, and the Qwen
model is under its own licence.
