"""Cross-task reuse through the ordinary CLI, operator handoff and independent oracle."""

from acceptance.syn_agent.experiments import act, carry, initial, run


def test_recurrence_learn_then_transfer(tmp_path):
    cold = initial(mode="LOCAL", explore=0)
    cold.update(commands=[], procedures=[])
    first, training = run(tmp_path / "training", cold, scenario="recurrence")
    assert first["outcome"] == "FULL" and first["oracle_resolved"], "formula failed independent checks"
    assert first["provider_calls"] == 0 and not training["memory"]["samples"]
    assert training["selected"]["review"]["reason"] == "LOCAL_RECURRENCE_SYNTHESIS"
    assert training["selected"]["review"]["observations"][0]["lines"] == [1]

    model = carry(tmp_path / "training")
    passed, learned = run(tmp_path / "learned", model, scenario="recurrence", variant="heldout")
    assert passed["outcome"] == "FULL" and passed["oracle_resolved"], "learned recurrence did not transfer"
    assert passed["provider_calls"] == 0 and learned["task_sha256"] != training["task_sha256"]
    assert learned["selected"]["review"]["reason"] == "LOCAL_RECURRENCE_RECALL"
    evidence = learned["selected"]["review"]["observations"][0]
    assert evidence["evidence_refs"] == [model["feedback"][0]["source"]]
    assert [s["label"] for s in learned["memory"]["samples"]] == [1]

    control, baseline = run(tmp_path / "cold", cold, scenario="recurrence", variant="heldout")
    assert control["agent_status"] == "COMPLETED" and control["provider_calls"] == 0
    assert baseline["task_sha256"] == learned["task_sha256"]
    assert baseline["selected"] is None and control["outcome"] == "NO_CANDIDATE"

    erased = carry(tmp_path / "learned")
    erased["commands"] = [act("FORGET", "recurrence.multiply.0.1")]
    result, after = run(tmp_path / "erased", erased, scenario="recurrence", variant="heldout")
    assert result["agent_status"] == "COMPLETED" and result["provider_calls"] == 0
    assert after["task_sha256"] == learned["task_sha256"]
    assert after["selected"] is None and result["outcome"] == "NO_CANDIDATE"
    assert after["memory"]["samples"] == [] and after["memory"]["episodes"] == []
