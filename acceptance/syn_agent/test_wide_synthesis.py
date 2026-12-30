"""Public CLI contract for independent depth-three polynomial synthesis."""
import pytest

from acceptance.syn_agent.test_fragment_learning import POINTS, SPARSE, decide, lesson
from acceptance.syn_agent.test_study_transitions import digest


def wide(fn, points=POINTS):
    value = lesson("forecast", fn, source=True, points=points)
    task = value["task"]
    task["statement"] = task["statement"].replace("<= 2.", "<= 3.")
    value["event"]["task_sha256"] = digest(task)
    return value


@pytest.mark.parametrize("fn", [lambda x,y: 4*x*y, lambda x,y: -x**3*y, lambda x,y: x**4*y])
def test_independent_expansion(tmp_path, fn):
    out = decide(tmp_path, wide(fn))
    assert out["action"] == "RETAIN_LOCAL"
    review = out["review"]
    assert review["reason"] == "LOCAL_WIDE_SYNTHESIS"
    assert not {"pattern", "recipe", "basis_keys"}.intersection(review)
    proof, = review["observations"]
    assert proof["kind"] == "depth_three_unique" and proof["intermediates"] == 330


def test_truncated_enumeration_is_never_authority(tmp_path):
    result = decide(tmp_path, wide(lambda x,y: 0, SPARSE))
    assert result["action"] == "ABSTAIN" and not result["candidate"]["diff_text"]
    probe, witness = result["review"]["observations"]
    assert probe["partial"] and witness["partial"] and "hypotheses" not in probe
    assert 0 <= probe["a"] <= 2 and 0 <= probe["b"] <= 2
    assert witness["first_value"] != witness["second_value"]


def test_exhausted_observation_budget(tmp_path):
    result = decide(tmp_path, wide(lambda x,y: x+y, [(x,x) for x in range(8)]))
    assert result["action"] == "ABSTAIN"
    assert result["review"]["reason"] == "EXAMPLE_LIMIT"


def test_outside_the_grammar(tmp_path):
    # At (0,0) every expression at depth three has magnitude <= 16.
    result = decide(tmp_path, wide(lambda x,y: 17))
    assert result["action"] == "ABSTAIN" and result["review"]["reason"] == "NO_WIDE_FIT"


def test_no_implicit_expansion(tmp_path):
    value = wide(lambda x,y: x+y)
    value["task"]["statement"] += " Extra instruction."
    result = decide(tmp_path, value)
    assert result["action"] == "ABSTAIN"
    assert result["review"]["reason"] == "INVALID_STUDY_LESSON"
