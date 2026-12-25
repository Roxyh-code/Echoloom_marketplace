"""Paired synthetic director pilot. Explicit billable opt-in; no service/deploy."""
import argparse
import csv
import json
import random
import time
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError
from openai import APIStatusError
from echoloom.config import Settings
from echoloom.providers import ProviderError
from echoloom.rehearsal_domain import add_node, new_document, state_at, state_change, version
from echoloom.rehearsal_graph import build_rehearsal_graph
from echoloom.rehearsal_schema import DirectorPlan, Performance, Setup
from echoloom.schemas import Profile
from narrative_judge import RUBRIC_VERSION, StoryRating, TurnRating, judge_messages, validate_batch
from langgraph.checkpoint.memory import InMemorySaver

ROOT = Path(__file__).resolve().parent
LIMIT = 162
VARIANTS = ("OFF", "V2", "V3")


class Meter:
    """One request per graph LLM step; no SDK retries or format repair."""
    def __init__(self, settings, mock):
        self.settings = settings
        self.mock = mock
        self.calls = []
        self.fatal_request_error = None
        self.client = None
        if not mock:
            from openai import OpenAI
            self.client = OpenAI(api_key=settings.llm_api_key.get_secret_value(),
                                 max_retries=0, timeout=settings.api_timeout_seconds)

    def request(self, messages, schema, kind):
        if self.fatal_request_error:
            raise ProviderError("Experiment stopped after non-retryable API failure")
        if not any("json" in m.get("content", "").lower() for m in messages if m.get("role") == "system"):
            self.fatal_request_error = {"error": "MissingJSONInstruction"}
            raise ProviderError("JSON mode requires an explicit JSON instruction in system messages")
        if len(self.calls) >= LIMIT:
            raise RuntimeError("Request limit reached")
        row = {"kind": kind, "input_tokens": None, "output_tokens": None,
               "cached_tokens": None, "model": None, "ok": False}
        self.calls.append(row)
        start = time.monotonic()
        try:
            if self.mock:
                if schema is DirectorPlan:
                    value = DirectorPlan(intervene=True, reason="Mock only",
                                         next_objective="Consider a new option",
                                         suggested_beats=["Discuss an alternative"])
                elif schema is Performance:
                    value = Performance(blocks=[{"type": "narration", "text": "They consider their options."}])
                else:
                    data = json.loads(messages[-1]["content"])
                    value = StoryRating(turns=[TurnRating(
                        turn=data["turn"], development="texture", redundancy="none",
                        pace="adequate", constraint_violation=False,
                        evidence_ref=data["candidate_blocks"][0]["ref"], reason="Mock only")])
            else:
                response = self.client.chat.completions.create(
                    model=self.settings.llm_model, messages=messages,
                    max_completion_tokens=self.settings.story_max_output_tokens if schema is Performance else
                    (500 if schema is DirectorPlan else 2500),
                    response_format={"type": "json_object"},
                    timeout=self.settings.rehearsal_director_timeout_seconds if schema is DirectorPlan else self.settings.api_timeout_seconds,
                )
                row["model"] = response.model
                if response.usage:
                    row["input_tokens"] = response.usage.prompt_tokens
                    row["output_tokens"] = response.usage.completion_tokens
                    details = getattr(response.usage, "prompt_tokens_details", None)
                    row["cached_tokens"] = getattr(details, "cached_tokens", None)
                choice = response.choices[0]
                if choice.finish_reason != "stop" or not choice.message.content:
                    raise ProviderError("Incomplete experiment output")
                value = schema.model_validate_json(choice.message.content)
            row["ok"] = True
            return value
        except Exception as exc:
            row["error"] = type(exc).__name__
            if isinstance(exc, APIStatusError):
                # Record only safe provider diagnostics. Never emit response bodies,
                # raw exception text, credentials, request content, or headers.
                row["http_status"] = exc.status_code
                code = getattr(exc, "code", None)
                param = getattr(exc, "param", None)
                row["api_code"] = code if code in (
                    "invalid_request_error", "invalid_value", "unsupported_value",
                    "model_not_found", "invalid_api_key", "context_length_exceeded",
                    "missing_required_parameter", "unsupported_parameter",
                    "insufficient_quota", "rate_limit_exceeded"
                ) else None
                row["api_param"] = param if param in (
                    "messages", "response_format", "response_format.type", "model",
                    "max_completion_tokens", "max_tokens"
                ) else None
                if exc.status_code in (400, 401, 403, 404, 422):
                    self.fatal_request_error = {k: row[k] for k in
                                                ("error", "http_status", "api_code", "api_param")}
                    print("Stopping experiment requests: " + json.dumps(self.fatal_request_error))
            if isinstance(exc, ValidationError):
                # Synthetic experiment only; keep field paths and codes, never raw responses.
                row["validation_errors"] = [
                    {"loc": list(e["loc"]), "type": e["type"]}
                    for e in exc.errors(include_input=False, include_context=False, include_url=False)
                ][:12]
            raise ProviderError("Experiment model call failed") from None
        finally:
            row["latency_ms"] = round((time.monotonic() - start) * 1000, 3)

    def rehearsal_director_embeddings(self, texts):
        if self.fatal_request_error:
            raise ProviderError("Experiment stopped after non-retryable API failure")
        if len(self.calls) >= LIMIT:
            raise RuntimeError("Request limit reached")
        row = {"kind": "embedding", "input_tokens": None, "output_tokens": 0,
               "cached_tokens": None, "model": None, "ok": False}
        self.calls.append(row)
        start = time.monotonic()
        try:
            if self.mock:
                vectors = [[1.0, 0.0] for _ in texts]
            else:
                response = self.client.embeddings.create(
                    model=self.settings.memory_embedding_model, input=texts,
                    timeout=self.settings.rehearsal_director_embedding_timeout_seconds,
                )
                row["model"] = response.model
                if response.usage:
                    row["input_tokens"] = response.usage.prompt_tokens
                items = sorted(response.data, key=lambda item: item.index)
                if [item.index for item in items] != list(range(len(texts))):
                    raise ValueError("Incomplete embeddings")
                vectors = [item.embedding for item in items]
            row["ok"] = True
            return vectors
        except Exception as exc:
            row["error"] = type(exc).__name__
            raise ProviderError("Experiment embedding call failed") from None
        finally:
            row["latency_ms"] = round((time.monotonic() - start) * 1000, 3)

    def rehearsal(self, messages):
        return self.request(messages, Performance, "generator")

    def rehearsal_director(self, messages):
        return self.request(messages, DirectorPlan, "director")


