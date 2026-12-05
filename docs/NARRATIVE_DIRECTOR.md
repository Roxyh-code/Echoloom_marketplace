# Lightweight narrative director — experimental

## DIR.01 — Implement the optional director
Set `REHEARSAL_DIRECTOR_ENABLED=true` in the server .env and restart the backend. It is off by default. Prepared demos bypass live generation. Use a custom rehearsal with at least two completed segments, then ordinary Continue. Existing user takeover or explicit new events bypass the director.

LangGraph runs a single optional planning call before generation on eligible continuations. The director may abstain or suggest one modest objective and up to three beats. Advice is not canon, never directly mutates state, and is excluded from reviewer evidence. The writer retains existing rules and author control. Provider/schema/budget failures degrade to ordinary generation. There is no extra director retry. This is a bounded LLM planning node, not an autonomous character-agent system. No database migration or UI changes.

The initial gate only checks eligibility; it does not predict stagnation without a model call. Every eligible continuation incurs one extra director request even if the director abstains. Status is recorded in the graph checkpoint; no new public API fields. Provider timeout is configurable, default 15 seconds. No change to the consistency review flag.

## DIR.02 — Evaluate director ON/OFF
Run a paired offline experiment using identical setup, characters, initial history and scripted user inputs. Compare progression, repeated conflict, preservation of character/author constraints, token and latency overhead, and intervention rate. Include naturally slow but valid scenes and independently review outputs blind to variant. Do not use the director's own decision as ground truth. Record failures and avoid claiming effectiveness from mocked tests. No paid calls in ordinary CI; live comparison is a separate follow-up.

## DIR.03–04 — Targeted pilot revision
The first paid pilot had zero accepted interventions and incomplete judge coverage. The revised prompt explicitly distinguishes semantic loops from quiet purposeful development; abstention allows omitted empty advice fields. The targeted evaluation uses four seeded stagnant histories and two healthy controls, with paired first-turn evaluation and blinded batched judging. The feature remains off by default. See `experiments/director/README.md` for run instructions and limits.

## DIR.05 — Adaptive screening experiment
When the optional director is enabled, the experimental embedding gate is enabled by default; set REHEARSAL_DIRECTOR_GATE_ENABLED=false for V2. One batch of recent bounded scene text, no other branches or private chat, and a weak distinct-state-record signal. Gate failure falls back to V2. Feature remains off by default; thresholds and performance are unverified. See `experiments/director/README.md` for three-arm pilot.
