"""Composition, counterexamples and the lifetime of a verified derivation."""
from subprocess import CalledProcessError

import pytest

from acceptance.syn_agent.test_expanding_design import (
    FULL, decide, novel, parents, prefix, raw, refused, request, teach,
)


def test_expand_only_after_failure(tmp_path, parents):
    refused(decide(tmp_path / "missing", request()), "NO_SHARED_ABSTRACTION")
    refused(decide(tmp_path / "old", request(parents, strategy="adaptive")), "NO_COMPOSITION_FIT")
    result = decide(tmp_path / "new", request(parents))
    assert result["action"] == "RETAIN_LOCAL", "lost expansion"
    review = result["review"]
    assert review["composition"]["schema"] == "list.composition/v3", "wrong family"
    assert review["observations"][0]["coverage"]["outside"] == 1
    assert len(set(review["basis_keys"])) == 2
    refused(decide(tmp_path / "simple", request(parents, raw)), "SIMPLER_FEATURE")
    refused(decide(tmp_path / "none", request(parents, lambda x, b: b+1)), "NO_GLOBAL_FIT")


@pytest.mark.parametrize("gain, strategy, version", [(1, "composed", 1), (2, "adaptive", 2)])
def test_composition_versions(tmp_path, parents, gain, strategy, version):
    def combined(a, b):
        return raw(a, b) + (gain-1)*sum(a) + sum(a[::2])
    result = decide(tmp_path, request(parents, combined, strategy=strategy))
    assert result["action"] == "RETAIN_LOCAL"
    assert result["review"]["composition"]["schema"] == f"list.composition/v{version}"


@pytest.mark.parametrize("length", [16, 17])
def test_both_controls_are_mandatory(tmp_path, parents, length):
    wrong = lambda a, b: novel(a, b) + int(len(a) == length)
    refused(decide(tmp_path, request(parents, wrong)), "FEATURE_COUNTEREXAMPLE")


@pytest.fixture(scope="module")
def confirmed(tmp_path_factory, parents):
    return teach(tmp_path_factory.mktemp("confirmation"), request(parents))


def transfer(model):
    return request(model, prefix, FULL, "verified", "progress")


def test_verified_prefix_only(tmp_path, confirmed):
    value = transfer(confirmed)
    value["feedback"] = []
    refused(decide(tmp_path / "pending", value), "NO_VERIFIED_FEATURE")
    value = transfer(confirmed)
    value["feedback"][0].update(oracle=False, terminal="FAILED", c1="GOLD_ORACLE_UNRESOLVED")
    refused(decide(tmp_path / "negative", value), "NO_VERIFIED_FEATURE")
    failed = dict(memory=value["memory"], feedback=value["feedback"])
    refused(decide(tmp_path / "repeat", request(failed)), "REJECTED_SOLUTION")
    other = decide(tmp_path / "another", request(failed, name="another"))
    assert other["action"] == "RETAIN_LOCAL", "a different task lost the composition"
    assert other["review"]["formula"]["value"] == confirmed["memory"]["episodes"][-1]["formula"]["value"]
    result = decide(tmp_path / "confirmed", transfer(confirmed))
    assert result["action"] == "RETAIN_LOCAL", "missing prefix transfer"
    assert len(set(result["review"]["basis_keys"])) == 3, "lost parent"
    assert len(result["review"]["observations"][0]["evidence_refs"]) == 3


@pytest.mark.parametrize("op", ["COMPACT", "FORGET"])
def test_parent_lifetime(tmp_path, confirmed, op):
    value = transfer(confirmed)
    key = value["memory"]["samples"][0]["task"]
    value["commands"] = [dict(namespace=value["namespace"], key=key, op=op)]
    out = decide(tmp_path, value)
    refused(out, "NO_VERIFIED_FEATURE")
    if op == "FORGET":
        assert all("composition" not in s for s in out["memory"]["samples"] + out["memory"]["episodes"])


@pytest.mark.parametrize("field, replacement", [("parents", ["0"*64]*2), ("schema", "list.composition/v1")])
def test_corrupt_origin_is_refused(tmp_path, confirmed, field, replacement):
    value = transfer(confirmed)
    value["memory"]["episodes"][-1]["composition"][field] = replacement
    with pytest.raises(CalledProcessError):
        decide(tmp_path, value)