def document(scenario):
    setup = Setup(premise=scenario["premise"], goal=scenario["goal"],
                  rules=scenario["rules"], language="en").model_dump()
    cast = [{"id": name.lower(), "name": name, "slot": i,
             "profile": Profile(name=name, short_description=scenario[key],
                                personality={"core_traits": [scenario[key]]}).model_dump()}
            for i, (name, key) in enumerate((("Ada", "a"), ("Ben", "b")))]
    doc = new_document(setup, cast)
    v = version(doc)
    for i, blocks in enumerate(scenario["history"], 1):
        commit_turn(doc, v, Performance(blocks=blocks), -i)
    return doc


def commit_turn(doc, v, performance, turn):
    state = state_at(doc, v)
    node = f"turn-{turn}"
    blocks = [b.model_dump() | {"id": f"{node}-{i}"} for i, b in enumerate(performance.blocks)]
    for c in performance.changes:
        state_change(state, c, node, blocks[c.after_block]["id"])
    add_node(doc, v, blocks, state, node, reason="", node_id=node)


def run_story(scenario, initial, variant, meter, turns):
    doc = deepcopy(initial)
    v = version(doc)
    settings = meter.settings.model_copy(update={"rehearsal_director_enabled": variant != "OFF",
                        "rehearsal_director_gate_enabled": variant == "V3",
                        "rehearsal_consistency_enabled": False, "memory_enabled": False})
    graph = build_rehearsal_graph(meter, settings, InMemorySaver())
    rows = []
    for turn in range(1, turns + 1):
        start = time.monotonic()
        before = len(meter.calls)
        row = {"turn": turn}
        try:
            result = graph.invoke({"document": doc, "scene_version": v,
                    "request_event": {"kind": "continue", "text": ""}},
                    {"configurable": {"thread_id": f"turn-{turn}"}}, durability="sync")
            p = Performance.model_validate(result["performance"])
            row.update(director_status=result.get("director_status"),
                       director_plan=result.get("director_plan"),
                       director_gate=result.get("director_gate"),
                       blocks=[b.model_dump() for b in p.blocks],
                       changes=[c.model_dump() for c in p.changes], ending=p.ending)
            if p.conflicts:
                raise ValueError("Unexpected conflict on ordinary continuation")
            commit_turn(doc, v, p, turn)
            row["ok"] = True
        except Exception as exc:
            row.update(ok=False, error=type(exc).__name__)
        row["latency_ms"] = round((time.monotonic() - start) * 1000, 3)
        row["calls"] = meter.calls[before:]
        rows.append(row)
        if not row["ok"] or row.get("ending"):
            break
    return {"scenario": scenario["id"], "variant": variant, "turns": rows}


