"""Independent outcomes teach procedure selection, never self-reported success."""

import copy

from acceptance.syn_agent.experiments import carry, initial, put, run


def test_independent_failure_and_success_select_different_procedures(tmp_path):
    model = initial(mode="LOCAL")
    first = model["procedures"][0]
    first.update(id="a-unreliable", memory_key="unreliable.replacement")
    second = {**first, "id": "b-reliable", "memory_key": "reliable.replacement"}
    model["procedures"].append(second)
    model["commands"] = [put("unreliable.replacement", "a + b if a < 10 else 0", "unreliable-v1"),
                         put("reliable.replacement", "a + b", "reliable-v1")]
    failed, bad = run(tmp_path / "failed", model)
    assert failed["c1_status"] == "GOLD_ORACLE_UNRESOLVED", "negative training did not reach independent oracle"
    assert bad["selected"]["review"]["procedure"] == "a-unreliable", "exploration tie was not deterministic"
    next_model = carry(tmp_path / "failed")
    passed, good = run(tmp_path / "passed", next_model, variant="heldout")
    assert passed["outcome"] == "FULL", "exploration did not find the other procedure"
    assert good["selected"]["review"]["procedure"] == "b-reliable", "exploration repeated an observed failure"
    assert [s["label"] for s in good["memory"]["samples"]] == [-1], "oracle failure was not learned"
    trained = carry(tmp_path / "passed")
    trained["explore_every"] = 0
    result, selected = run(tmp_path / "selected", trained)
    assert result["outcome"] == "FULL", "learned ranking did not solve the next task"
    assert selected["selected"]["review"]["procedure"] == "b-reliable", "failed procedure outranked successful procedure"
    assert not selected["selected"]["review"]["exploration"], "evaluation still used exploration"
    assert [s["label"] for s in selected["memory"]["samples"]] == [-1, 1], "independent outcomes lost their signs"


def test_check_failure_without_oracle_is_not_a_training_label(tmp_path):
    model = initial(mode="LOCAL")
    model["commands"][0]["value"] = "a * b"
    failed, _ = run(tmp_path / "failed", model)
    assert failed["outcome"] != "FULL" and failed["c1_status"] != "GOLD_ORACLE_UNRESOLVED", "fixture failed at the wrong boundary"
    next_model = carry(tmp_path / "failed")
    next_model["explore_every"] = 0
    resumed, agent = run(tmp_path / "next", next_model, variant="heldout")
    assert resumed["agent_status"] == "COMPLETED" and agent["transitions"], "missing verdict broke the next decision"
    assert agent["memory"]["samples"] == [] and agent["memory"]["policy_weights"] == [], "non-oracle failure became training evidence"


def test_feedback_is_idempotent_and_bound_to_submitted_decision(tmp_path):
    seed = initial(mode="LOCAL")
    result, _ = run(tmp_path / "seed", seed)
    assert result["outcome"] == "FULL", "seed did not complete"
    exported = carry(tmp_path / "seed")
    repeated = copy.deepcopy(exported)
    repeated["feedback"] *= 2
    _, agent = run(tmp_path / "repeated", repeated, variant="heldout")
    assert len(agent["memory"]["samples"]) == 1, "duplicate feedback trained twice"
    assert agent["memory"]["policy_weights"][0]["support"] == 1, "duplicate feedback changed support"

    forged = copy.deepcopy(exported)
    forged["feedback"][0]["decision"] = "an-unsubmitted-decision"
    bad, _ = run(tmp_path / "unowned", forged, variant="heldout")
    assert bad["agent_status"] == "ERROR" and bad["provider_calls"] == 0, "unsubmitted decision received training credit"
