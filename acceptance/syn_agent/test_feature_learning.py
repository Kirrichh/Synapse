"""Exact feature recovery, disagreement, validation and evidence in durable Syn."""
from copy import deepcopy

import pytest

from acceptance.syn_agent.test_fragment_learning import decide, teach
from acceptance.syn_agent.test_lag_learning import mode, refused
from acceptance.syn_agent.test_list_synthesis import POINTS, lesson


HOLD = ([1, -1, 0, 1, 1, 0, -1, 0, 1, -1, 1, 0, 0, -1, -1, 1], 1)
EXAMPLES = POINTS + [HOLD]
# The same general-purpose corpus as the three-term composition tests.
WORK = POINTS + [([1, 0, -1, 2, 1], 1), ([0, 1, 2, -2, 0, 0, 1], -3),
                 ([0, 0, -2, 1, 1], 0), ([-1, -1, 2, 0, 1, -1], 0)]
OBSERVED = WORK + [HOLD]
TERMS = [[-1, [0, 1, "raw", 1]], [2, [3, 5, "neg", 1]]]


def signal(xs, seed):
    turns = sum(x < y > z or x > y < z for x, y, z in zip(xs, xs[1:], xs[2:]))
    return seed + 2*turns - sum(x*y for x, y in zip(xs, xs[1:]))


def progress(xs, seed):
    return [signal(xs[:i+1], seed) for i in range(len(xs))]


def learn(points=OBSERVED, fn=signal, name="signal"):
    return mode(lesson(name, fn, points=points), "generated feature examples")


def reuse(model, points=OBSERVED, fn=progress):
    return mode(lesson("progress", fn, model, points=points), "verified feature operations")


def test_active_recovery_from_empty_inputs(tmp_path):
    pts = [([], b) for b in range(3)]
    phases = []
    for step in range(18):
        out = decide(tmp_path / str(step), learn(pts))
        if out["action"] == "RETAIN_LOCAL":
            break
        refused(out, "NEED_EXPERIMENT")
        q, = out["review"]["observations"]
        assert q["kind"] == "feature_experiment"
        pair = q["a"], q["b"]
        assert pair not in pts
        phases.append(q["phase"])
        if q["phase"] == "separate":
            assert q["first_value"] != q["second_value"]
        else:
            assert pair == HOLD
        pts.append(pair)
    assert phases[-1] == "validate" and "separate" in phases
    assert out["review"]["list_stage"] == {"schema": "list.feature/v1", "terms": TERMS}


def test_automatic_expansion_after_lag_failure(tmp_path):
    points = EXAMPLES + [([1, 2, 3], 0), ([2, 4, 6], 0)]
    initial = decide(tmp_path / "ambiguous", lesson("signal", signal, points=points))
    refused(initial, "NEED_EXPERIMENT")
    q, = initial["review"]["observations"]
    assert q["coverage"]["survivors"] == 9 and q["design"]["worst"] == 1
    out = decide(tmp_path / "answer", lesson("signal", signal, points=points + [(q["a"], q["b"])]))
    assert out["action"] == "RETAIN_LOCAL"
    assert out["review"]["list_stage"]["terms"] == TERMS


@pytest.mark.parametrize("truth, descriptor", [
    (lambda a, b: b+sum(abs(x-y) for x, y in zip(a, a[1:])), [3, -1, "abs", 1]),
    (lambda a, b: b+sum(a[::3]), [0, -1, "raw", 3]),
    (lambda a, b: b+sum(x*y for x, y in zip(a, a[2:])), [0, 2, "raw", 1]),
    (lambda a, b: b+sum((x-y)**2 for x, y in zip(a, a[1:])), [3, 3, "raw", 1]),
])
def test_unary_products_and_stride(tmp_path, truth, descriptor):
    pts = EXAMPLES + [([1, 0, -1, 2, 1], 1), ([0, 1, 2, -2, 0, 0, 1], -3)]
    for i in range(6):
        result = decide(tmp_path / str(i), learn(pts, truth))
        if result["action"] == "RETAIN_LOCAL":
            break
        refused(result, "NEED_EXPERIMENT")
        q, = result["review"]["observations"]
        pts.append((q["a"], q["b"]))
    assert result["review"]["list_stage"]["terms"] == [[1, descriptor]]


