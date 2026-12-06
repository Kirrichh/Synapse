"""Local plans cover all declared effects before submission to Synapse."""

from acceptance.syn_agent.experiments import initial, run


def test_local_procedure_can_modify_multiple_delivered_files(tmp_path):
    result, agent = run(tmp_path / "multi", initial(mode="LOCAL"), variant="multi-covered")
    assert result["agent_status"] == "COMPLETED", "multiple-file planning failed"
    assert result["outcome"] == "FULL" and result["oracle_resolved"], "multiple-file patch did not satisfy the oracle"
    assert result["provider_calls"] == 0 and agent["selected"] is not None, "multiple-file plan depended on a model"
    assert agent["selected"]["features"][3] == 1, "multiple-file decision was not represented in learning"


def test_local_procedure_refuses_an_incomplete_effect_set(tmp_path):
    result, agent = run(tmp_path / "missing", initial(mode="LOCAL"), variant="multi-missing")
    assert result["agent_status"] == "COMPLETED", "incomplete effect handling failed"
    assert agent["selected"] is None, "a local plan omitted a required path modification"
    assert result["provider_calls"] == 0 and result["outcome"] != "FULL", "an incomplete plan was accepted"
