"""Public durable requests for active identification and verified prefix reuse."""
import copy

import pytest

from acceptance.syn_agent.test_fragment_learning import decide, teach, digest
from acceptance.syn_agent.test_list_synthesis import lesson, POINTS


CHECK = ([2, -1, 3, 1, -2, 1, -1, 2, -3, 1, 1, -1], 2)
PULSES = [([1] + [0]*i, 0) for i in range(8)]
PROBES = [([sign] + [0]*9, 0) for sign in (1, -1)]


def window(a, b):
    return b + sum(a[-5:])


def scan(a, b):
    return [b + sum(x*x for x in a[max(0, j-4):j+1]) for j in range(len(a))]


def mode(value, clause):
    value["task"]["statement"] = value["task"]["statement"].replace("signed list examples", clause)
    value["event"]["task_sha256"] = digest(value["task"])
    return value


def target(model, fn=scan, points=POINTS + PROBES):
    return mode(lesson("squared", fn, model, points=points), "verified lag operations")


def refused(r, reason):
    assert r["action"] == "ABSTAIN" and not r["candidate"]["diff_text"]
    assert r["review"]["reason"] == reason


@pytest.mark.parametrize("with_counterexample", [False, True])
def test_request_independent_equations_and_reserve_long_check(tmp_path, with_counterexample):
    pts = POINTS.copy()
    if with_counterexample:
        pts.append(([1, 2, 3, 4, 5, 6], 0))
    phases = []
    for i in range(6):
        result = decide(tmp_path / str(i), lesson("forecast", window, points=pts))
        if result["action"] == "RETAIN_LOCAL":
            break
        refused(result, "NEED_EXPERIMENT")
        q, = result["review"]["observations"]
        assert q["kind"] == "lag_experiment"
        pair = q["a"], q["b"]
        assert pair not in pts
        phases.append((q["phase"], q["rank"]))
        pts.append(pair)
    assert phases == [("identify", j) for j in range(4+int(with_counterexample), 8)] + [("validate", 8)]
    assert pts[-1] == CHECK
    assert result["review"]["list_stage"] == {"schema": "list.delta/v1", "terms": [[0, 1], [5, -1]]}


@pytest.mark.parametrize("weights", [
    [0, -1, 2, 2, 2, 0, 0, 0], [1, 1, 0, -1, -1, 0, 0, 1], [8, -8, 8, 0, 0, 0, 0, 0]
])
def test_induce_signed_changes_from_nonunit_basis(tmp_path, weights):
    def truth(a, b):
        return b + sum(weights[min(i, 7)] * x for i, x in enumerate(reversed(a)))
    pts = [CHECK] + [([2] * n, 3) for n in range(1, 9)]
    result = decide(tmp_path, mode(lesson("linear", truth, points=pts), "signed lag examples"))
    assert result["action"] == "RETAIN_LOCAL"
    obs, = result["review"]["observations"]
    assert obs["weights"] == weights
    assert obs["terms"] == [[i, x-y] for i, (x, y) in enumerate(zip(weights, [0]+weights)) if x != y]


@pytest.mark.parametrize("issue", ["invalid", "fraction", "inconsistent", "limit", "range", "holdout"])
def test_failed_identification(tmp_path, issue):
    pts = PULSES + [CHECK]
    fn = window
    reason = "NO_LIST_FIT"
    if issue == "invalid":
        pts.append(([0]*13, 1))
        reason = "INVALID_LIST_LESSON"
    if issue == "fraction":
        pts = [([2], 0)] + pts[1:]
        fn = lambda a, b: b + int(a == [2])
    if issue == "inconsistent":
        pts += [([], 2)]
        fn = lambda a, b: window(a, b) + int(not a)
    if issue == "limit":
        pts = [([], b) for b in range(20)]
        reason = "EXAMPLE_LIMIT"
    if issue == "range":
        fn = lambda a, b: b + 9*a[-1]
    if issue == "holdout":
        fn = lambda a, b: window(a, b) + int(len(a) > 10)
        reason = "LAG_COUNTEREXAMPLE"
    refused(decide(tmp_path, mode(lesson("scalar", fn, points=pts), "signed lag examples")), reason)


@pytest.fixture(scope="module")
def support(tmp_path_factory):
    return teach(tmp_path_factory.mktemp("lag"), lesson("window", window, points=PULSES + [CHECK]))


@pytest.mark.parametrize("power", [1, 2])
def test_transfer_with_provenance(tmp_path, support, power):
    fn = lambda a, b: [b + sum(x**power for x in a[max(0, j-4):j+1]) for j in range(len(a))]
    r = decide(tmp_path, target(support, fn))
    assert r["action"] == "RETAIN_LOCAL"
    review = r["review"]
    assert "list_stage" not in review
    assert review["basis_keys"] == [support["feedback"][0]["task"]]
    obs, = review["observations"]
    assert obs["transform"] == ("raw" if power == 1 else "square")
    assert obs["evidence_refs"] == [support["feedback"][0]["source"]]


@pytest.mark.parametrize("condition", ["empty", "COMPACT", "FORGET", "pending", "negative", "wrong"])
def test_no_speculative_transfer(tmp_path, support, condition):
    model = copy.deepcopy(support)
    if condition == "negative":
        model["feedback"][0].update(terminal="FAILED", oracle=False, c1="GOLD_ORACLE_UNRESOLVED")
    if condition == "pending":
        model["feedback"] = []
    v = target(None if condition == "empty" else model)
    if condition in ("COMPACT", "FORGET"):
        v["commands"] = [dict(namespace=v["namespace"], key=model["feedback"][0]["task"], op=condition)]
    if condition == "wrong":
        v = target(model, lambda a, b: [b] * len(a))
    refused(decide(tmp_path, v), "NO_VERIFIED_LAG_MATCH")


def test_transfer_requires_both_observations(tmp_path, support):
    for i in range(2):
        r = decide(tmp_path / str(i), target(support, points=POINTS + PROBES[:i]))
        refused(r, "NEED_EXPERIMENT")
        q, = r["review"]["observations"]
        assert (q["a"], q["b"]) == PROBES[i]


def test_forgetting_also_removes_dependent_decision(tmp_path, support):
    derived = teach(tmp_path / "derived", target(support))
    v = target(derived)
    v["commands"] = [dict(namespace=v["namespace"], key=support["feedback"][0]["task"], op="FORGET")]
    result = decide(tmp_path / "removed", v)
    refused(result, "NO_VERIFIED_LAG_MATCH")
    assert not result["memory"]["samples"]
    assert not result["memory"]["episodes"]
