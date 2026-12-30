"""Exercise policy reuse through LOCAL transitions with exploration disabled."""
from copy import deepcopy
from subprocess import CalledProcessError

import pytest

from acceptance.syn_agent.experiments import act, initial, put
from acceptance.syn_agent.test_fragment_learning import decide, teach
from acceptance.syn_agent.test_study_transitions import digest, request


def task(name, model=None):
    value = request({"src/calc.py": "def add(a, b):\n    return a - b\n"}, "Return the sum " + name)
    value["event"]["invocation_id"] = name
    config = initial(mode="LOCAL")
    procedure, = config["procedures"]
    value["procedures"] = [dict(procedure, signature=digest(procedure))]
    if model:
        value.update(deepcopy(model))
    else:
        value.update(commands=config["commands"], explore_every=1)
    return value


def test_compacted_training_reserves_identity(tmp_path):
    model = teach(tmp_path / "training", task("training"))
    control = decide(tmp_path / "control", task("heldout", model))
    assert control["action"] == "RETAIN_LOCAL" and control["review"]["support"] == 1
    key = "sum.replacement"
    compact = act("COMPACT", key)
    value = task("heldout", model)
    value["commands"] = [compact, put(key, "a * b", "sum-v1")]
    with pytest.raises(CalledProcessError):
        decide(tmp_path / "reinsert", value)
    value["commands"] = [compact, put(key, "a * b", "sum-v2")]
    fresh = decide(tmp_path / "fresh", value)
    assert fresh["action"] == "ABSTAIN"
    assert fresh["memory"]["policy_weights"] == control["memory"]["policy_weights"]
    changed = task("other", dict(memory=fresh["memory"]))
    changed["commands"] = [put("other.key", "a * b", "sum-v1")]
    with pytest.raises(CalledProcessError):
        decide(tmp_path / "cross", changed)