def test_holdout_cannot_resolve_training_ambiguity(tmp_path):
    pts = [([], i) for i in range(3)]
    questions = []
    for i, rows in enumerate([pts, pts+[HOLD]]):
        r = decide(tmp_path / str(i), learn(rows))
        refused(r, "NEED_EXPERIMENT")
        questions.append(r["review"]["observations"])
    assert questions[0] == questions[1]


def test_reject_bad_extrapolation(tmp_path):
    def altered(a, b):
        return signal(a, b) + int(len(a) > 12)
    refused(decide(tmp_path, learn(fn=altered)), "FEATURE_COUNTEREXAMPLE")


@pytest.mark.parametrize("val, reason", [
    (learn([([], i) for i in range(20)]), "EXAMPLE_LIMIT"),
    (learn(fn=lambda a, b: b+1), "NO_FEATURE_FIT"),
    (learn(fn=progress), "INVALID_LIST_LESSON"),
    (learn(name="abs"), "INVALID_LIST_LESSON"),
    (learn(POINTS + [([0]*17, 1)]), "INVALID_LIST_LESSON"),
    (reuse(None, fn=signal), "INVALID_LIST_LESSON"),
    (reuse(None, EXAMPLES), "NEED_EXPERIMENT"),
    (reuse(None), "NO_VERIFIED_FEATURE"),
])
def test_fail_closed(tmp_path, val, reason):
    refused(decide(tmp_path, val), reason)


@pytest.fixture(scope="module")
def support(tmp_path_factory):
    return teach(tmp_path_factory.mktemp("signal"), learn())


def test_transfer_and_forget(tmp_path, support):
    pending = decide(tmp_path / "pending", reuse(support, WORK))
    refused(pending, "NEED_EXPERIMENT")
    assert pending["review"]["observations"][0]["phase"] == "validate"
    out = decide(tmp_path / "transfer", reuse(support))
    assert out["action"] == "RETAIN_LOCAL"
    review = out["review"]
    basis = support["feedback"][0]
    assert review["basis_keys"] == [basis["task"]] and "list_stage" not in review
    obs, = review["observations"]
    assert obs["terms"] == TERMS and obs["evidence_refs"] == [basis["source"]]
    derived = teach(tmp_path / "teach", reuse(support))
    value = reuse(derived)
    value["commands"] = [dict(namespace=value["namespace"], key=basis["task"], op="FORGET")]
    result = decide(tmp_path / "forget", value)
    refused(result, "NO_VERIFIED_FEATURE")
    assert not result["memory"]["samples"] and not result["memory"]["episodes"]


@pytest.mark.parametrize("condition", ["pending", "negative", "compact", "wrong"])
def test_verify_reuse(tmp_path, support, condition):
    value = reuse(deepcopy(support))
    if condition == "pending":
        value["feedback"] = []
    elif condition == "negative":
        value["feedback"][0].update(oracle=False, terminal="FAILED", c1="GOLD_ORACLE_UNRESOLVED")
    elif condition == "compact":
        key = value["feedback"][0]["task"]
        value["commands"] = [dict(namespace=value["namespace"], key=key, op="COMPACT")]
    else:
        value = reuse(support, fn=lambda a, b: [b]*len(a))
    refused(decide(tmp_path, value), "NO_VERIFIED_FEATURE")


def test_public_acceptance_is_not_training_data(tmp_path):
    request = learn()
    expected = decide(tmp_path / "baseline", request)
    assert expected["action"] == "RETAIN_LOCAL"
    assert expected["candidate"]["touched_files"] == ["src/calc.py"]
    for index, commands in enumerate([[], [{"kind": "VERIFICATION_COMMAND", "argv": ["synthetic-check", "different-answer"]}]]):
        request["task"]["acceptance"] = commands
        assert decide(tmp_path / str(index), request) == expected


@pytest.mark.parametrize("change", ["scope", "revision", "role", "applicability", "effect"])
def test_discovery_cannot_expand_authority(tmp_path, change):
    request = learn()
    if change == "scope":
        request["task"]["allowed_scope"] = ["other"]
    elif change == "effect":
        request["task"]["effects"][0]["kind"] = "PATH_CREATED"
    else:
        request["sources"][0][change] = "unrelated"
    result = decide(tmp_path, request)
    assert result["action"] == "ABSTAIN"
    assert not result["candidate"]["diff_text"] and not result["candidate"]["touched_files"]
