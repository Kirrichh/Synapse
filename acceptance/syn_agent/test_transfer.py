"""Transfer must change behavior on a fresh task through the complete system."""

import copy

import pytest

from acceptance.syn_agent.experiments import learned, run


@pytest.mark.parametrize("mode", ["BROKER", "LOCAL"])
def test_learned_procedure_transfers_to_another_module(tmp_path, mode):
    model, _, training = learned(tmp_path / "training", mode=mode)
    result, agent = run(tmp_path / "heldout", model, scenario="transfer", variant="heldout")
    assert result["outcome"] == "FULL", "learned procedure failed on held-out task"
    assert agent["task_sha256"] != training["task_sha256"], "fixture did not separate tasks"
    selection = agent["selected"]["review"]
    assert selection["procedure"] == "sum-review" and not selection["exploration"], "learned selection was not used"
    assert selection["score"] > 0 and selection["support"] == 1, "verified feedback did not train selection"
    assert result["provider_calls"] == (2 if mode == "BROKER" else 0), "unexpected provider use on transfer"
    assert len(agent["memory"]["samples"]) == 1, "evaluation result entered training early"
    assert agent["memory"]["samples"][0]["task"] == training["task_sha256"], "training source changed"

    baseline = copy.deepcopy(model)
    baseline["procedures"] = []
    control, control_agent = run(tmp_path / "control", baseline, scenario="transfer", variant="heldout")
    assert control["outcome"] != "FULL", "memory-disabled control unexpectedly solved the fixture"
    if mode == "BROKER":
        assert control["c1_status"] == "GOLD_ORACLE_UNRESOLVED", "control did not reach independent oracle"
        assert control["provider_calls"] == 1, "control changed the provider sequence"
    else:
        assert control_agent["selected"] is None and control["provider_calls"] == 0, "local control invented a skill"


def test_task_and_source_preconditions_bound_transfer(tmp_path):
    model, _, _ = learned(tmp_path / "training")
    for name, scenario, variant in (("other-task", "new-task", "training"), ("other-source", "success", "different-old")):
        result, agent = run(tmp_path / name, model, scenario=scenario, variant=variant)
        assert result["outcome"] == "FULL", "unrelated proposal lost normal system verification"
        assert agent["selected"]["review"]["procedure"] == "public", "experience escaped its applicability conditions"
        assert result["provider_calls"] == 1, "unrelated proposal was delayed"
