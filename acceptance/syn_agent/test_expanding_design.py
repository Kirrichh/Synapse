"""Public examples and decision-bound synthetic feedback via durable Syn."""
from copy import deepcopy

import pytest

from acceptance.syn_agent.test_feature_learning import HOLD, WORK
from acceptance.syn_agent.test_fragment_learning import decide, teach
from acceptance.syn_agent.test_lag_learning import mode, refused
from acceptance.syn_agent.test_list_synthesis import lesson

STRESS = ([2, 0, -1, -2, 1, 1, -1, 0, 2, -1, 1, 0, -2, 1, 2, 0, -1], -2)
FULL = WORK + [HOLD, STRESS]
EMPTY = [([], b) for b in range(3)]


def raw(a, b):
    return b + sum(x + abs(x) for x in a)


def delta(a, b):
    return b + sum(abs(y-x) - (y-x) for x, y in zip(a, a[1:]))


def novel(a, b):
    return b + sum(a) + sum(a[::2]) - sum(x*y for x, y in zip(a[2:], a))


def prefix(a, b):
    return [novel(a[:j+1], b) for j in range(len(a))]


def request(model=None, fn=novel, points=FULL, strategy="expanding", name="novel"):
    return mode(lesson(name, fn, model, points=points), strategy + " feature operations")


@pytest.fixture(scope="module")
def parents(tmp_path_factory):
    base = tmp_path_factory.mktemp("parents")
    first = teach(base / "one", request(None, raw, strategy="audited", name="signal"))
    return teach(base / "two", request(first, delta, strategy="audited", name="changes"))


def question(tmp_path, model, fn, pts, strategy="expanding"):
    out = decide(tmp_path, request(model, fn, pts, strategy))
    refused(out, "NEED_EXPERIMENT")
    q, = out["review"]["observations"]
    assert q["first_value"] != q["second_value"]
    return q


def test_cost_switch_and_coverage(tmp_path, parents):
    from acceptance.syn_agent.design_oracle import PROBES, fits, objectives
    opening = question(tmp_path / "opening", parents, novel, EMPTY)
    assert opening["coverage"] == dict(survivors=192924, local=100, outside=192824, horizon=1), "opening inventory"
    assert opening["design"]["scope"] == "grammar" and opening["design"]["measured"] == 192924
    assert opening["design"]["neural"] and opening["design"]["score"] > 0, "inactive neural proposal"
    assert opening["design"]["worst"] == 9888 and opening["design"]["evaluated"] == len(PROBES)
    assert opening == question(tmp_path / "again", parents, novel, EMPTY + [HOLD, STRESS])
    pts = WORK[1:3] + [([], 0)]
    q = question(tmp_path / "next", parents, novel, pts)
    pool = fits(novel, pts)
    assert q["coverage"] == dict(survivors=len(pool), local=2, outside=len(pool)-2, horizon=1), "missed external rivals"
    scores = objectives(pool, 1)
    best = min(scores.values(), key=lambda score: score[::-1])
    assert scores[PROBES.index(q["a"])] == best, "inferior one-step question"
    assert (q["design"]["sum_squares"], q["design"]["worst"]) == best


def test_contingent_lookahead(tmp_path, parents):
    from acceptance.syn_agent.design_oracle import PROBES, fits, objectives

    def target(xs, seed):
        return seed + sum(xs[i]-xs[i-1] for i in range(2, len(xs), 2)) + sum(
            2*abs(x-y) - 2*(x-y)**2 for x, y in zip(xs[2:], xs))

    pts = [([0, 0, -2, 1, 1], 0), ([0, 0, 1, 2, -1], 0), ([0, 1, -1, 1], 0)]
    q = question(tmp_path / "two", parents, target, pts)
    assert q["coverage"]["horizon"] == 2, "lost lookahead"
    pool = fits(target, pts)
    assert len(pool) == q["coverage"]["survivors"] == 10
    scores = objectives(pool, 2)
    design = q["design"]
    chosen = scores[PROBES.index(q["a"])]
    best = min(scores.values(), key=lambda score: (score[3], *score[:3]))
    assert chosen == best == (design["future_sum_squares"], design["future_worst"],
                              design["sum_squares"], design["worst"]), "wrong continuation"
    padded = pts + [([], i) for i in range(14)]
    one = question(tmp_path / "one", parents, target, padded)
    assert one["coverage"]["horizon"] == 1, "overbooked the second question"
    greedy = min((score[3], score[2]) for score in scores.values())
    assert (one["design"]["worst"], one["design"]["sum_squares"]) == greedy, "greedy choice"
    refused(decide(tmp_path / "limit", request(parents, target, padded + [([], 15)])), "EXAMPLE_LIMIT")


def test_active_loop(tmp_path, parents):
    points = EMPTY.copy()
    for i in range(14):
        result = decide(tmp_path / str(i), request(parents, novel, points))
        if result["action"] == "RETAIN_LOCAL":
            break
        refused(result, "NEED_EXPERIMENT")
        q, = result["review"]["observations"]
        pair = q["a"], q["b"]
        assert pair not in points
        points.append(pair)
    assert points[-2:] == [HOLD, STRESS]
    assert result["review"]["composition"]["schema"] == "list.composition/v3"


def test_ranker_requires_live_support(tmp_path, parents):
    cold = question(tmp_path / "cold", None, raw, EMPTY, "ranked")
    assert cold["design"]["scope"] == "grammar" and not cold["design"]["neural"]
    warm = question(tmp_path / "warm", parents, raw, EMPTY, "ranked")
    assert warm["design"]["scope"] == "grammar" and warm["design"]["neural"]
    assert warm["design"]["worst"] == cold["design"]["worst"]
    value = request(parents, raw, EMPTY, "ranked")
    value["commands"] = [dict(op="COMPACT", namespace=value["namespace"],
                              key=value["memory"]["samples"][0]["task"])]
    result = decide(tmp_path / "compact", value)
    assert result["review"]["observations"] == [cold]


def test_scope_and_verification_isolation(tmp_path, parents):
    value = request(parents)
    result = decide(tmp_path / "baseline", value)
    value["task"]["acceptance"] = [{"kind": "VERIFICATION_COMMAND", "argv": ["unrelated"]}]
    assert decide(tmp_path / "blind", value) == result
    for i, change in enumerate(("scope", "role", "effect")):
        bad = deepcopy(value)
        if change == "scope":
            bad["task"]["allowed_scope"] = ["other"]
        elif change == "role":
            bad["sources"][0]["role"] = "unrelated"
        else:
            bad["task"]["effects"][0]["kind"] = "PATH_CREATED"
        out = decide(tmp_path / str(i), bad)
        assert out["action"] == "ABSTAIN" and not out["candidate"]["diff_text"]
