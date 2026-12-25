"""Run reference controls and optionally re-score frozen synthetic V3 stories."""
import csv
import json
from pathlib import Path
from uuid import uuid4

from narrative_judge import RUBRIC_VERSION

ROOT = Path(__file__).resolve().parent


def block(text):
    return {"type": "narration", "character_id": None, "text": text}


def calibration_story(case, index):
    # No reference labels, category, or expected scoring passed to judge.
    return {"id": f"C{index:02d}", "scenario": {"premise": case["premise"],
            "goal": case["goal"], "rules": case.get("rules", []),
            "history": [[block(s)] for s in case["history"]]},
            "turns": [{"turn": 1, "blocks": [block(case["candidate"])]}]}


def matches(rating, expected):
    return {
        "progression": expected["progression"][0] <= rating["progression"] <= expected["progression"][1],
        "repetition": rating["repetition_severity"] in expected["repetition"],
        "pacing": rating["pacing"] in expected["pacing"],
        "constraint": rating["constraint_violation"] == expected["constraint_violation"],
    }


def calibrate(meter, judge, filename="judge_controls.json"):
    cases = json.loads((ROOT / filename).read_text())
    rows = []
    for i, case in enumerate(cases, 1):
        rating = judge(meter, calibration_story(case, i))
        actual = rating["turns"][0] if rating["turns"] else None
        checks = matches(actual, case["expected"]) if actual else {}
        rows.append({"id": case["id"], "category": case["category"],
                     "expected": case["expected"], "actual": actual,
                     "checks": checks, "passed": bool(checks) and all(checks.values()),
                     "errors": rating["errors"]})
    n = len(rows)
    coverage = sum(r["actual"] is not None for r in rows)
    loop_rows = [r for r in rows if r["expected"]["repetition"] == [2]]
    quiet_rows = [r for r in rows if r["category"] == "quiet"]
    metrics = {
        "cases": n, "valid": coverage, "all_dimensions_passed": sum(r["passed"] for r in rows),
        "dimension_passes": {k: sum(r["checks"].get(k, False) for r in rows)
                             for k in ("progression", "repetition", "pacing", "constraint")},
        "dominant_loop_detected": sum(bool(r["actual"] and r["actual"]["repetition_severity"] == 2) for r in loop_rows),
        "dominant_loop_total": len(loop_rows),
        "quiet_controls_passed": sum(r["passed"] for r in quiet_rows),
        "quiet_controls_total": len(quiet_rows),
        "pacing_normalized": sum(bool(r["actual"] and r["actual"].get("pacing_normalized")) for r in rows),
    }
    # Predeclared development checks; not a claim of human validity.
    metrics["acceptance_passed"] = (coverage == n and metrics["all_dimensions_passed"] >= n - 2
        and metrics["dominant_loop_detected"] == len(loop_rows)
        and metrics["quiet_controls_passed"] == len(quiet_rows))
    return rows, metrics


