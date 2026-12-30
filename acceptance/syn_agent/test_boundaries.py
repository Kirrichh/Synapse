"""Admission-owned state, provider isolation and bounded procedure contracts."""

import copy

import pytest

from acceptance.syn_agent.experiments import act, initial, put, query, run


@pytest.mark.parametrize("corruption", ["namespace", "weight", "operation", "duplicates", "budget"])
def test_invalid_agent_state_is_refused_before_model_use(tmp_path, corruption):
    model = initial()
    if corruption == "namespace":
        model["memory"]["namespace"] = "another-agent"
    elif corruption == "weight":
        model["memory"]["weights"][0] = 1
    elif corruption == "operation":
        model["procedures"][0]["operation"] = "execute-arbitrary-code"
    elif corruption == "duplicates":
        model["procedures"] *= 2
    else:
        model["explore_every"] = -1
    result, _ = run(tmp_path / "refused", model)
    assert result["agent_status"] == "ERROR" and result["provider_calls"] == 0, "invalid agent state was admitted to decision making"


def test_private_memory_stays_local_during_model_retry(tmp_path):
    model = initial()
    model["commands"] += [put("private.note", "AGENT_PRIVATE_CANARY_5d722", "private-v1"), query("private.note")]
    result, agent = run(tmp_path / "private", model, scenario="transfer")
    assert result["outcome"] == "FULL" and result["provider_calls"] == 2, "private-memory retry fixture did not complete"
    assert agent["transitions"][0]["recalls"][0]["records"][0]["value"] == "AGENT_PRIVATE_CANARY_5d722", "fixture did not retrieve private memory"


def test_memory_corrections_history_and_forgetting_remain_supported(tmp_path):
    model = initial(explore=0)
    model["procedures"] = []
    model["commands"] = [put("setting", "old", "old-id"), put("setting", "new", "new-id", replaces="old-id"),
        query("setting", as_of=1), query("setting"), act("FORGET", "setting"), query("setting", as_of=1)]
    result, agent = run(tmp_path / "history", model)
    assert result["outcome"] == "FULL", "unrelated memory commands broke execution"
    observed = [(r["status"], [f["value"] for f in r["records"]]) for r in agent["transitions"][0]["recalls"]]
    assert observed == [("FOUND", ["old"]), ("FOUND", ["new"]), ("UNKNOWN", [])], "historical memory contract changed"


def test_legacy_empty_state_migrates_inside_syn(tmp_path):
    model = initial(explore=0)
    for key in ("execution_mode", "procedures", "explore_every"):
        model.pop(key)
    model["schema"] = "syn-agent.configuration/v2"
    model["memory"]["schema"] = "syn-agent.memory/v1"
    for key in ("round", "policy_weights", "traces"):
        model["memory"].pop(key)
    result, agent = run(tmp_path / "legacy", model)
    assert result["outcome"] == "FULL", "legacy state migration broke normal execution"
    assert agent["memory"]["schema"] == "syn-agent.memory/v3", "state was not migrated by Syn"


def test_retry_limit_is_enforced_by_syn(tmp_path):
    model = initial()
    model["max_calls"] = 2
    result, agent = run(tmp_path / "bounded", model, scenario="transfer-repeat")
    assert result["provider_calls"] == 2, "model call budget was not respected"
    assert result["outcome"] != "FULL" and agent["selected"] is None, "rejected proposal escaped the retry ceiling"
