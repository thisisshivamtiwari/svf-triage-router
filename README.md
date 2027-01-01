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

> **Follow-up at a glance (23 to 24 Dec).** I tested whether agreement across five sampled answers from local models could decide which warnings to escalate, with pass and fail lines fixed before running. It failed: no run came within 2 points of Haiku while sending fewer than 80% of warnings. Qwen3-4B was stable across runs but called 93% of warnings false alarms. The 13 Dec numbers below are kept, now with intervals. See [Follow-up](#follow-up-23-december-2026).

> **Follow-up 2 at a glance (1 Jan 2027).** Showing the 4B model only the flagged function (name and `static` cues removed) instead of the whole file raised its accuracy from 0.55 to 0.62 (paired +7.1 points, +1.5 to +13.1), in both repeat runs. But its agreement then carried no signal about when it was right (AUC 0.50), so the router still failed and sent everything to Haiku. It still dismissed 73 of 100 real leaks. See [Follow-up 2](#follow-up-2-1-january-2027-does-a-narrower-view-help).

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

## Follow-up, 23 December 2026

The results above are unchanged. This section adds two things: intervals on the 13 Dec numbers, and a
plan (written before any new run) for the gap I named in Limitations, confidence from sampled
agreement instead of a single token or a self-reported number.

### Intervals on the 13 December numbers

No new model calls. I resampled the 198 warnings 5,000 times (`scripts/bootstrap_v1.py`,
`results/v2/bootstrap_v1.json`).

| arm | accuracy | 95% interval |
|---|---|---|
| SVF only (keep every warning) | 0.505 | 0.439–0.576 |
| Qwen2.5-Coder-1.5B only | 0.495 | 0.424–0.561 |
| Claude Haiku only | 0.722 | 0.657–0.783 |
| Router: PartialLeak → Haiku, NeverFree kept | 0.783 | 0.722–0.838 |
| Router: inter-procedural → Haiku, rest 1.5B | 0.556 | 0.485–0.626 |

Paired against Haiku-only on the same warnings, the metadata router is **+6.1 points (95% interval
+3.0 to +9.6)**, so on this sample the gain is not noise. It still comes from the NeverFree/PartialLeak
split, which nearly decides the label on Juliet (reference row above), so it says little about real code.
The inter-procedural router is 16.7 points worse (−26.8 to −6.6). The confidence router is left out of
this table because its threshold is picked by cross-validation, and a plain resample of its predictions
would make it look tighter than it is.

### Plan: confidence from repeated samples (written 23 Dec, before running)

**Question.** If a model's confidence is the agreement across five sampled answers, rather than one
token's probability or a number it states, does it tell me which warnings the model gets wrong? If it
does, a router can keep the confident ones and send the rest to the stronger model. And do the results
hold when the whole run is repeated?

**Models.** Local open models only, because confidence is model behaviour, and the Claude calls here go
through an account that adds its own instructions (correction note above). Haiku is not re-sampled; the
router reuses its 13 Dec answers, so there are no new Claude calls.
- Qwen2.5-Coder-1.5B-Instruct (4-bit), the same small model as before, now allowed to reason first.
- Qwen3-4B (4-bit, thinking mode off), the largest model that runs on this 8 GB Mac next to everything
  else. A 7 to 8B model doesn't fit, so this is the nearest honest smaller version.

**Procedure.** The same 198 warnings and the same anonymised prompt (`data/prompts.jsonl`, rebuilt from
Juliet by `scripts/common.py`), plus "think it through briefly, then end with `Verdict: TP` or
`Verdict: FP`". Five samples per warning at temperature 0.8, top-p 0.95, at most 384 tokens each
(`scripts/sample_conf.py`). The majority answer is the verdict. A tie, or no parsable verdict, is an
abstention: it counts as wrong for the model on its own and goes to Haiku in the router. Confidence is
the majority's share of the five samples. Each model is run twice with different seeds.

**Measures** (`scripts/analyze_v2.py`, all with 95% bootstrap intervals over warnings):
- accuracy of the majority verdict;
- AUC of confidence for "the verdict is right" (does confidence separate right from wrong answers?);
- AUC of the TP vote share against the label;
- the router, built exactly as on 13 Dec (escalate when confidence is below τ, τ by 5-fold
  cross-validation, the smallest τ within 2 points of Haiku-only): accuracy, share sent to Haiku, and
  the paired difference from Haiku-only;
- repeat runs: the share of warnings whose verdict flips between the two runs, and the accuracy of each.

**What counts as a failure**, fixed now:
1. Confidence carries no signal: the AUC for "verdict is right" has a 95% interval that includes 0.5.
2. The model collapses to one answer again: 95% or more of warnings get the same verdict.
3. The router cannot get within 2 points of Haiku-only while sending fewer than 80% of warnings to Haiku.
4. The runs don't repeat: more than 15% of verdicts flip between run 0 and run 1.

Any of these will be reported as it is. **Schedule.** The Mac is busy with another overnight job until
25 Dec, so this runs from the night of 25/26 Dec, 23:00 to 06:55 UK only (`scripts/night_sampler.py`).
If only the first run of each model finishes before 3 January, I'll report that and say the repeat is
missing.

*Correction to the schedule, 24 Dec:* it ran earlier than that. The other job's model for that night
finished at 03:00 on 23 Dec, the sampler's checks let it start at 03:03, and all four passes were done by
05:58 (`results/v2/night.log`). The plan above was committed and pushed at 02:48, before the first sample.

**Still not addressed:** real (non-Juliet) code, and human checks of the labels.

### Results of the sampling follow-up (24 December 2026)

All four passes finished (2 models × 2 runs × 198 warnings × 5 samples). Numbers from
`results/v2/metrics_v2.json`; 95% intervals are bootstrap over warnings. Haiku-only, from its 13 Dec
answers, is 0.722 (0.657–0.783), with 14 real leaks dismissed and 41 false alarms kept.

| run | majority-vote accuracy | says "FP" | AUC, confidence for "verdict is right" | router (τ by CV): accuracy | sent to Haiku | router − Haiku-only | real leaks dismissed by router |
|---|---|---|---|---|---|---|---|
| Qwen2.5-Coder-1.5B, run 0 | 0.323 (0.258–0.389) | 40%, 26% abstain | 0.618 (0.541–0.685) | 0.712 | 98% | −1.0 (−2.5 to 0.0) | 16 |
| Qwen2.5-Coder-1.5B, run 1 | 0.333 (0.268–0.399) | 33%, 31% abstain | 0.682 (0.604–0.751) | 0.697 | 92% | −2.5 (−5.1 to 0.0) | 17 |
| Qwen3-4B, run 0 | 0.551 (0.480–0.616) | 93% | 0.600 (0.537–0.665) | 0.697 | 84% | −2.5 (−5.6 to +0.5) | 22 |
| Qwen3-4B, run 1 | 0.545 (0.475–0.616) | 93% | 0.590 (0.523–0.653) | 0.682 | 69% | −4.0 (−9.1 to +1.0) | 31 |

![agreement router](results/v2/agreement_router.png)

Against the failure lines fixed before running:

1. **Confidence carries no signal: not failed.** For every run the interval stays above 0.5, but only
   just (0.59 to 0.68). For the 1.5B model part of this is simply that unparsable answers get low
   confidence and count as wrong.
2. **Collapse to one answer: not failed, but close for Qwen3-4B.** It says "false alarm" on 93% of
   warnings, against a 95% line. The 1.5B model no longer collapses (it did on 13 Dec), but 58% to 61% of
   its samples end without a `Verdict:` line at all. They mostly stop on their own: in run 0 only 19 of the
   573 unparsed samples hit the 384-token limit.
3. **Router within 2 points of Haiku while sending under 80%: failed, all four runs.** The closest is
   Qwen3-4B run 1, 4.0 points below Haiku at 69% sent. Even picking τ on the same 198 warnings (no
   cross-validation), no run gets within 2 points while sending less than 91%.
4. **Runs don't repeat: failed for the 1.5B model, passed for Qwen3-4B.** 65% of the 1.5B verdicts flip
   between run 0 and run 1, and its confidence in the two runs is uncorrelated (r = −0.08). Qwen3-4B flips
   4.5%, with r = 0.60, and its accuracy is 0.551 then 0.545.

What I take from it:

- **Sampled agreement is a real but weak signal, and only from the 4B model.** Qwen3-4B's TP vote share
  ranks real leaks above false alarms (AUC 0.67, 0.62–0.73), where the 13 Dec 1.5B token probability
  ranked them the wrong way (AUC 0.43). That is the one thing that improved. The 1.5B model with reasoning
  is noise: low accuracy, and a different answer most times you ask.
- **Its confident answers are the problem.** Qwen3-4B was unanimous (5 of 5) on 147 warnings, and right
  on 62% of those, below Haiku's 66% on the same warnings. Almost all of them (144) are "false alarm", so
  keeping them means dismissing real leaks.
- **Accuracy hides the cost that matters.** One rule I tried only after seeing the results (so treat it
  as descriptive): send everything that isn't unanimous to Haiku. That reaches 0.692 at 26% sent, about a
  quarter of Haiku's cost and 3 points below it (−11.6 to +6.1). But it dismisses 57 of the 100 real leaks,
  against Haiku's 14. For leak triage that's the wrong trade, and accuracy alone wouldn't show it.
- **Nothing here contradicts the 13 Dec results.** They still say the routing signal worth having came
  from SVF's warning kind, not from a model. A small model's agreement doesn't replace it on this data.

Limits of this follow-up: Juliet only, as before; Haiku's answers are the 13 Dec ones, with the account
caveat in Limitations; temperature 0.8 and five samples were fixed in advance and not tuned; the
"unanimous" rule and the dismissed-leak counts were added to `analyze_v2.py` after the results were in.
A next step would be to give the model SVF's value-flow path instead of the whole file, and to test on
real code.

## Follow-up 2, 1 January 2027: does a narrower view help?

### Plan (written 1 Jan 2027, before running)

**Question.** On 24 Dec the 4B model read the whole anonymised Juliet file and said "false alarm" on 93%
of warnings. Each file holds the flagged function next to near-identical fixed versions. If the model
sees only the function that holds the flagged allocation, does it judge better? This is a crude stand-in
for the better version I suggested above (giving the model SVF's value-flow path). SVF is not installed on
this Mac any more, so the function cut is the nearest honest smaller version. It is **not** the value-flow path.

**A cue I found while building the view, in the earlier prompts too.** Inside the anonymised files, the
flagged bad function is usually the first one, so it is renamed `func_1`, and the fixed versions are
`static`. In the 198 warnings, 92 of 100 real leaks sit in `func_1` and 98 of 98 false alarms sit in a
`static` function. The whole-file prompts of 13 and 23 Dec showed both, so a model could in principle
have read the label from the header. The 24 Dec models plainly did not (93% "false alarm"), but Haiku's
72% on 13 Dec may include some of this. I have not measured how much. The new view removes both: the
function is renamed `flagged_function`, `static` is dropped, and any other `func_N` it calls becomes
`helper_a`, `helper_b`, ... (`neutral_function_view` in `scripts/common.py`).

**Procedure.** Only one thing changes from 23 Dec: the code shown. Same 198 warnings, same model
(Qwen3-4B, 4-bit, thinking off), same prompt text with "file" changed to "function", same five samples
at temperature 0.8, top-p 0.95, 384 tokens, the same seeds as the 23 Dec runs 0 and 1
(`scripts/sample_conf.py qwen3-4b <run> --view fn --out results/v3/...`). Two runs. Local model only;
no new Claude calls, and the router reuses Haiku's 13 Dec answers as before.

**Measures** (`scripts/analyze_v2.py results/v3`, plus `scripts/compare_v3.py` for the paired numbers):
majority-vote accuracy; share of "FP" verdicts; AUC of the TP vote share against the label; the same
router as on 23 Dec; flips between the two runs; the **paired** accuracy difference from the whole-file
run with the same seed, with a 95% bootstrap interval; real leaks dismissed.

**Expected to be worse:** the 23 warnings where the leak crosses function boundaries (the allocation and
the missing free sit in different functions). The cut hides the other function. They are reported separately.

**What counts as a failure**, fixed now:
1. No gain: the 95% interval of the paired accuracy difference (function view minus whole file, same
   seed) includes zero or lies below it, for run 0.
2. Collapse to one answer: 95% or more of warnings get the same verdict.
3. The router cannot get within 2 points of Haiku-only while sending fewer than 80% of warnings to Haiku.
4. The runs don't repeat: more than 15% of verdicts flip between run 0 and run 1.


### Results of follow-up 2 (1 January 2027)

The plan (commit 4e1d8df) was pushed before the first sample; the two runs ended at 02:58 and 03:11 UK
on 1 Jan (`results/v3/night.log`). Numbers from `results/v3/compare_v3.json` and `results/v3/metrics_v2.json`; 95%
intervals are bootstrap over the 198 warnings.

| Qwen3-4B, 5 samples | whole file (24 Dec) | flagged function only (1 Jan) | paired difference |
|---|---|---|---|
| majority-vote accuracy, run 0 | 0.551 | **0.621** (0.551–0.687) | **+7.1 pts (+1.5 to +13.1)** |
| majority-vote accuracy, run 1 | 0.545 | **0.621** (0.551–0.687) | +7.6 pts (+1.5 to +13.6) |
| says "FP" (run 0 / run 1) | 93% / 93% | 85% / 83% | |
| AUC, TP vote share against the label (run 0) | 0.67 | 0.65 (0.59–0.72) | |
| AUC, confidence for "verdict is right" (run 0) | 0.60 | **0.50** (0.43–0.56) | |
| router: share sent to Haiku | 84% | **100%** | |
| verdicts that flip between run 0 and run 1 | 4.5% | 6.1% | |
| real leaks dismissed, run 0 (of 100) | 88 | 73 | Haiku-only: 14 |
| accuracy on the 23 cross-function warnings, run 0 | 0.26 | 0.43 | |

![agreement router, function view](results/v3/agreement_router.png)

Against the failure lines fixed before running:

1. **No gain: not failed.** The narrower view is 7.1 points more accurate than the whole file on the same
   warnings and seed, and the interval stays above zero (+1.5 to +13.1). Run 1 gives the same.
2. **Collapse: not failed.** It still leans hard to "false alarm" (85%), but less than before (93%).
3. **Router within 2 points of Haiku while sending under 80%: failed, worse than on 24 Dec.** The
   model's agreement no longer tells right answers from wrong ones (AUC 0.50), so the cross-validated
   router sends every warning to Haiku.
4. **Runs don't repeat: not failed.** 6.1% of verdicts flip, and accuracy is 0.621 in both runs.

What I take from it:

- **Less code helps the model's answer, not the router.** Cutting the near-identical fixed versions out of
  the prompt makes the 4B model more accurate, but its confidence stops carrying any signal. For routing,
  that's worse than 24 Dec.
- **I expected the cross-function warnings to get worse, and they got better** (0.26 to 0.43, on only 23
  warnings, so read it loosely). The likeliest reading is that the whole file mainly confused the model,
  rather than that the function cut gave it what it needed.
- **It is still far from useful.** 73 of 100 real leaks dismissed, against Haiku's 14. The routing signal
  worth having is still SVF's own warning kind, as on 13 Dec. Nothing here contradicts the earlier results.
- **The name and `static` cue** in the earlier whole-file prompts (see the plan above) is a new caveat on
  the 13 Dec Haiku number. I have not re-run Haiku without it.

Limits: Juliet only; the function cut is not SVF's value-flow path; the cut also drops file-level
definitions such as `staticFive`, so two things change with the view, not one; one model; Haiku answers
from 13 Dec with the account caveat in Limitations; `compare_v3.py` was written before the runs, but the
cross-function split is the only subgroup I looked at.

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

Follow-up (23 Dec), from `scripts/`:

```bash
../.venv/bin/python bootstrap_v1.py                # results/v2/bootstrap_v1.json
../.venv/bin/python sample_conf.py coder-1.5b 0    # results/v2/samples_coder-1.5b_run0.jsonl (MLX; also qwen3-4b, run 1)
../.venv/bin/python analyze_v2.py                  # results/v2/metrics_v2.json, metrics_v2_table.csv, agreement_router.png
```

`data/prompts.jsonl` holds the anonymised prompts, so the sampling step does not need Juliet.

Follow-up 2 (1 Jan 2027), Qwen3-4B only, about 25 minutes on an M-series Mac, from `scripts/`:

```bash
../.venv/bin/python sample_conf.py qwen3-4b 0 --view fn --out results/v3/samples_qwen3-4b-fn_run0.jsonl
../.venv/bin/python sample_conf.py qwen3-4b 1 --view fn --out results/v3/samples_qwen3-4b-fn_run1.jsonl
../.venv/bin/python analyze_v2.py ../results/v3 && ../.venv/bin/python compare_v3.py
```

## Licence

MIT for the code. Juliet is published by NIST SARD, SVF is under its own licence, and the Qwen
models are under their own licences.