def run_review(meter, output, source):
    # Import here to avoid circular initialization when runner is invoked as script.
    from runner import judge, summarize, paired_summary
    out = output / uuid4().hex
    out.mkdir(parents=True)
    controls, metrics = calibrate(meter, judge)
    challenge, challenge_metrics = calibrate(meter, judge, "judge_challenge.json")
    passed = metrics["acceptance_passed"] and challenge_metrics["acceptance_passed"]
    report = {"mode": "MOCK" if meter.mock else "LIVE", "rubric_version": RUBRIC_VERSION,
              "calibration": metrics, "controls": controls, "challenge": challenge,
              "challenge_metrics": challenge_metrics, "acceptance_passed": passed}
    lines = ["# Narrative judge evaluation — " + report["mode"], "",
             "Rubric: " + RUBRIC_VERSION, "",
             "## Authored reference controls (not independent human annotations)", "",
             f"Valid: {metrics['valid']}/{metrics['cases']}; all dimensions matched: {metrics['all_dimensions_passed']}/{metrics['cases']}",
             f"Dominant loops detected: {metrics['dominant_loop_detected']}/{metrics['dominant_loop_total']}",
             f"Quiet controls passed: {metrics['quiet_controls_passed']}/{metrics['quiet_controls_total']}",
             f"Predeclared acceptance: {metrics['acceptance_passed']}", "",
             "| Case | Progression | Repetition | Pacing | Constraint | Pass |",
             "|---|---:|---:|---:|---|---|"]
    for row in controls:
        a = row["actual"] or {}
        lines.append(f"| {row['id']} | {a.get('progression')} | {a.get('repetition_severity')} | {a.get('pacing')} | {a.get('constraint_violation')} | {row['passed']} |")
    lines += ["", "## Additional authored challenge (not independent human gold)", "",
              f"Valid: {challenge_metrics['valid']}/{challenge_metrics['cases']}; all dimensions matched: {challenge_metrics['all_dimensions_passed']}/{challenge_metrics['cases']}",
              f"Dominant loops detected: {challenge_metrics['dominant_loop_detected']}/{challenge_metrics['dominant_loop_total']}",
              f"Quiet controls passed: {challenge_metrics['quiet_controls_passed']}/{challenge_metrics['quiet_controls_total']}",
              f"Pacing normalizations (regression/challenge): {metrics['pacing_normalized']}/{challenge_metrics['pacing_normalized']}",
              f"Both suites passed: {passed}", "",
              "| Case | Progression | Repetition | Pacing | Constraint | Pass |",
              "|---|---:|---:|---:|---|---|"]
    for row in challenge:
        a = row["actual"] or {}
        lines.append(f"| {row['id']} | {a.get('progression')} | {a.get('repetition_severity')} | {a.get('pacing')} | {a.get('constraint_violation')} | {row['passed']} |")
    if source and (passed or meter.mock):
        old = json.loads(source.read_text())
        blind = json.loads(source.with_name("blind_stories.json").read_text())
        mapping = old["mapping"]
        # Frozen blind text is unchanged; no generator, director, or embeddings called.
        ratings = {s["id"]: judge(meter, s) for s in blind if s["turns"]}
        new = summarize(old["stories"], ratings, mapping, 3)
        scenarios = json.loads((ROOT / "scenarios.json").read_text())
        pairs = paired_summary(old["stories"], ratings, mapping, scenarios)
        report.update(source_run=47480789721, old_summary=old["summary"], new_summary=new,
                      new_pairs=pairs, mapping=mapping, ratings=ratings)
        (out / "blind_stories.json").write_text(json.dumps(blind, ensure_ascii=False, indent=2))
        with (out / "human_annotation.csv").open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["blind_id", "turn", "progression_0_to_4", "repetition_0_to_2", "pacing_0_to_2", "constraint_violation", "evidence", "prior_evidence", "before", "after"])
            writer.writerows([s["id"], t["turn"], "", "", "", "", "", "", "", ""] for s in blind for t in s["turns"])
        lines += ["", "## Frozen third-round stories: re-scoring only", "",
                  "Old 0–3 and new 0–4 scores are NOT directly comparable.", "",
                  "| Metric | OFF | V2 | V3 |", "|---|---:|---:|---:|"]
        for k in ("completed_turns", "rated_turns", "progression_mean", "meaningful_progress_rate", "repetition_rate", "any_redundancy_rate", "pacing_mean", "constraint_violation_rate", "progression_histogram"):
            lines.append("| " + k + " | " + " | ".join(str(round(new[v][k], 4)) if isinstance(new[v][k], float) else str(new[v][k]) for v in ("OFF", "V2", "V3")) + " |")
        lines += ["", "## Matched scenario differences (new rubric)", "",
                  "| Scenario | Matched turns | V3 minus V2 | V3 minus OFF |", "|---|---:|---:|---:|"]
        for pair in pairs:
            lines.append(f"| {pair['scenario']} | {len(pair['matched_turns'])} | {pair['v3_vs_v2_delta']} | {pair['v3_vs_off_delta']} |")
        lines += ["", "Generation usage in new_summary is copied from the frozen source, not new paid generation."]
    if source and not (passed or meter.mock):
        lines += ["", "Frozen-story rescoring skipped because evaluator controls failed."]
    report["fatal_request_error"] = meter.fatal_request_error
    if meter.fatal_request_error:
        lines += ["", "## API preflight / request failure", "",
                  "Further model requests stopped after a non-retryable request error.",
                  "Diagnostics: " + json.dumps(meter.fatal_request_error),
                  "This is an infrastructure/request failure, not a semantic evaluation result."]
    report["calls"] = meter.calls
    report["total_calls"] = len(meter.calls)
    report["resolved_models"] = sorted({c["model"] for c in meter.calls if c["model"]})
    lines += ["", f"New requests: {len(meter.calls)} (judge only).",
              "If calibration fails, re-scoring remains diagnostic only; no architecture decision. No production changes."]
    md = "\n".join(lines) + "\n"
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    (out / "report.md").write_text(md)
    print(md)
    if not meter.mock and not passed:
        raise SystemExit("Judge reference controls failed; inspect report before interpreting rescoring.")
