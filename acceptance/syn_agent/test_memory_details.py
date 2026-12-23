"""Agent-owned factual retrieval and bounded working history stay observable."""

import hashlib

import pytest

from acceptance.syn_agent.experiments import act, initial, put, query, run


def test_lexical_retrieval_conflict_and_idempotent_compaction(tmp_path):
    model = initial(explore=0)
    model["procedures"] = []
    first = put("topic.first", "СЛОЖНЫЙ cache COMPACT_PRIVATE_DETAIL_768b4", "first")
    model["commands"] = [first, dict(first), put("topic.second", "cache secondary", "second"),
        query("", text="cache", limit=2), query("", text="сложный"),
        put("mode", "alpha", "mode-a"), put("mode", "beta", "mode-b"), query("mode"),
        act("COMPACT", "topic.first"), query("topic.first"),
        act("COMPACT", "topic.first"), query("topic.first")]
    result, agent = run(tmp_path / "retrieval", model)
    assert result["outcome"] == "FULL", "valid factual memory commands broke normal verification"
    recalls = agent["transitions"][0]["recalls"]
    assert [f["id"] for f in recalls[0]["records"]] == ["second", "first"], "lexical retrieval order changed"
    assert recalls[0]["as_of"] == 2, "idempotent fact storage changed logical time"
    assert [f["id"] for f in recalls[1]["records"]] == ["first"], "case-normalized Russian retrieval failed"
    assert recalls[2]["status"] == "CONFLICT" and recalls[2]["records"] == [], "contradictory facts became an answer"
    assert recalls[3] == recalls[4] and recalls[3]["status"] == "REMINDER", "repeated compaction changed its effect trace"
    trace = recalls[3]["reminders"][0]
    assert trace["unverified"] and not trace["verified_success"] and not trace["execution_authority"], "unverified compaction invented authority"
    assert all("COMPACT_PRIVATE_DETAIL_768b4" not in f["value"] for f in agent["memory"]["facts"]), "compacted detail remained a fact"


def test_bounded_working_history_leaves_only_an_effect_trace(tmp_path):
    model = initial(explore=0)
    model["procedures"], model["commands"] = [], []
    memo = model["memory"]
    memo["clock"] = 64
    for i in range(64):
        sha = hashlib.sha256(f"invented-unverified-episode-{i}".encode()).hexdigest()
        memo["episodes"].append({"id": f"invented-{i}", "task": sha, "proposal": sha,
            "features": [1, 1, 1, 0, 1, 0, 0, 0], "score": 0, "decision": "DECLINE",
            "outcome": "PROPOSED", "source": "", "tick": i + 1,
            "procedure": "public", "contract": "", "fact_key": "", "fact_id": ""})
    oldest = memo["episodes"][0]
    result, agent = run(tmp_path / "bounded", model)
    assert result["outcome"] == "FULL", "bounded working history broke normal verification"
    assert len(agent["memory"]["episodes"]) == 64 and not any(e["id"] == oldest["id"] for e in agent["memory"]["episodes"]), "old working episode was not compacted"
    traces = agent["memory"]["traces"]
    assert len(traces) == 1 and traces[0]["key"] == oldest["task"] and traces[0]["unverified"], "eviction lost its effect trace"
    assert not traces[0]["details_retained"] and not traces[0]["execution_authority"], "eviction trace retained executable detail"
    assert not agent["memory"]["samples"] and agent["memory"]["weights"] == [0] * 8, "unverified working history trained weights"


@pytest.mark.parametrize("corruption", ["identity", "revival"])
def test_immutable_fact_identity_and_forget_tombstone(tmp_path, corruption):
    model = initial(explore=0)
    model["procedures"] = []
    model["commands"] = [put("setting", "old", "same-id")]
    if corruption == "revival":
        model["commands"].append(act("FORGET", "setting"))
    model["commands"].append(put("setting", "new", "same-id" if corruption == "identity" else "new-id"))
    result, agent = run(tmp_path / "refused", model)
    assert result["agent_status"] == "ERROR" and result["provider_calls"] == 0, "immutable fact or forgotten key was revived"
    assert agent["failed_transition"] is not None, "refused memory transition was not retained"
