"""Definitions behind a decision must belong to that evaluation, even when values coincide."""
import json

from synapse.observation import bindings
from synapse.observation.evidence import load
from synapse.observation.replay import reconstruct


def explain(path, line, **options):
    source = load(path).artifact
    outcome = reconstruct(source, why=line, lines=(line,), limit=0, **options)
    assert outcome["output"] == "MATCH" and not outcome["events"]
    return outcome["why"]["calls"]


def test_false_condition_reaches_the_last_write_via_a_dict_alias(durable):
    source = """let record = {"score": 0}
let alias = record
let other = {"score": 0}
let seed = 4
alias.score = 20
alias.score = seed
other.score = seed
alias.note = "sensitive"
if record.score > 8 {
    print(1)
}
"""
    path = durable(source)
    answer, = explain(path, 10)
    assert answer["reason"] == "OTHER_BRANCH"
    witness = answer["witness"]
    assert [s["line"] for s in witness["binding_writes"]] == [1, 6]
    assert [s["line"] for s in witness["dependencies"]] == [2, 4]
    origins = {s["line"]: s["index"] for s in witness["binding_writes"] + witness["dependencies"]}
    assert witness["read_from"] == [[origins[6], origins[2]], [origins[6], origins[4]], [origins[2], origins[1]]]
    assert "sensitive" not in json.dumps(answer) and "score" not in json.dumps(answer)
    assert "dependencies_incomplete" not in witness


def test_call_arguments_are_separate_and_recursion_preserves_the_outer_read(durable):
    source = """fn cascade(current, unused) {
    let own = current
    if own == 0 {
        return own
    }
    return own + cascade(own - 1, unused)
}
let initial = 2
let unrelated = 2
let total = cascade(initial, unrelated)
print(total)
"""
    path = durable(source)
    origin, = explain(path, 6, call=1)
    witness = origin["witness"]
    assert [(s["call"], s["line"]) for s in witness["binding_writes"]] == [(1, 2), (2, 6)]
    assert {s["call"] for s in witness["dependencies"]} == {0, 1, 2, 3}
    reads = {s["line"] for s in witness["dependencies"]}
    assert 8 in reads and 9 not in reads
    outer, = explain(path, 11)
    assert [(s["call"], s["line"]) for s in outer["witness"]["dependencies"][:1]] == [(1, 6)]
    assert all(src > dst for src, dst in outer["witness"]["read_from"])


def test_selecting_a_range_never_changes_capture_or_merges_shadowed_writes(durable):
    path = durable("""let level = 4
let hidden = 17
assert hidden > 0, "private"
let cutoff = level + 1
if cutoff > 2 {
    let level = 0
    print(level)
}
print(cutoff)
""")
    artifact = load(path).artifact
    original = reconstruct(artifact)
    trace = reconstruct(artifact, why=9, lines=[9], limit=0, start=original["total"]-1)
    assert original["fingerprint"] == trace["fingerprint"] and original["counts"] == trace["counts"]
    assert original["total"] == trace["total"]
    witness = trace["why"]["calls"][0]["witness"]
    assert [s["line"] for s in witness["binding_writes"]] == [4]
    assert [s["line"] for s in witness["dependencies"]] == [1]
    inner, = explain(path, 7)
    assert [s["line"] for s in inner["witness"]["binding_writes"]] == [6]
    assert inner["witness"]["guards"][0]["binding_writes"][0]["line"] == 4


def test_lost_links_are_disclosed_and_never_guessed(durable, monkeypatch):
    path = durable("let seed = 1\nlet a = seed\nlet b = a\nlet c = b\nprint(c)\n")
    for option in ("MAX_LINKS", "MAX_ANCESTORS"):
        with monkeypatch.context() as settings:
            settings.setattr(bindings, option, 1)
            answer, = explain(path, 5)
            witness = answer["witness"]
            assert witness["dependencies_incomplete"]
            assert [s["line"] for s in witness["dependencies"]] == [3]
    monkeypatch.setattr(bindings, "MAX_INPUTS", 1)
    answer, = explain(durable("let a = 1\nlet b = 2\nprint(a + b)\n", "short"), 3)
    assert len(answer["witness"]["binding_writes"]) == 1 and answer["witness"]["dependencies_incomplete"]


def test_evicted_member_does_not_inherit_the_next_objects_write(durable, monkeypatch):
    path = durable('let a = {"v":0}\nlet b = {"v":0}\na.v = 1\nb.v = 2\nprint(a.v)\n')
    monkeypatch.setattr(bindings, "MAX_FIELDS", 1)
    answer, = explain(path, 5)
    assert answer["witness"]["dependencies_incomplete"]
    assert [s["line"] for s in answer["witness"]["binding_writes"]] == [1]
