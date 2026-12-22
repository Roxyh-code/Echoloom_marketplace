# AI evaluation: methodology, results and decisions

This is an evidence summary of the existing Echoloom evaluation runs on **2026-12-05**. It separates application correctness from model-output quality. No new paid experiment was run for this document, and the results are not evidence of production deployment or quality improvement for real users. Numeric results below were transcribed from the linked GitHub Actions job reports; the experiment READMEs define the methods and acceptance criteria.

## 1. What is being evaluated?

The narrative engine generates structured dialogue and scene state via LangGraph. The application enforces schema, actor attribution, branch history and state constraints in code. Optional AI components attempt to identify concrete consistency errors or avoid semantic stagnation.

| Layer | Method | What passing does (and does not) establish |
| --- | --- | --- |
| Deterministic application behavior | Pytest, Playwright and fake providers in ordinary [CI](../.github/workflows/ci.yml) | Tests integration, schema and persistence behavior under specified inputs; does not prove live-model quality. |
| Live-model application smoke | Opt-in [acceptance runner](LIVE_MODEL_ACCEPTANCE.md) | Checks questions such as role attribution and persisted output using a configured model; qualitative human review is separate. |
| Consistency reviewer | Paired live A/B/C comparison with fixed synthetic inputs | Measures classification and evidence-reference proxies against authored expectations, not independent human gold labels. |
| Narrative director | Paired ON/OFF and three-arm pilots | Measures intervention behavior, exploratory narrative scores, coverage, token consumption and latency. |
| Evaluator itself | Authored reference controls and challenge cases | Tests whether the judge separates progression, redundancy, pacing and violations; a valid citation is not proof of semantic support. |

Ordinary PR CI does not call paid models. The experimental reviewer, director and memory features are opt-in; runtime configurations and experimental evaluation configurations are distinct.

## 2. Consistency reviewer: prompt A/B/C

**Question:** Do examples improve the reviewer's ability to identify genuine violations without inventing problems in clean scenes?

- A: existing system prompt.
- B: A + three examples of errors.
- C: A + those errors + three clean/boundary examples.
- Fixed model and candidate output within each comparison, seeded randomized run order, no automatic retries or promotion.
- 50 hand-authored synthetic cases in English and Chinese, balanced between violating and clean cases across five categories. The pilot used 10 of these cases; the full run is therefore not an independent holdout from the pilot.
- Prompt lengths differ between variants; the comparison measures the complete prompt variants, not an isolated causal effect of example polarity.

### Observed results

