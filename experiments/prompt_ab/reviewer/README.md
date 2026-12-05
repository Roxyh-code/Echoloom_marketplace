# AB.01 — Consistency Reviewer prompt evaluation (A/B/C)

Offline paired experiment for [issue #83](https://github.com/Roxyh-code/Echoloom_marketplace/issues/83). No production behavior changes. The reviewer remains disabled by default.

- A: exact existing system prompt, extracted from `rehearsal_graph.py` at 2d3230e97c55c7f2d04cd8114b3a8c5234d2b921; runtime schema substituted as in production.
- B: A plus three positive examples (errors).
- C: A plus the same positive examples and three clean/boundary examples.
- 50 hand-authored synthetic cases, five violating and five clean per category, English and Chinese. Positive/clean pairs share context; these are synthetic production-shaped frames, not sampled real user scenes. Human review of labels is still required before formal claims. Few-shot examples are separate from test cases.
- B/C differ in both example composition and length; this measures the complete variant, not an isolated effect of example polarity. No changes to model or candidate between variants. Seeded shuffled order; no automatic retries or promotion.

## Run remotely with GitHub Actions

After merging into main, open [Reviewer prompt evaluation](https://github.com/Roxyh-code/Echoloom_marketplace/actions/workflows/reviewer-prompt-evaluation.yml), select Run workflow on main, and choose pilot (30 requests). Configure repository Actions secrets LLM_API_KEY and LLM_MODEL first. Full and repeated-full modes require 150 and 450 requests respectively. The workflow publishes a job summary and downloadable report artifacts. It is manually triggered only; PR checks never call the paid model.

## Run from repository root

Install project dependencies first (`python -m pip install -e ".[dev]"`).

```bash
# Offline sanity check (oracle results are NOT model evidence)
python experiments/prompt_ab/reviewer/runner.py --mock --pilot
python -m pytest -q tests/mvp/test_reviewer_prompt_ab.py

# 10 cases x 3 variants = 30 paid requests, no retries.
# Set your existing LLM_MODEL, LLM_API_KEY and LLM_PROVIDER=openai in .env.
python experiments/prompt_ab/reviewer/runner.py --allow-billable --pilot --max-requests 30

# Formal run: 50 x 3 x 3 = 450 requests; do not run without explicit budget.
python experiments/prompt_ab/reviewer/runner.py --allow-billable --repeat 3 --max-requests 450
```

The pilot uses a subset of the 50 cases. If tuning prompts based on pilot results, exclude those cases and create fresh held-out cases before final comparison. Do not claim an independent evaluation on reused cases.

Outputs under ignored `work/qa/reviewer_ab/<run_id>/`: report.json, rows.csv, report.md, blind_review.json. Coverage and failure-inclusive exact-match accompany conditional precision/recall/F1. Issue-kind/block matching is an automated proxy, not proof the explanation is correct; inspect blinded outputs manually. Binary case-level detection can be correct even if the issue kind is wrong. Token totals are provider-reported; no fabricated dollar estimate. No live results included.

## Decision criteria (proposed, before running)

Compare usable-output F1, false-positive rate, per-category target recall and all-attempt exact-match, alongside token/latency overhead. Candidate must improve F1 by at least 0.03 absolute, not increase false-positive rate by more than 0.02, not lower critical knowledge or hard-rule target recall, and not lower failure-inclusive exact-match. These are provisional engineering thresholds, not statistical significance. If coverage differs materially, sample is too small, or manual review contradicts proxy scores, retain A pending more evidence. B/C results do not change production automatically.

## Scope

Only AB.01. No live user experiments, no change to review/repair graph, no user data, no paid CI calls. Other experiments remain tracked in #83. Future work: independent annotation, paired uncertainty analysis, evaluation on multi-block real-shaped scenarios and longer histories, and post-repair verification.