def blind_story(story, scenario, blind_id):
    return {"id": blind_id,
            "scenario": {k: v for k, v in scenario.items() if k != "expected_intervene"},
            "turns": [{"turn": t["turn"], "blocks": t["blocks"]}
                      for t in story["turns"] if t["ok"]]}


def judge_batch(meter, story):
    result = meter.request(judge_messages(story), StoryRating, "judge")
    return validate_batch(result, story)


def judge(meter, story):
    rated, errors = [], []
    turns = story["turns"]
    for start in range(len(turns)):
        batch = dict(story, turns=turns[start:start+1], prior_turns=turns[:start])
        try:
            result = judge_batch(meter, batch)
            rated.extend(result["turns"])
            errors.extend(result["errors"])
        except (ProviderError, ValueError) as exc:
            errors.append({"turns": [t["turn"] for t in batch["turns"]],
                           "error": type(exc).__name__})
    return {"turns": rated, "errors": errors}


def paired_summary(stories, ratings, mapping, scenarios):
    pairs = []
    for scenario in scenarios:
        sid = scenario["id"]
        arms = {}
        for variant in VARIANTS:
            story = next(s for s in stories if s["scenario"] == sid and s["variant"] == variant)
            bid = next(b for b, info in mapping.items() if info == {"scenario": sid, "variant": variant})
            by_turn = {t["turn"]: t for t in ratings.get(bid, {}).get("turns", [])}
            arms[variant] = (story, by_turn)
        common = sorted(set.intersection(*(set(arms[v][1]) for v in VARIANTS)))
        first = {v: arms[v][0]["turns"][0] for v in VARIANTS}
        pairs.append({"scenario": sid, "expected_intervene": scenario["expected_intervene"],
                      "v2_first_status": first["V2"].get("director_status"),
                      "v3_first_status": first["V3"].get("director_status"),
                      "v3_first_gate": first["V3"].get("director_gate"),
                      "first_turn_scores": {v: arms[v][1].get(1, {}).get("progression") for v in VARIANTS},
                      "matched_turns": common,
                      "v3_vs_v2_delta": (
                          sum(arms["V3"][1][t]["progression"] - arms["V2"][1][t]["progression"] for t in common)
                          / len(common) if common else None),
                      "v3_vs_off_delta": (
                          sum(arms["V3"][1][t]["progression"] - arms["OFF"][1][t]["progression"] for t in common)
                          / len(common) if common else None)})
    return pairs


