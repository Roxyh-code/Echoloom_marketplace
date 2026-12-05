import json
from copy import deepcopy

import pytest
from echoloom.providers import ProviderError
from echoloom.rehearsal_graph import build_rehearsal_graph
from echoloom.rehearsal_schema import DirectorPlan
from langgraph.checkpoint.sqlite import SqliteSaver
from test_rehearsal_quality import QualityProvider, inputs


class DirectorProvider(QualityProvider):
    def __init__(self, base, mode):
        super().__init__(base)
        self.mode = mode
        self.director_calls = []
        self.writer_calls = []

    def rehearsal_director(self, messages):
        self.director_calls.append(messages)
        if self.mode == "fail":
            raise ProviderError("simulated timeout")
        if self.mode == "invalid":
            return {"intervene": True, "reason": "stalled", "next_objective": "", "suggested_beats": []}
        return DirectorPlan(
            intervene=self.mode == "advice",
            reason="Repeated disagreement" if self.mode == "advice" else "Natural progress",
            next_objective="Explore a compromise" if self.mode == "advice" else "",
            suggested_beats=["Suggest an alternative"] if self.mode == "advice" else [],
        )

    def rehearsal_once(self, messages):
        self.writer_calls.append(messages)
        return super().rehearsal_once(messages)


def with_history(initial):
    initial = deepcopy(initial)
    doc, v = initial["document"], initial["scene_version"]
    for i in range(2):
        key = f"prior-{i}"
        doc["nodes"][key] = {
            "id": key,
            "parent": v["head"],
            "blocks": [{"type": "narration", "character_id": None, "text": "They discuss the same problem."}],
            "reason": "continue",
            "state": deepcopy(doc["initial_state"]),
        }
        v["head"] = key
    doc["nodes"]["sibling"] = {
        "id": "sibling", "parent": None,
        "blocks": [{"text": "PRIVATE_SIBLING_BRANCH"}],
    }
    return initial


@pytest.mark.parametrize(
    "mode,enabled,history,expected",
    [
        ("advice", False, True, "disabled"),
        ("advice", True, False, "skipped"),
        ("advice", True, True, "advised"),
        ("none", True, True, "no_intervention"),
        ("fail", True, True, "degraded"),
        ("invalid", True, True, "degraded"),
    ],
)
def test_director_is_optional_and_advisory(setup, tmp_path, mode, enabled, history, expected):
    base, settings, initial = inputs(setup)
    settings = settings.model_copy(update={"rehearsal_director_enabled": enabled})
    if history:
        initial = with_history(initial)
    provider = DirectorProvider(base, mode)
    with SqliteSaver.from_conn_string(str(tmp_path / "director.db")) as cp:
        result = build_rehearsal_graph(provider, settings, cp).invoke(
            initial, {"configurable": {"thread_id": "test"}}, durability="sync"
        )
    assert result["director_status"] == expected
    assert len(provider.director_calls) == int(enabled and history)
    assert len(provider.writer_calls) == 1
    frame = json.loads(provider.writer_calls[0][-1]["content"])
    assert ("director_advice" in frame) == (expected == "advised")
    review_frame = json.loads(provider.last_review_messages[-1]["content"])["source"]
    assert "director_advice" not in review_frame
    assert "director_advice" not in json.loads(result["messages"][-1]["content"])
    assert "PRIVATE_SIBLING_BRANCH" not in json.dumps(provider.director_calls)
    assert result["quality_status"] == "no_issue_found"


def test_director_gate_skips_takeover_and_explicit_event():
    from echoloom.rehearsal_director import eligible
    frame = {"event": {"kind": "continue", "text": ""}, "recent": [{}, {}], "takeover": "actor-a"}
    assert not eligible([{"content": json.dumps(frame)}])
    frame["takeover"] = None
    frame["event"]["kind"] = "direction"
    assert not eligible([{"content": json.dumps(frame)}])
    frame["event"] = {"kind": "continue", "text": "Leave the station"}
    assert not eligible([{"content": json.dumps(frame)}])


def test_director_abstention_defaults_and_invalid_advice():
    plan = DirectorPlan(intervene=False, reason="A quiet meaningful scene.")
    assert plan.next_objective == "" and plan.suggested_beats == []
    with pytest.raises(ValueError):
        DirectorPlan(intervene=True, reason="Stalled.")
    with pytest.raises(ValueError):
        DirectorPlan(intervene=False, reason="No issue", next_objective="Force a change")
