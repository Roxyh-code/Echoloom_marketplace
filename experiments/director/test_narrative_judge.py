import pytest

from narrative_judge import StoryRating, TurnRating, validate_batch
from judge_review import calibration_story, matches


def test_exact_quotes_and_temporal_boundary():
    story = {"scenario": {"history": [[{"text": "Wait for me."}]]}, "turns": [
        {"turn": 1, "blocks": [{"text": "I will wait."}]},
        {"turn": 2, "blocks": [{"text": "A letter arrives."}]},
    ]}
    def rating(turn, evidence, prior):
        return TurnRating(turn=turn, progression=0, repetition_severity=2, pacing=0,
                          constraint_violation=False, evidence=evidence,
                          prior_evidence=prior, reason="test")
    result = validate_batch(StoryRating(turns=[
        rating(1, "I will wait.", "A letter arrives."),
        rating(2, "A letter arrives.", "Wait for me."),
    ]), story)
    assert result["errors"][0]["error"] == "unsupported_prior_quote"
    assert [r["turn"] for r in result["turns"]] == [2]


def test_high_score_requires_delta():
    story = {"scenario": {"history": []}, "turns": [{"turn": 1, "blocks": [{"text": "They nod."}]}]}
    result = validate_batch(StoryRating(turns=[TurnRating(
        turn=1, progression=3, repetition_severity=0, pacing=2,
        constraint_violation=False, evidence="They nod.", reason="test",
        before="same", after="same")]), story)
    assert not result["turns"]
    assert result["errors"][0]["error"] == "missing_specific_delta"


def test_calibration_label_not_in_prompt_payload():
    case = {"id": "SECRET_ID", "category": "SECRET_CATEGORY", "premise": "P",
            "goal": "G", "history": ["Earlier"], "candidate": "Now",
            "expected": {"progression": [0, 1]}}
    payload = calibration_story(case, 1)
    assert "expected" not in str(payload) and "SECRET" not in str(payload)


def test_dominant_loop_cannot_be_high_progression():
    story = {"scenario": {"history": [[{"text": "We wait."}]]},
             "turns": [{"turn": 1, "blocks": [{"text": "We wait."}]}]}
    result = validate_batch(StoryRating(turns=[TurnRating(
        turn=1, progression=3, repetition_severity=2, pacing=0, constraint_violation=False,
        evidence="We wait.", prior_evidence="We wait.", before="waiting", after="still waiting",
        reason="test")]), story)
    assert result["errors"][0]["error"] == "inconsistent_dominant_loop_and_progression"
