"""Procedure value and exploration schedules govern full autonomous actions."""

from acceptance.syn_agent.experiments import carry, initial, run


def test_periodic_exploration_then_exploitation(tmp_path):
    model = initial(mode="LOCAL", explore=2)
    _, waiting = run(tmp_path / "waiting", model)
    assert waiting["selected"] is None and waiting["memory"]["round"] == 1, "untrained procedure escaped the exploration schedule"
    next_model = carry(tmp_path / "waiting")
    result, exploring = run(tmp_path / "exploring", next_model, variant="heldout")
    assert result["outcome"] == "FULL" and exploring["selected"]["review"]["exploration"], "scheduled exploration did not execute"
    trained = carry(tmp_path / "exploring")
    result, exploiting = run(tmp_path / "exploiting", trained)
    assert result["outcome"] == "FULL" and not exploiting["selected"]["review"]["exploration"], "learned exploitation ignored the schedule"
    assert exploiting["memory"]["round"] == 3, "durable retention counted as another decision round"


def test_normalized_value_does_not_prefer_frequency_alone(tmp_path):
    model = initial(mode="LOCAL")
    generic = model["procedures"][0]
    generic["id"] = "b-general"
    model["procedures"].append({**generic, "id": "a-context", "task_terms": ["sum", "caller"]})
    for name in ("frequent-first", "frequent-second"):
        result, agent = run(tmp_path / name, model)
        assert result["outcome"] == "FULL" and agent["selected"]["review"]["procedure"] == "b-general", "frequency fixture did not train the general procedure"
        model = carry(tmp_path / name)
    result, specialized = run(tmp_path / "rare", model, variant="heldout")
    assert result["outcome"] == "FULL" and specialized["selected"]["review"]["procedure"] == "a-context", "exploration did not observe the new context"
    model = carry(tmp_path / "rare")
    model["explore_every"] = 0
    result, chosen = run(tmp_path / "normalized", model, variant="heldout")
    assert result["outcome"] == "FULL", "normalized ranking failed normal verification"
    assert {row["procedure"]: row["support"] for row in chosen["memory"]["policy_weights"]} == {"b-general": 2, "a-context": 1}, "fixture did not separate frequency from value"
    assert chosen["selected"]["review"]["procedure"] == "a-context", "observation frequency replaced normalized value and stable tie breaking"
