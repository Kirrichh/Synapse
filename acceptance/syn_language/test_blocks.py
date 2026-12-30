"""Versioned memory blocks, aliases and transaction rollback."""
import json
import pytest

from synapse import Interpreter, Memory, run


def test_budget_and_atomic_refusal():
    m = Memory()
    assert m.block_write("z", "hello") == "hello"
    assert m.block_write("a", "abcd", 3, True) == "abc"
    with pytest.raises(ValueError, match="limit 3"):
        m.block_write("a", "abcd")
    assert m.block_read("a") == "abc"
    assert m.block_list() == [{"label": "a", "limit": 3, "length": 3},
                              {"label": "z", "limit": 500, "length": 5}]
    assert m.block_delete("a") is True
    assert m.block_delete("a") is False
    with pytest.raises(KeyError, match="z"):
        m.block_read("a")


@pytest.mark.parametrize("limit", [0, -1, True, 2.5])
def test_invalid_limit(limit):
    with pytest.raises(ValueError):
        Memory().block_write("x", "a", limit)


def test_legacy_and_version():
    old = {"short_term": [1], "long_term": {}, "capacity": 4}
    assert Memory.from_dict(old).to_dict() == old
    with pytest.raises(ValueError, match="version"):
        Memory.from_dict({**old, "blocks": {"version": 9, "entries": {}}})


def test_snapshot_restores_data_and_alias():
    live = Interpreter()
    run('agent Guide { model "mock" } let ref = Guide.memory ref.block_write("a","abc",3)', live)
    snapshot = live.snapshot()
    run('ref.block_delete("a")', live)
    resumed = Interpreter.restore_snapshot(json.loads(json.dumps(snapshot)))
    ref = resumed.global_env.get("ref")
    assert ref is resumed.global_env.get("Guide").memory
    assert ref.block_read("a") == "abc"
    assert ref.block_write("a", "wxyz", truncate=True) == "wxy"


def test_rollback_restores_both_value_and_budget():
    source = ('agent Guide { model "mock" } let ref = Guide.memory ref.block_write("a","old",3) '
              'let x = 1 integrate x { ref.block_write("a","other",5) assert false, "abort" } '
              'on fail rollback print(Guide.memory.block_read("a"))')
    interpreter = Interpreter()
    assert run(source, interpreter) == "old"
    assert interpreter.global_env.get("ref").block_list()[0]["limit"] == 3


@pytest.mark.parametrize("entries", [None, {"x": {"limit": None, "value": "a"}}])
def test_bad_records(entries):
    with pytest.raises(ValueError):
        Memory.from_dict({"blocks": {"version": 1, "entries": entries}})


def test_read_only_guard():
    from synapse import PolicyCompilationError
    i = Interpreter()
    run('agent Guide { model "mock" }', i)
    i.policy_guard_depth = 1
    with pytest.raises(PolicyCompilationError):
        run('Guide.memory.block_write("a", "new")', i)
    assert i.global_env.get("Guide").memory.block_list() == []
