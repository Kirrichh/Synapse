"""Compaction, correction and forgetting govern actual selected actions."""

import copy

import pytest

from acceptance.syn_agent.experiments import act, carry, learned, put, query, run


@pytest.mark.parametrize("mode", ["BROKER", "LOCAL"])
def test_compaction_preserves_weights_and_forget_removes_influence(tmp_path, mode):
    model, _, _ = learned(tmp_path / "training", mode=mode)
    _, control = run(tmp_path / "control", model, scenario="transfer", variant="heldout")
    compacted = copy.deepcopy(model)
    compacted["commands"] = [act("COMPACT", "sum.replacement"), query("sum.replacement")]
    result, compact = run(tmp_path / "compact", compacted, variant="heldout")
    assert result["outcome"] != "FULL" and compact["selected"] is None, "compacted detail authorized an action"
    assert compact["transitions"][-1]["review"]["reason"] == "MEMORY_RECHECK_REQUIRED", "reminder did not affect decision"
    assert compact["memory"]["weights"] == control["memory"]["weights"], "compaction changed learned weights"
    assert compact["memory"]["policy_weights"] == control["memory"]["policy_weights"], "compaction changed procedure weights"
    recalled = compact["transitions"][0]["recalls"][0]
    assert recalled["status"] == "REMINDER" and recalled["records"] == [], "compaction exposed a fact"
    trace = recalled["reminders"][0]
    assert trace["verified_success"] and not trace["execution_authority"] and not trace["details_retained"], "trace lost its non-executable effect"
    assert not compact["memory"]["facts"], "compacted fact remained active"
    assert not any(e["fact_key"] == "sum.replacement" for e in compact["memory"]["episodes"]), "compacted decision details remained active"

    erased_model = carry(tmp_path / "compact")
    erased_model["commands"] = [act("FORGET", "sum.replacement"), query("sum.replacement")]
    _, erased = run(tmp_path / "erase", erased_model, variant="heldout")
    assert erased["memory"]["samples"] == [] and erased["memory"]["policy_weights"] == [], "forget retained learned influence"
    assert erased["memory"]["traces"] == [], "forget retained a reminder"
    assert erased["memory"]["weights"] == [0] * 8, "forget retained global weights"
    assert erased["transitions"][0]["recalls"][0]["status"] == "UNKNOWN", "forgotten fact resurfaced"


@pytest.mark.parametrize("change", ["fact", "procedure"])
def test_changed_basis_cannot_reuse_old_learning(tmp_path, change):
    model, _, _ = learned(tmp_path / "training", mode="LOCAL")
    if change == "fact":
        model["commands"] = [put("sum.replacement", "a + b", "sum-v2", replaces="sum-v1")]
    else:
        model["procedures"][0]["task_terms"] = ["sum", "return"]
    result, agent = run(tmp_path / "changed", model, variant="heldout")
    assert result["outcome"] != "FULL" and agent["selected"] is None, "old learning authorized a changed basis"
    assert len(agent["memory"]["samples"]) == 1, "basis revision silently erased historical evidence"


def test_conflicting_applicable_memory_stops_local_action(tmp_path):
    model, _, _ = learned(tmp_path / "training", mode="LOCAL")
    model["commands"] = [put("sum.replacement", "a * b", "competing-observation")]
    result, agent = run(tmp_path / "conflict", model, variant="heldout")
    assert result["outcome"] != "FULL" and agent["selected"] is None, "conflicting facts authorized a local action"
    assert agent["transitions"][0]["review"]["reason"] == "MEMORY_CONFLICT", "conflict was ignored"
