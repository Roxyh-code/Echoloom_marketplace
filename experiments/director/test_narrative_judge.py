from narrative_judge import StoryRating, TurnRating, validate_batch, indexed_payload
from judge_review import calibration_story


def story():
    return {"scenario": {"history": [[{"text": "We wait."}]], "rules": ["No magic."]},
            "turns": [{"turn": 1, "blocks": [{"text": "We will wait."}]}]}


def rating(**kwargs):
    fields = dict(turn=1, development="none", redundancy="dominant",
                  pace="purposeful", constraint_violation=False, evidence_ref="T1.1",
                  repeat_ref="T1.1", prior_ref="H1.1", reason="test")
    fields.update(kwargs)
    return StoryRating(turns=[TurnRating(**fields)])


def test_evidence_resolves_exact_original_block_and_pace_rule():
    row = validate_batch(rating(), story())["turns"][0]
    assert row["evidence"] == "We will wait."
    assert row["prior_evidence"] == "We wait."
    assert row["pacing"] == 0 and row["pacing_normalized"]
    assert row["pace"] == "purposeful"


def test_future_reference_rejected_and_future_not_sent():
    s = story()
    s["prior_turns"] = [{"turn": 2, "blocks": [{"text": "FUTURE_SECRET"}]}]
    assert "FUTURE_SECRET" not in str(indexed_payload(s))
    result = validate_batch(rating(prior_ref="T2.1"), s)
    assert result["errors"][0]["error"] == "unsupported_repetition_ref"


def test_high_score_requires_delta_and_dominant_loop_cannot_be_high():
    s = story()
    assert validate_batch(rating(development="material", before="same", after="same"), s)["errors"][0]["error"] == "missing_specific_delta"
    assert validate_batch(rating(development="material", before="waiting", after="left"), s)["errors"][0]["error"] == "inconsistent_dominant_loop_and_progression"


def test_quiet_pacing_independent_of_progression():
    row = validate_batch(rating(development="texture", redundancy="none",
                                repeat_ref="", prior_ref=""), story())["turns"][0]
    assert row["progression"] == 1 and row["pacing"] == 2


def test_calibration_label_not_in_prompt_payload():
    case = {"id": "SECRET_ID", "category": "SECRET_CATEGORY", "premise": "P",
            "goal": "G", "history": ["Earlier"], "candidate": "Now",
            "expected": {"progression": [0, 1]}}
    assert "expected" not in str(indexed_payload(calibration_story(case, 1)))
    assert "SECRET" not in str(indexed_payload(calibration_story(case, 1)))



def test_judge_prompt_explicitly_requests_json():
    from narrative_judge import judge_messages
    messages = judge_messages(story())
    assert "return one valid JSON object" in messages[0]["content"]
    assert "JSON schema" in messages[0]["content"]


def test_json_mode_preflight_and_api_failure_stops_requests():
    import httpx
    import pytest
    from types import SimpleNamespace
    from openai import BadRequestError
    from echoloom.config import Settings
    from echoloom.providers import ProviderError
    from narrative_judge import judge_messages
    from runner import Meter

    meter = Meter(Settings(), mock=True)
    with pytest.raises(ProviderError):
        meter.request([{"role": "system", "content": "Return an object."}],
                      StoryRating, "judge")
    assert meter.fatal_request_error == {"error": "MissingJSONInstruction"}
    assert meter.calls == []

    meter = Meter(Settings(), mock=True)
    meter.mock = False
    attempts = []

    def reject(**kwargs):
        attempts.append(kwargs)
        req = httpx.Request("POST", "https://example.invalid")
        response = httpx.Response(400, request=req)
        raise BadRequestError("sensitive body must not be logged", response=response,
                              body={"code": "invalid_value", "param": "messages"})

    meter.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=reject)))
    for _ in range(2):
        with pytest.raises(ProviderError):
            meter.request(judge_messages(story()), StoryRating, "judge")
    assert len(attempts) == len(meter.calls) == 1
    assert meter.fatal_request_error["http_status"] == 400
    assert "sensitive body" not in str(meter.calls)
