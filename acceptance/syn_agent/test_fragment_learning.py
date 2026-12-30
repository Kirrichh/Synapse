"""Durable transitions with synthetic feedback. Real verification is a separate Gold series."""
from copy import deepcopy

import pytest

from acceptance.syn_agent.test_study_transitions import decide as transition, digest, request

POINTS = [(0, 0), (0, 2), (1, 0), (2, 3), (3, 1), (3, 3), (1, 2), (2, 1)]
SPARSE = [(0, 0), (0, 1), (1, 0)]


def decide(folder, value):
    folder.mkdir(parents=True, exist_ok=True)
    return transition(folder, value)


def lesson(name, fn, model=None, *, source=False, points=POINTS):
    mode = ("polynomial examples using a, b, 1 and +, -, * at depth <= 2" if source
            else "verified polynomial fragments at depth <= 3")
    text = f"# syn-study {name}\n# inputs: nonnegative\n"
    text += "".join(f"# case: {x} {y} {fn(x, y)}\n" for x, y in points)
    text += f"# end-study\ndef {name}(a, b):\n    raise NotImplementedError\n\n"
    value = request({"src/calc.py": text}, f"Implement {name} in src/calc.py from {mode}.")
    value["event"]["invocation_id"] = name
    if model:
        value.update(deepcopy(model))
    return value


def teach(folder, value):
    out = decide(folder / "begin", value)
    assert out["action"] == "RETAIN_LOCAL"
    candidate = out["candidate"]
    value.update(memory=out["memory"], feedback=[])
    value["event"].update(kind="LOCAL_READY", candidate=candidate, proposal_sha256=digest(candidate))
    accepted = decide(folder / "ready", value)
    assert accepted["action"] == "SUBMIT_LOCAL" and accepted["candidate"] == candidate
    memory = accepted["memory"]
    episode = memory["episodes"][-1]
    evidence = dict(namespace=memory["namespace"], task=episode["task"], proposal=episode["proposal"],
                    decision=episode["id"], source=digest(["synthetic", episode["id"]]),
                    terminal="FULL", c1="GOLD_APPLIED_WITH_EVIDENCE", oracle=True, infra=False)
    return dict(memory=memory, feedback=[evidence])


@pytest.fixture(scope="module")
def sequence(tmp_path_factory):
    base = tmp_path_factory.mktemp("lessons")
    first = teach(base / "one", lesson("first", lambda a, b: a*a+b, source=True))
    second = teach(base / "two", lesson("second", lambda a, b: b*b-a, first, source=True))
    third = teach(base / "three", lesson("third", lambda a, b: a*a*b, second))
    return first, second, third


def target(model, points=POINTS):
    return lesson("transfer", lambda a, b: a**4*b, model, points=points)


def test_promotion_requires_independent_confirmation(tmp_path, sequence):
    first, second, third = sequence
    for i, model in enumerate([None, first, second, dict(third, feedback=[])]):
        result = decide(tmp_path / str(i), target(model))
        assert result["action"] == "ABSTAIN"
        assert result["review"]["reason"] == ("NO_SHARED_FRAGMENT" if i < 2 else "NO_HIERARCHICAL_FIT")
    result = decide(tmp_path / "verified", target(third))
    assert result["action"] == "RETAIN_LOCAL"
    review = result["review"]
    assert review["basis_keys"] == [m["feedback"][0]["task"] for m in sequence]
    assert "recipe" not in review
    obs = review["observations"][0]
    assert obs["layer"] == "left" and obs["recipe"]["fragment"] == ["*", 0, 0]
    assert obs["evidence_refs"] == [m["feedback"][0]["source"] for m in sequence]


