import ast
import importlib.util
import json
from pathlib import Path

from echoloom.rehearsal_schema import ConsistencyReview

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("reviewer_ab_runner", ROOT / "experiments/prompt_ab/reviewer/runner.py")
ab = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ab)


def test_baseline_matches_production_prompt():
    tree = ast.parse((ROOT / "src/echoloom/rehearsal_graph.py").read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "review_consistency")
    assignment = next(n for n in fn.body if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and n.targets[0].id == "messages")
    expr = assignment.value.elts[0].values[1]
    def resolve(n):
        if isinstance(n, ast.Constant):
            return n.value
        if isinstance(n, ast.Name) and n.id == "schema":
            return json.dumps(ConsistencyReview.model_json_schema())
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
            return resolve(n.left) + resolve(n.right)
        raise AssertionError("Unexpected production prompt AST")
    prompts = ab.prompts()
    assert prompts["A"] == resolve(expr)
    assert prompts["B"].startswith(prompts["A"])
    assert prompts["C"].startswith(prompts["A"])


def test_balanced_fixtures_and_identical_inputs():
    cases = ab.cases()
    assert len(cases) == len({c["id"] for c in cases}) == 50
    for kind in {c["category"] for c in cases}:
        subset = [c for c in cases if c["category"] == kind]
        assert sum(bool(c["expected"]) for c in subset) == 5
        assert len(subset) == 10
        assert {c["language"] for c in subset} == {"en", "zh"}
    rows = ab.run(cases, ab.VARIANTS, 1, ab.mock_invoke)
    assert len(rows) == 150
    for case in cases:
        assert len({r["input_sha256"] for r in rows if r["case_id"] == case["id"]}) == 1
    for variant in ab.VARIANTS:
        summary = ab.summarize([r for r in rows if r["variant"] == variant])
        assert summary["f1"] == summary["all_attempt_exact_match"] == 1
        assert summary["tp"] == summary["tn"] == 25


def test_invalid_schema_and_unsupported_evidence_count_as_failures():
    case = ab.cases()[0]
    invalid = ab.run([case], ["A"], 1, lambda *_: ("not json", {}))
    assert invalid[0]["status"] == "invalid_schema"
    assert ab.summarize(invalid)["all_attempt_exact_match"] == 0
    def wrong(messages, case):
        raw, _ = ab.mock_invoke(messages, case)
        data = json.loads(raw)
        data["issues"][0]["evidence"] = "invented quotation"
        return json.dumps(data), {}
    rows = ab.run([case], ["A"], 1, wrong)
    assert rows[0]["status"] == "invalid_evidence"
    assert ab.summarize(rows)["coverage"] == 0
