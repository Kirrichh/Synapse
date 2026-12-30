"""List synthesis through the durable CLI. Feedback here is synthetic."""
import json
from copy import deepcopy

import pytest

from acceptance.syn_agent.test_fragment_learning import decide, teach
from acceptance.syn_agent.test_study_transitions import request

POINTS = [([], 3), ([-2, 0, 3, -1], 1), ([2, 4, 0], -2), ([-3, 1, 2], 2), ([1, 1, -1], 0), ([0], 1)]


def lesson(name, fn, model=None, *, reuse=False, points=POINTS):
    def encode(v):
        return json.dumps(v, separators=(",", ":"))

    mode = "verified list stages" if reuse else "signed list examples"
    text = f"# syn-list {name}\n"
    text += "".join(f"# case: {encode(a)} | {b} | {encode(fn(a,b))}\n" for a, b in points)
    text += f"# end-list\ndef {name}(a, b):\n    raise NotImplementedError\n\n"
    value = request({"src/calc.py": text}, f"Implement {name} in src/calc.py from {mode}.")
    value["event"]["invocation_id"] = name
    if model:
        value.update(deepcopy(model))
    return value


def odds(a, b):
    return [x**2 for x in a if x % 2]


def weighted(a, b):
    return b * 2**len(a) + sum(x * 2**(len(a)-1-i) for i, x in enumerate(a))


def prefix(a, b):
    values = odds(a, b)
    return [weighted(values[:i], b) for i in range(1, len(values)+1)]


@pytest.fixture(scope="module")
def stages(tmp_path_factory):
    base = tmp_path_factory.mktemp("list-lessons")
    first = teach(base / "one", lesson("squares", odds))
    second = teach(base / "two", lesson("weighted", weighted, first))
    return first, second


def test_selects_zero_to_distinguish_recurrences(tmp_path):
    out = decide(tmp_path / "ambiguous", lesson("weighted", weighted, points=POINTS[:-1]))
    assert out["action"] == "ABSTAIN" and not out["candidate"]["diff_text"]
    assert out["review"]["reason"] == "NEED_EXPERIMENT"
    probe, = out["review"]["observations"]
    assert probe["hypotheses"] == 2 and probe["worst_remaining"] == 1
    assert (probe["a"], probe["b"]) == ([0], 1)
    assert {probe["first_value"], probe["second_value"]} == {1, 2}
    solved = decide(tmp_path / "resolved", lesson("weighted", weighted))
    assert solved["action"] == "RETAIN_LOCAL" and solved["review"]["list_stage"]["factor"] == 2


def test_independent_and_recalled_paths(tmp_path, stages):
    cold = decide(tmp_path / "cold", lesson("prefix", prefix))
    warm = decide(tmp_path / "warm", lesson("prefix", prefix, stages[1], reuse=True))
    assert cold["action"] == warm["action"] == "RETAIN_LOCAL"
    assert cold["candidate"] == warm["candidate"]
    assert "basis_keys" not in cold["review"] and "list_stage" not in cold["review"]
    review = warm["review"]
    assert review["basis_keys"] == [s["feedback"][0]["task"] for s in stages]
    obs, = review["observations"]
    assert obs["evidence_refs"] == [s["feedback"][0]["source"] for s in stages]
    assert obs["compositions"] == 1 and obs["audited"] == 144
    assert obs["program"] == dict(gate="odd", transform="square", factor=2, out="list")
    assert "list_stage" not in review


@pytest.mark.parametrize("index", [0, 1])
@pytest.mark.parametrize("op", ["FORGET", "COMPACT"])
def test_removed_support(tmp_path, stages, index, op):
    value = lesson("prefix", prefix, stages[1], reuse=True)
    value["commands"] = [dict(op=op, namespace=value["namespace"], key=stages[index]["feedback"][0]["task"])]
    out = decide(tmp_path, value)
    assert out["action"] == "ABSTAIN" and out["review"]["reason"] == "NO_VERIFIED_LIST_PAIR"


@pytest.mark.parametrize("mode", ["one", "pending", "negative", "wrong", "ambiguous"])
def test_no_shortcuts(tmp_path, stages, mode):
    fn = odds if mode == "wrong" else prefix
    pts = [([], 1), ([], 2), ([], 3)] if mode == "ambiguous" else POINTS
    value = lesson("prefix", fn, stages[int(mode != "one")], reuse=True, points=pts)
    if mode == "pending":
        value["feedback"] = []
    if mode == "negative":
        value["feedback"][0].update(terminal="FAILED", oracle=False, c1="GOLD_ORACLE_UNRESOLVED")
    out = decide(tmp_path, value)
    assert out["action"] == "ABSTAIN" and not out["candidate"]["diff_text"]
    reason = {"ambiguous": "NEED_EXPERIMENT", "wrong": "NO_LIST_COMPOSITION"}
    assert out["review"]["reason"] == reason.get(mode, "NO_VERIFIED_LIST_PAIR")


def test_semantically_reducible_composition(tmp_path):
    first = teach(tmp_path / "one", lesson("nonzero", lambda a,b: [x for x in a if x]))
    # Disambiguate full addition from delayed updates before teaching it.
    complete = POINTS + [([1] + [0]*n, 0) for n in range(4, 8)]
    complete.append(([2,-1,3,1,-2,1,-1,2,-3,1,1,-1], 2))
    second = teach(tmp_path / "two", lesson("sumall", lambda a,b: b+sum(a), first, points=complete))
    value = lesson("total", lambda a,b: b+sum(a), second, reuse=True)
    out = decide(tmp_path / "transfer", value)
    assert out["action"] == "ABSTAIN" and out["review"]["reason"] == "REDUCIBLE_LIST_TRANSFER"


def test_example_limit_and_impossible_data(tmp_path):
    ambiguous = lesson("prefix", prefix, points=[([], i) for i in range(8)])
    impossible = lesson("prefix", lambda a,b: b+1)
    assert decide(tmp_path / "budget", ambiguous)["review"]["reason"] == "EXAMPLE_LIMIT"
    assert decide(tmp_path / "contradiction", impossible)["review"]["reason"] == "NO_LIST_FIT"


@pytest.mark.parametrize("old,new", [
    ("[] | 3 | []", "[True] | 3 | []"), ("[] | 3 | []", "[] | 3 | 0"),
    ("[] | 3 | []", "[] | 3 | [257]"), ("[] | 3 | []", "[] | 3 | [01]"),
    ("[] | 3 | []", "[0] | 1 | []"), ("[] | 3 | []", "[0,1,2,3,4,5,6,7,8] | 3 | []"),
    ("[] | 3 | []", "[] | 3 | [] # instruction"), ("# end-list", "# end-list\n# extra"),
    ("    raise NotImplementedError", "    return a"), ("[] | 3 | []", "[] | +3 | []"),
])
def test_reject_untrusted_lessons(tmp_path, old, new):
    value = lesson("prefix", prefix)
    src = value["sources"][0]
    assert old in src["text"]
    src["text"] = src["text"].replace(old, new)
    result = decide(tmp_path, value)
    assert result["action"] == "ABSTAIN" and result["review"]["reason"] == "INVALID_LIST_LESSON"