def test_select_query_then_recheck(tmp_path, sequence):
    points = list(SPARSE)
    for i, (x, y, count) in enumerate([(2, 2, 7), (1, 2, 2)]):
        out = decide(tmp_path / str(i), target(sequence[-1], points))
        assert out["action"] == "ABSTAIN" and not out["candidate"]["diff_text"]
        obs = out["review"]["observations"][0]
        assert obs["kind"] == "next_experiment" and obs["hypotheses"] == count
        assert (obs["a"], obs["b"]) == (x, y)
        if i == 0:
            assert obs["predictions"] == [8, 16, 32, 64] and obs["counts"] == [2, 1, 2, 2]
        points.append((x, y))
    # The recipe is now unique, but six other polynomials still fit.
    challenged = decide(tmp_path / "challenge", target(sequence[-1], points))
    assert challenged["action"] == "ABSTAIN"
    probe, witness = challenged["review"]["observations"]
    assert probe["hypotheses"] == 7 and (probe["a"], probe["b"]) == (2, 3)
    assert witness["kind"] == "counterexample"
    assert witness["first_value"] != witness["second_value"]
    points.append((2, 3))
    result = decide(tmp_path / "resolved", target(sequence[-1], points))
    assert result["action"] == "RETAIN_LOCAL"
    original, proof = result["review"]["observations"]
    assert original["layer"] == "left" and proof["kind"] == "depth_three_unique"


def test_reject_false_certainty(tmp_path, sequence):
    points = SPARSE + [(2, 2)]
    def task():
        return lesson("transfer", lambda a, b: 4*a*b, sequence[-1], points=points)
    refused = decide(tmp_path / "conflict", task())
    assert refused["action"] == "ABSTAIN" and not refused["candidate"]["diff_text"]
    probe, witness = refused["review"]["observations"]
    assert probe["hypotheses"] == 339 and probe["worst_remaining"] == 115
    assert (witness["a"], witness["b"], witness["first_value"]) == (1, 2, 4)
    assert witness["second_value"] != 4
    points.append((1, 2))
    assert decide(tmp_path / "dismissed", task())["review"]["reason"] == "NO_HIERARCHICAL_FIT"


@pytest.mark.parametrize("left,right,goal,branch", [
    (lambda a,b: a+a+b, lambda a,b: b+b-a, lambda a,b: 2*a*b, ["+",0,0]),
    (lambda a,b: (a+1)*b, lambda a,b: a+1-b, lambda a,b: b-a-1, ["+",0,2]),
])
def test_hidden_branches(tmp_path, left, right, goal, branch):
    first = teach(tmp_path / "one", lesson("first", left, source=True))
    second = teach(tmp_path / "two", lesson("second", right, first, source=True))
    value = lesson("transfer", goal, second)
    result = decide(tmp_path / "learned", value)
    assert result["action"] == "RETAIN_LOCAL"
    assert result["review"]["recipe"]["fragment"] == branch
    assert result["review"]["basis_keys"] == [m["feedback"][0]["task"] for m in (first,second)]
    value["commands"] = [dict(op="FORGET", namespace=value["namespace"], key=first["feedback"][0]["task"])]
    assert decide(tmp_path / "forgotten", value)["review"]["reason"] == "NO_SHARED_FRAGMENT"


@pytest.mark.parametrize("op", ["FORGET", "COMPACT"])
@pytest.mark.parametrize("index", [0, 1, 2])
def test_transitive_invalidation(tmp_path, sequence, op, index):
    value = target(sequence[-1])
    key = sequence[index]["feedback"][0]["task"]
    value["commands"] = [dict(op=op, namespace=value["namespace"], key=key)]
    result = decide(tmp_path, value)
    assert result["action"] == "ABSTAIN"
    if op == "FORGET":
        assert not any("recipe" in s for s in result["memory"]["samples"])


def test_failed_recipe_does_not_teach(tmp_path, sequence):
    value = target(sequence[-1])
    value["feedback"][0].update(terminal="FAILED", oracle=False, c1="GOLD_ORACLE_UNRESOLVED")
    assert decide(tmp_path, value)["review"]["reason"] == "NO_HIERARCHICAL_FIT"