def summarize(stories, ratings, mapping, turns):
    output = {}
    for variant in VARIANTS:
        group = [s for s in stories if s["variant"] == variant]
        rows = [t for s in group for t in s["turns"]]
        good = [t for t in rows if t["ok"]]
        rated = [r for bid, rating in ratings.items() if mapping[bid]["variant"] == variant
                 and rating.get("turns") for r in rating["turns"]]
        calls = [c for t in rows for c in t["calls"]]
        def total(key):
            values = [c[key] for c in calls if c[key] is not None]
            return sum(values) if values else None
        longest = []
        for bid, rating in ratings.items():
            if mapping[bid]["variant"] != variant or not rating.get("turns"):
                continue
            streak = peak = 0
            for rating_turn in sorted(rating["turns"], key=lambda x: x["turn"]):
                streak = streak + 1 if rating_turn["repetitive"] else 0
                peak = max(peak, streak)
            longest.append(peak)
        n = len(rated)
        eligible = sum(t.get("director_status") in ("advised", "no_intervention", "degraded") for t in rows)
        output[variant] = {
            "planned_turns": len(group) * turns, "attempted_turns": len(rows),
            "completed_turns": len(good), "rated_turns": n,
            "failed_stories": sum(any(not t["ok"] for t in s["turns"]) for s in group),
            "ended_stories": sum(bool(s["turns"][-1].get("ending")) and s["turns"][-1]["ok"] for s in group),
            "progression_mean": sum(r["progression"] for r in rated) / n if n else None,
            "meaningful_progress_rate": sum(r["progression"] >= 2 for r in rated) / n if n else None,
            "repetition_rate": sum(r["repetitive"] for r in rated) / n if n else None,
            "any_redundancy_rate": sum(r["repetition_severity"] > 0 for r in rated) / n if n else None,
            "mean_repetition_severity": sum(r["repetition_severity"] for r in rated) / n if n else None,
            "pacing_mean": sum(r["pacing"] for r in rated) / n if n else None,
            "pacing_normalized_count": sum(r.get("pacing_normalized", False) for r in rated),
            "progression_histogram": {str(i): sum(r["progression"] == i for r in rated) for i in range(5)},
            "constraint_violation_rate": sum(r["constraint_violation"] for r in rated) / n if n else None,
            "mean_longest_repetition_streak": sum(longest) / len(longest) if longest else None,
            "director_eligible": eligible, "director_advised": sum(t.get("director_status") == "advised" for t in rows),
            "director_degraded": sum(t.get("director_status") == "degraded" for t in rows),
            "gate_skipped": sum(t.get("director_status") == "gate_skipped" for t in rows),
            "gate_degraded": sum((t.get("director_gate") or {}).get("status") == "degraded" for t in rows),
            "director_calls": sum(c["kind"] == "director" for c in calls),
            "embedding_calls": sum(c["kind"] == "embedding" for c in calls),
            "embedding_input_tokens": sum(c["input_tokens"] or 0 for c in calls if c["kind"] == "embedding"),
            "llm_input_tokens": sum(c["input_tokens"] or 0 for c in calls if c["kind"] != "embedding"),
            "calls": len(calls), "input_tokens": total("input_tokens"), "output_tokens": total("output_tokens"),
            "cached_tokens": total("cached_tokens"),
            "mean_turn_latency_ms": sum(t["latency_ms"] for t in rows) / len(rows) if rows else None,
        }
    return output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mock", action="store_true")
    parser.add_argument("--allow-billable", action="store_true")
    parser.add_argument("--turns", type=int, default=3, choices=[2, 3])
    parser.add_argument("--output", type=Path, default=Path("work/qa/director"))
    parser.add_argument("--review-existing", type=Path, help="Re-evaluate a previous report.json without regenerating stories")
    parser.add_argument("--judge-calibration", action="store_true", help="Run authored judge controls only")
    args = parser.parse_args()
    if args.mock == args.allow_billable:
        parser.error("Choose exactly one of --mock or --allow-billable")
    settings = Settings()
    if not args.mock and (settings.llm_provider != "openai" or not settings.llm_api_key.get_secret_value() or not settings.llm_model):
        parser.error("Configure OpenAI LLM_API_KEY and LLM_MODEL")
    meter = Meter(settings, args.mock)
    if args.judge_calibration or args.review_existing:
        from judge_review import run_review
        run_review(meter, args.output, args.review_existing)
        if meter.client:
            meter.client.close()
        return
    scenarios = json.loads((ROOT / "scenarios.json").read_text())
    rng = random.Random(42)
    stories = []
    out = args.output / uuid4().hex
    out.mkdir(parents=True)
    for scenario in scenarios:
        initial = document(scenario)
        order = list(VARIANTS)
        rng.shuffle(order)
        for variant in order:
            stories.append(run_story(scenario, initial, variant, meter, args.turns))
    rng.shuffle(stories)
    blind, mapping, ratings = [], {}, {}
    for i, story in enumerate(stories):
        bid = f"S{i+1:02d}"
        scenario = next(s for s in scenarios if s["id"] == story["scenario"])
        item = blind_story(story, scenario, bid)
        blind.append(item)
        mapping[bid] = {"scenario": story["scenario"], "variant": story["variant"]}
        if item["turns"]:
            try:
                ratings[bid] = judge(meter, item)
            except (ProviderError, ValueError) as exc:
                ratings[bid] = {"error": type(exc).__name__}
    summary = summarize(stories, ratings, mapping, args.turns)
    pairs = paired_summary(stories, ratings, mapping, scenarios)
    report = {"mode": "MOCK" if args.mock else "LIVE", "model": settings.llm_model,
              "rubric_version": RUBRIC_VERSION,
              "resolved_models": sorted({c["model"] for c in meter.calls if c["model"]}),
              "total_calls": len(meter.calls), "summary": summary, "pairs": pairs, "mapping": mapping,
              "ratings": ratings, "stories": stories, "calls": meter.calls}
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    (out / "blind_stories.json").write_text(json.dumps(blind, ensure_ascii=False, indent=2))
    with (out / "human_annotation.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["blind_id", "turn", "progression_0_to_4", "repetition_0_to_2", "pacing_0_to_2", "constraint_violation", "evidence", "prior_evidence", "before", "after"])
        writer.writerows([s["id"], t["turn"], "", "", "", "", "", "", "", ""] for s in blind for t in s["turns"])
    lines = ["# Adaptive director three-arm pilot (" + report["mode"] + ")", "", f"Total requests: {len(meter.calls)}", "",
             "| Metric | OFF | V2 | V3 |", "|---|---:|---:|---:|"]
    for key in summary["OFF"]:
        vals = [summary[v][key] for v in VARIANTS]
        lines.append("| " + key + " | " + " | ".join("N/A" if v is None else f"{v:.3f}" if isinstance(v, float) else str(v) for v in vals) + " |")
    lines += ["", "## Matched scenarios (seeded histories)", "",
              "| Scenario | Expected first intervention | V2 status | V3 status | V3 gate | OFF/V2/V3 first scores | Matched turns | V3−V2 | V3−OFF |",
              "|---|---|---|---|---|---|---:|---:|---:|"]
    for pair in pairs:
        gate = pair["v3_first_gate"] or {}
        scores = "/".join(str(pair["first_turn_scores"][v]) for v in VARIANTS)
        lines.append(f"| {pair['scenario']} | {pair['expected_intervene']} | {pair['v2_first_status']} | "
                     f"{pair['v3_first_status']} | {gate.get('status')} ({gate.get('similarity', 'N/A')}) | "
                     f"{scores} | {len(pair['matched_turns'])} | {pair['v3_vs_v2_delta']} | {pair['v3_vs_off_delta']} |")
    lines += ["", "Rubric: " + RUBRIC_VERSION + " (progression 0–4, repetition 0–2, pacing 0–2). Not comparable to old 0–3 scores.",
              "Judge scores are exploratory, not human ground truth. Inspect blind stories and annotation sheet.",
              "Early endings and failures reduce coverage; compare paired scenarios, not just pooled means. No deployment."]
    md = "\n".join(lines) + "\n"
    (out / "report.md").write_text(md)
    print(md)
    if not args.mock and (any(not summary[v]["completed_turns"] for v in VARIANTS)
                          or any(1 not in pair["matched_turns"] for pair in pairs)):
        raise SystemExit("Incomplete first-turn paired evaluation; inspect artifacts.")
    if meter.client:
        meter.client.close()


if __name__ == "__main__":
    main()
