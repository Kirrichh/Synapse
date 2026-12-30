"""An independently failed exact action is not repeated as a fresh proposal."""

import pytest

from acceptance.syn_agent.experiments import carry, initial, run


@pytest.mark.parametrize("mode", ["BROKER", "LOCAL"])
def test_exact_failed_action_is_vetoed(tmp_path, mode):
    model = initial(mode=mode)
    model["commands"][0]["value"] = "a + b if a < 10 else 0"
    failed, previous = run(tmp_path / "failed", model, scenario="oracle-reject")
    assert failed["c1_status"] == "GOLD_ORACLE_UNRESOLVED", "negative seed did not reach independent oracle"
    next_model = carry(tmp_path / "failed")
    result, current = run(tmp_path / "repeat", next_model, scenario="oracle-reject")
    assert result["agent_status"] == "COMPLETED", "exact negative evidence broke the agent"
    assert current["task_sha256"] == previous["task_sha256"], "fixture did not repeat the exact task"
    assert current["selected"] is None, "an independently failed exact action was repeated"
    assert current["transitions"][-1]["review"]["reason"] == "EXACT_NEGATIVE_EVIDENCE", "exact negative guard did not decide"
    assert result["provider_calls"] == (3 if mode == "BROKER" else 0), "negative action retry budget differed"
