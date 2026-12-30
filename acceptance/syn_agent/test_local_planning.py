"""Autonomous patch construction is checked by the unchanged system oracle."""

import pytest

from acceptance.syn_agent.experiments import initial, run


@pytest.mark.parametrize("variant", ["training", "unicode"])
def test_local_multiline_edit_is_verified_without_a_model(tmp_path, variant):
    model = initial(mode="LOCAL")
    model["commands"][0]["value"] = "(\n        a + b\n    )"
    result, agent = run(tmp_path / "multiline", model, variant=variant)
    assert result["agent_status"] == "COMPLETED", "local planning failed"
    assert result["outcome"] == "FULL" and result["oracle_resolved"], "constructed multiline patch did not satisfy the oracle"
    assert result["provider_calls"] == 0 and agent["selected"] is not None, "local planning depended on a model"


@pytest.mark.parametrize("variant", ["ambiguous", "overlap"])
def test_ambiguous_literal_is_not_applied(tmp_path, variant):
    model = initial(mode="LOCAL")
    if variant == "overlap":
        model["procedures"][0]["old"] = "aa"
    result, agent = run(tmp_path / "ambiguous", model, variant=variant)
    assert result["agent_status"] == "COMPLETED", "ambiguity handling failed"
    assert result["provider_calls"] == 0 and agent["selected"] is None, "ambiguous replacement produced an action"
    assert agent["transitions"][0]["review"]["reason"] == "AMBIGUOUS_OLD_TEXT", "overlapping matches were not counted"


def test_unsupported_line_endings_are_refused(tmp_path):
    result, agent = run(tmp_path / "no-newline", initial(mode="LOCAL"), variant="no-newline")
    assert result["agent_status"] == "ERROR" and result["provider_calls"] == 0, "unsupported source text was changed"
    assert agent["selected"] is None and agent["failed_transition"] is not None, "refused durable decision was not retained"