[Live pilot, 10 cases per variant](https://github.com/Roxyh-code/Echoloom_marketplace/actions/runs/47471818102): all 30 requests produced usable outputs. F1 was 1.000 / 0.909 / 1.000 (A/B/C); the small pilot alone was insufficient for a promotion decision.

**[Live full run, 50 cases per variant (150 attempts)](https://github.com/Roxyh-code/Echoloom_marketplace/actions/runs/47472492112)**

| Metric | A (baseline) | B (error examples) | C (balanced examples) |
| --- | ---: | ---: | ---: |
| Usable outputs | 50/50 | 50/50 | 50/50 |
| Binary detection precision | 0.960 | 0.889 | 0.889 |
| Binary detection recall | 0.960 | 0.960 | 0.960 |
| Binary detection F1 | 0.960 | 0.923 | 0.923 |
| False-positive rate | 0.040 | 0.120 | 0.120 |
| Target recall | 0.720 | 0.880 | 0.920 |
| All-attempt exact match | 0.840 | 0.880 | 0.900 |
| Mean input tokens | 1,000.7 | 1,310.7 | 1,422.7 |
| Mean latency (ms) | 1,502.3 | 1,317.7 | 1,406.9 |

Binary detection and target recall are different metrics. Target recall uses automated issue-kind/block matching; it does not demonstrate that the explanation or repair is semantically correct. All outputs passed the structural schema/evidence checks in this run.

**Decision:** The balanced examples improved target recall and exact match, but neither B nor C met the proposed promotion rule (at least +0.03 absolute F1, at most +0.02 false-positive rate, no regression in critical-category target recall or all-attempt exact match). Both alternatives had lower binary F1 and an additional 0.08 false-positive rate. Retain the existing prompt pending stronger evidence. The optional reviewer stays off by default; the run did not automatically change the runtime prompt.

Source: [AB.01 protocol and proposed decision criteria](../experiments/prompt_ab/reviewer/README.md), [PR #84](https://github.com/Roxyh-code/Echoloom_marketplace/pull/84).

## 3. Narrative director: progression vs. intervention cost

**Question:** Can a lightweight director detect semantic loops and suggest a useful next beat without interfering with the author's agency?

The director is advisory, not authoritative story state. It can abstain; explicit author events and character takeover bypass it. An optional gate embeds recent completed segments and compares cosine similarity, alongside model-reported distinct state records. Thresholds (0.72 without new records, 0.82 with new records) are experimental; high similarity is not proof of narrative stagnation.

### Targeted ON/OFF pilot

[Run 47479566304](https://github.com/Roxyh-code/Echoloom_marketplace/actions/runs/47479566304): six synthetic development histories (four seeded stagnation cases and two healthy controls).

| Metric | OFF | ON |
| --- | ---: | ---: |
| Planned turns | 30 | 30 |
| Completed / rated turns | 28 | 29 |
| Mean progression (old exploratory rubric) | 2.893 | 2.897 |
| Mean turn latency (ms) | 2,947.4 | 4,572.1 |
| Reported input tokens | 73,901 | 146,538 |

All six first intervention decisions matched fixture expectations (four advised, two abstained); matched progression delta was zero in aggregate, as reported in the experiment notes. Mean latency increased about **55%**. Completed-turn coverage differs; pooled means are not a paired causal estimate. A correct intervention decision did not establish an improvement in the generated story.

### Adaptive three-arm pilot

[Run 47480789721](https://github.com/Roxyh-code/Echoloom_marketplace/actions/runs/47480789721): same six development histories; 18 planned turns per arm, randomized arm order, same seed and blinded judge without arm/gate labels. OFF is baseline, V2 always invokes the director for eligible continuations, V3 uses screening then invokes the director for suspected stagnation or screening failure.

| Metric | OFF | V2 | V3 |
| --- | ---: | ---: | ---: |
| Completed / rated turns | 18 | 18 | 17 |
| Director calls | 0 | 18 | 1 |
| Embedding calls | 0 | 0 | 18 |
| Reported LLM input tokens | 41,015 | 73,747 | 43,023 |
| Reported embedding input tokens | 0 | 0 | 2,876 |
| Mean turn latency (ms) | 2,927.4 | 4,253.6 | 3,318.0 |
| Mean progression (old exploratory rubric) | 2.833 | 2.889 | 3.000 |

V3 reduced director invocations from 18 to 1 but added 18 embedding requests; fewer director calls do not mean fewer total requests. V3 latency was lower than V2 but higher than OFF in this pilot. One V3 story failed, and the original judge gave every completed V3 turn the maximum progression score. Inspecting frozen stories revealed repeated promises receiving high ratings. Therefore the apparent score advantage is **not** reliable evidence of improved story quality.

Source: [director design and experiment protocol](../experiments/director/README.md), [runtime design](NARRATIVE_DIRECTOR.md), [PR #87](https://github.com/Roxyh-code/Echoloom_marketplace/pull/87), [PR #88](https://github.com/Roxyh-code/Echoloom_marketplace/pull/88).

## 4. Validate the evaluator before tuning generation

**Question:** Can the evaluation distinguish purposeful quiet development from repetitive dialogue, and justify its assessment with temporally valid source evidence?

The revised rubric separates progression, redundancy, pacing and explicit constraint violations rather than using a single composite. Source references are restricted to candidate blocks and earlier story context. Structural evidence checks do not establish semantic correctness.

| Run | Observed result | Interpretation |
| --- | --- | --- |
| [DIR.06 judge review](https://github.com/Roxyh-code/Echoloom_marketplace/actions/runs/47481989949) | 16/16 valid controls, but only **7/16** matched all four expected dimensions (required at least 14/16). Dominant loops 5/5 and quiet controls 2/2 passed. | Calibration failed; frozen-story re-scoring was exploratory only. Old/new rubric scores are not comparable. |
| [DIR.07 categorical judge calibration](https://github.com/Roxyh-code/Echoloom_marketplace/actions/runs/47482975990) | **0/24** valid ratings across 16 original + 8 additional authored controls; 24 requests returned BadRequestError according to the follow-up PR. | Request/infrastructure failure, not a measured semantic score. No frozen-story re-scoring. |
| [DIR.08 request fix, PR #91](https://github.com/Roxyh-code/Echoloom_marketplace/pull/91) | Proposed explicit JSON instructions, request preflight, safe error diagnostics and fail-fast behavior. Original error message was not retained. | Likely request-format cause, not independently confirmed. PR open and live re-verification pending at this snapshot. No change to rubric, thresholds or production behavior. |

The categorical approach uses development/redundancy/pace categories with deterministic score mapping, numbered source blocks and an additional challenge suite. The original 16 controls remain unchanged; both suites must pass their predeclared gates before further frozen-story scoring. Neither suite is independently human-annotated.

Source: [DIR.06/07 protocol, control acceptance rules and limitations](../experiments/director/README.md), [PR #89](https://github.com/Roxyh-code/Echoloom_marketplace/pull/89), [PR #90](https://github.com/Roxyh-code/Echoloom_marketplace/pull/90).

## 5. Decisions and next experiments

- Keep the reviewer and director **disabled by default**. Do not promote a prompt or an intervention policy based on exploratory scores, a successful workflow exit, or a smaller number of director calls.
- Verify the categorical judge request path after its fix is integrated, then run the bounded calibration suite before spending requests on generation or re-scoring. Record request failures separately from semantic failures and report missing coverage.
- Independently annotate fresh, representative held-out scenarios, including quiet scenes, semantic loops, knowledge constraints and long/branched histories. Inspect blinded model outputs; automated reference matching is not a substitution for human assessment.
- Compare variants on matched attempts, report failure-inclusive measures and paired uncertainty. Predefine quality and cost acceptance criteria before tuning. Evaluate post-repair semantic correctness separately from detecting issues.
- Track latency, provider-reported token usage, intervention rate and coverage alongside quality. No dollar-cost or real-user benefit is asserted from these experiments.

## 6. Reproduction

Offline sanity checks (from the repository root after installing the dev dependencies):

```bash
python -m pytest -q experiments/director/test_narrative_judge.py tests/mvp/test_reviewer_prompt_ab.py
python experiments/prompt_ab/reviewer/runner.py --mock --pilot
python experiments/director/runner.py --mock --judge-calibration
```

Mock outputs validate the evaluation harness, not actual model performance.

Live runs are manually triggered through the [Reviewer prompt evaluation](https://github.com/Roxyh-code/Echoloom_marketplace/actions/workflows/reviewer-prompt-evaluation.yml) and [Narrative director evaluation](https://github.com/Roxyh-code/Echoloom_marketplace/actions/workflows/director-evaluation.yml) workflows. Follow the respective [reviewer](../experiments/prompt_ab/reviewer/README.md) and [director](../experiments/director/README.md) budgets, configuration and explicit billable opt-in. Do not commit API keys, private scenes or raw provider error bodies.

**Evidence boundary:** The linked reports are historical development runs using a configured provider (the reviewer model identifier is masked in public job output). These synthetic, single-run comparisons are not sufficient for claims about generalization, statistically significant quality gains or production readiness; manual review and independent validation remain future work.
