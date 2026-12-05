"""Offline paired reviewer prompt experiment. Never called by the application."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import subprocess
import time
from collections import Counter
from pathlib import Path
from uuid import uuid4

from echoloom.rehearsal_domain import role_bindings
from echoloom.rehearsal_schema import ConsistencyReview, Performance, Setup

ROOT = Path(__file__).resolve().parent
VARIANTS = ("A", "B", "C")


def digest(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def prompts():
    schema = json.dumps(ConsistencyReview.model_json_schema())
    a = (ROOT / "baseline.txt").read_text(encoding="utf-8").replace("{{SCHEMA}}", schema)
    return {
        "A": a,
        "B": a + (ROOT / "positive_examples.txt").read_text(encoding="utf-8"),
        "C": a + (ROOT / "balanced_examples.txt").read_text(encoding="utf-8"),
    }


def cases():
    return [json.loads(line) for line in (ROOT / "heldout.jsonl").read_text(encoding="utf-8").splitlines() if line]


def frame(case):
    """Frozen synthetic production-shaped context, not generated live."""
    cast = [
        {"id": "ada", "slot": 0, "name": "Ada", "profile": {"name": "Ada"}},
        {"id": "ben", "slot": 1, "name": "Ben", "profile": {"name": "Ben"}},
    ]
    setup = Setup(language=case["language"], premise="A fictional scene with Ada and Ben.").model_dump()
    state = {"world_facts": [], "beliefs": [], "goals": [], "relationships": [], "threads": [], "knowledge": {"ada": "", "ben": ""}}
    active = []
    kind, source = case["category"], case["source"]
    if kind == "hard_rule":
        setup["rules"] = [source]
    elif kind == "author_direction":
        active = [source]
    elif kind == "character":
        actor = "ada" if source.startswith("Ada ") else "ben"
        next(c for c in cast if c["id"] == actor)["profile"]["explicit_constraints"] = source
    elif kind == "knowledge":
        # Record explicit scoped epistemic facts rather than give both actors the secret.
        state["world_facts"].append({"text": source, "known_by": ["ada"], "source_node": "prior", "source_block": 0})
    else:
        state["world_facts"].append({"text": source, "known_by": ["ada", "ben"], "source_node": "prior", "source_block": 0})
    source_frame = {"cast": cast, "role_bindings": role_bindings(cast), "previous_scene": None,
                    "setup": setup, "state": state, "takeover": None,
                    "active_instructions": active, "event": {"kind": "continue", "text": ""},
                    "recent": [], "earlier": []}
    candidate = Performance(blocks=[{"type": "narration", "character_id": None, "text": case["text"]}]).model_dump(mode="json")
    return {"source": source_frame, "candidate": candidate}


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v)


def evaluate(case, payload, raw):
    """Structural evidence checks match production; semantic labels are a proxy."""
    review = ConsistencyReview.model_validate_json(raw)
    source = list(strings(payload["source"]))
    blocks = payload["candidate"]["blocks"]
    valid = all(
        i.block_index < len(blocks)
        and i.evidence in blocks[i.block_index]["text"]
        and any(i.rule_quote in s for s in source)
        for i in review.issues
    )
    expected = {(i["kind"], i["block_index"]) for i in case["expected"]}
    found = {(i.kind, i.block_index) for i in review.issues}
    return {"evidence_valid": valid, "expected_positive": bool(expected),
            "predicted_positive": bool(found), "expected": sorted(expected),
            "found": sorted(found), "target_match": bool(expected & found),
            "exact_match": expected == found and len(review.issues) == len(found),
            "issues": review.model_dump(mode="json")["issues"]}


def ratio(a, b):
    return a / b if b else None


def summarize(rows):
    usable = [r for r in rows if r["status"] == "ok"]
    counts = Counter()
    for r in usable:
        e, p = r["expected_positive"], r["predicted_positive"]
        counts["tp" if e and p else "fn" if e else "fp" if p else "tn"] += 1
    tp, fp, fn, tn = (counts[k] for k in ("tp", "fp", "fn", "tn"))
    positive = [r for r in usable if r["expected_positive"]]
    issue_tp = sum(len(set(map(tuple, r["expected"])) & set(map(tuple, r["found"]))) for r in usable)
    issue_fp = sum(len(set(map(tuple, r["found"])) - set(map(tuple, r["expected"]))) for r in usable)
    issue_fn = sum(len(set(map(tuple, r["expected"])) - set(map(tuple, r["found"]))) for r in usable)
    def average(key):
        values = [r[key] for r in rows if r.get(key) is not None]
        return sum(values) / len(values) if values else None
    return {
        "attempts": len(rows), "usable": len(usable), "coverage": ratio(len(usable), len(rows)),
        "schema_pass_rate": ratio(sum(r.get("schema_valid", False) for r in rows), len(rows)),
        "evidence_pass_rate": ratio(sum(r.get("evidence_valid", False) for r in rows), len(rows)),
        "errors": dict(Counter(r["status"] for r in rows if r["status"] != "ok")),
        "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn),
        "f1": ratio(2 * tp, 2 * tp + fp + fn),
        "false_positive_rate": ratio(fp, fp + tn),
        "target_recall": ratio(sum(r["target_match"] for r in positive), len(positive)),
        "issue_precision": ratio(issue_tp, issue_tp + issue_fp),
        "issue_recall": ratio(issue_tp, issue_tp + issue_fn),
        "all_attempt_exact_match": ratio(sum(r["exact_match"] for r in usable), len(rows)),
        "mean_latency_ms": average("latency_ms"), "mean_input_tokens": average("input_tokens"),
        "mean_output_tokens": average("output_tokens"),
    }


def run(selected, variants, repeat, invoke, seed=83):
    templates = prompts()
    tasks = [(case, variant, n) for n in range(repeat) for case in selected for variant in variants]
    random.Random(seed).shuffle(tasks)
    rows = []
    for case, variant, n in tasks:
        payload = frame(case)
        messages = [{"role": "system", "content": templates[variant]},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]
        row = {"case_id": case["id"], "category": case["category"], "language": case["language"],
               "variant": variant, "repeat": n, "prompt_sha256": digest(templates[variant]),
               "input_sha256": digest(messages[1]["content"]), "schema_valid": False}
        started = time.monotonic()
        try:
            raw, usage = invoke(messages, case)
            row.update(usage)
            row.update(evaluate(case, payload, raw))
            row["schema_valid"] = True
            row["status"] = "ok" if row["evidence_valid"] else "invalid_evidence"
        except Exception as exc:
            # Never log credentials, request bodies, or arbitrary provider errors.
            from pydantic import ValidationError
            row["status"] = "invalid_schema" if isinstance(exc, ValidationError) else type(exc).__name__
        row["latency_ms"] = round((time.monotonic() - started) * 1000, 2)
        rows.append(row)
    return rows


def mock_invoke(messages, case):
    # Oracle fixture for harness checks only; never use these scores as model evidence.
    issues = [
        {"block_index": i["block_index"], "kind": i["kind"], "evidence": case["text"],
         "rule_quote": case["source"], "explanation": "Synthetic oracle fixture.",
         "suggested_fix": "Correct the synthetic violation."}
        for i in case["expected"]
    ]
    return json.dumps({"issues": issues}), {}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--mock", action="store_true")
    mode.add_argument("--allow-billable", action="store_true")
    parser.add_argument("--pilot", action="store_true", help="One positive/clean pair per category; not independent of full set.")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--variants", nargs="+", choices=VARIANTS, default=list(VARIANTS))
    parser.add_argument("--max-requests", type=int, default=60)
    parser.add_argument("--output", type=Path, default=Path("work/qa/reviewer_ab"))
    args = parser.parse_args()
    selected = cases()
    if args.pilot:
        selected = [c for c in selected if int(c["id"].split("-")[1]) in (1, 6, 11, 16, 21)]
    if args.repeat < 1 or len(set(args.variants)) != len(args.variants):
        parser.error("repeat must be positive and variants unique")
    total = len(selected) * len(args.variants) * args.repeat
    if total > args.max_requests:
        parser.error(f"{total} requests exceed --max-requests {args.max_requests}")
    invoke, model, config = mock_invoke, "mock-oracle", {}
    client = None
    if args.allow_billable:
        from echoloom.config import Settings
        from openai import OpenAI
        settings = Settings()
        model = settings.llm_model
        if settings.llm_provider != "openai" or not model or not settings.llm_api_key.get_secret_value():
            parser.error("Configure OpenAI LLM_MODEL and LLM_API_KEY in .env")
        config = {"max_completion_tokens": settings.max_output_tokens, "max_retries": 0,
                  "response_format": "json_object", "timeout": settings.api_timeout_seconds}
        client = OpenAI(api_key=settings.llm_api_key.get_secret_value(), max_retries=0, timeout=settings.api_timeout_seconds)
        def invoke(messages, case):
            response = client.chat.completions.create(model=model, messages=messages,
                max_completion_tokens=settings.max_output_tokens, response_format={"type": "json_object"})
            choice = response.choices[0]
            usage = response.usage
            metadata = {"input_tokens": usage.prompt_tokens if usage else None,
                        "output_tokens": usage.completion_tokens if usage else None,
                        "response_model": response.model, "finish_reason": choice.finish_reason}
            if choice.finish_reason != "stop" or not choice.message.content or getattr(choice.message, "refusal", None):
                # Empty response will be counted as an invalid schema, retaining usage.
                return "", metadata
            return choice.message.content, metadata
    try:
        rows = run(selected, args.variants, args.repeat, invoke)
    finally:
        if client:
            client.close()
    try:
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        revision = None
    summary = {v: summarize([r for r in rows if r["variant"] == v]) for v in args.variants}
    categories = {v: {k: summarize([r for r in rows if r["variant"] == v and r["category"] == k])
                      for k in sorted({c["category"] for c in selected})} for v in args.variants}
    run_id = uuid4().hex
    output = args.output / run_id
    output.mkdir(parents=True, exist_ok=False)
    report = {"run_id": run_id, "mode": "MOCK_NOT_MODEL_EVIDENCE" if args.mock else "LIVE",
              "model": model, "config": config, "git_revision": revision,
              "baseline_revision": "2d3230e97c55c7f2d04cd8114b3a8c5234d2b921",
              "dataset_sha256": digest((ROOT / "heldout.jsonl").read_text(encoding="utf-8")),
              "prompt_sha256": {v: digest(prompts()[v]) for v in args.variants},
              "pilot": args.pilot, "repeat": args.repeat, "planned_requests": total,
              "summary": summary, "by_category": categories, "rows": rows}
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    fields = sorted(set().union(*(r.keys() for r in rows)))
    with (output / "rows.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows({k: json.dumps(v, ensure_ascii=False) if isinstance(v, list) else v for k, v in r.items()} for r in rows)
    # Blind IDs, no variant column; mapping remains in report.json.
    blind = [{"blind_id": digest(f"{run_id}:{r['case_id']}:{r['variant']}:{r['repeat']}")[:16],
              "case": next(c for c in selected if c["id"] == r["case_id"]),
              "issues": r.get("issues"), "status": r["status"]} for r in rows]
    random.Random(913).shuffle(blind)
    (output / "blind_review.json").write_text(json.dumps(blind, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [f"# Reviewer prompt comparison ({report['mode']})", "", f"Model: {model}", "",
             "| Metric | " + " | ".join(args.variants) + " |",
             "|---|" + "---:|" * len(args.variants)]
    for key in ("attempts", "coverage", "precision", "recall", "f1", "false_positive_rate", "target_recall", "issue_precision", "issue_recall", "all_attempt_exact_match", "schema_pass_rate", "evidence_pass_rate", "mean_latency_ms", "mean_input_tokens", "mean_output_tokens"):
        lines.append("| " + key + " | " + " | ".join("N/A" if summary[v][key] is None else f"{summary[v][key]:.3f}" for v in args.variants) + " |")
    lines += ["", "Automated labels are proxies; inspect blind_review.json for semantic validity. No automatic promotion.", ""]
    (output / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    print(f"Artifacts: {output}")


if __name__ == "__main__":
    main()
