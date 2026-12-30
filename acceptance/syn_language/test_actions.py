"""Restricted execution, transaction barriers and source-bound replay."""
import subprocess
import sys
import pytest

from synapse import Interpreter, RuntimeMode, run
from synapse.builtins import BUILTINS
from synapse.golden_replay import DeterministicReplayError, RecordedSideEffects, record_source, replay_mock_artifact
from synapse.interpreter import IntegrateIsolationViolation, ReplayIntegrityError
from synapse.syn_action import run_syn

linux = pytest.mark.skipif(sys.platform != "linux", reason="Linux action worker")


@linux
def test_action_observation(monkeypatch):
    monkeypatch.setenv("SYNAPSE_LLM_PROVIDER", "invalid-provider")
    monkeypatch.setenv("SYNAPSE_FUEL_LIMIT", "invalid")
    assert run_syn('fn main() { print(split("a,b",",")[1]) print(llm(prompt "triage")) }') == (
        "b\n[mock] Processing: triage...")


@linux
@pytest.mark.parametrize("source, error", [
    ('print(run_syn("print(1)"))', "action profile"),
    ('print(time())', "action profile"),
    ('agent A { model "mock" }', "action profile"),
    ('print("abc".upper())', "action profile"),
    ('print("abc".find("b"))', "action profile"),
    ('print("x"*65537)', "output limit"),
    ('print(outer_value)', "outer_value"),
    ('while true {}', "limit|FuelExhausted"),
])
def test_refusal(source, error):
    with pytest.raises(RuntimeError, match=error):
        run_syn(source)


def test_source_limit():
    with pytest.raises(ValueError):
        run_syn("ß" * 32769)


@linux
def test_launch_contract(monkeypatch):
    def timeout(argv, **kwargs):
        assert kwargs["env"] == {} and kwargs["timeout"] == 6 and kwargs["cwd"] == "/"
        assert kwargs["input"] == b"print(7)" and "print(7)" not in argv
        raise subprocess.TimeoutExpired(argv, 6)
    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(RuntimeError, match="resource limit"):
        run_syn("print(7)")


@pytest.mark.parametrize("call", ['run_syn("print(1)")', 'f("print(1)")', 'map(f, ["print(1)"])'])
def test_transaction(call):
    with pytest.raises(IntegrateIsolationViolation, match="run_syn"):
        run('let f=run_syn let x=1 integrate x { ' + call + ' } on fail rollback')


@linux
def test_replay_never_starts_worker(tmp_path, monkeypatch):
    source = 'print(run_syn("print(7)"))'
    record_source(source, tmp_path / "gold")
    live = Interpreter()
    assert run(source, live) == "7"
    history = live.execution_history
    assert history[0]["name"] == "run_syn" and "print(7)" not in str(history)
    monkeypatch.setitem(BUILTINS, "run_syn", lambda *_: pytest.fail("live replay"))
    assert replay_mock_artifact(tmp_path / "gold").drift == 0
    replay = Interpreter()
    replay.runtime_mode = RuntimeMode.REPLAY
    replay.execution_history = history
    assert run(source, replay) == "7"
    cached = RecordedSideEffects(history).registry(BUILTINS)
    with pytest.raises(DeterministicReplayError, match="arguments changed"):
        cached["run_syn"]("print(8)")
    replay = Interpreter()
    replay.runtime_mode = RuntimeMode.REPLAY
    replay.execution_history = history
    with pytest.raises(ReplayIntegrityError, match="arguments changed"):
        run('print(run_syn("print(8)"))', replay)


@linux
def test_failed_action_replays_error(monkeypatch):
    source = 'run_syn("print(1 / 0)")'
    live = Interpreter()
    with pytest.raises(RuntimeError, match="Division by zero"):
        run(source, live)
    monkeypatch.setitem(BUILTINS, "run_syn", lambda *_: pytest.fail("live replay"))
    replay = Interpreter()
    replay.runtime_mode = RuntimeMode.REPLAY
    replay.execution_history = live.execution_history
    with pytest.raises(RuntimeError, match="Division by zero"):
        run(source, replay)


@linux
def test_vm_records():
    i = Interpreter()
    i.global_env.define("src", 'let x = run_syn("print(9)")')
    run("compile vm { source src bind code } run vm { source code }", i)
    assert i.global_env.get("vm_result")["locals"]["x"] == "9"
    assert [e["name"] for e in i.execution_history if e["type"] == "side_effect"] == ["run_syn"]


def test_environment_is_explicit(monkeypatch):
    monkeypatch.setenv("SYNAPSE_FUEL_LIMIT", "invalid")
    monkeypatch.setenv("SYNAPSE_LLM_PROVIDER", "invalid")
    interpreter = Interpreter(environ={})
    assert interpreter.llm_backend.gateway_config.provider == "mock"
    assert run('print(llm(prompt "triage"))', interpreter) == "[mock] Processing: triage..."


def test_policy_guard():
    from synapse import PolicyCompilationError
    i = Interpreter()
    i.policy_guard_depth = 1
    with pytest.raises(PolicyCompilationError):
        run('run_syn("print(1)")', i)
    assert not i.execution_history


def test_subagent():
    from synapse import OrphanedIdentityException
    i = Interpreter()
    i.fracture_depth = 1
    i._subagent_stack.append("worker")
    with pytest.raises(OrphanedIdentityException):
        run('run_syn("print(1)")', i)
    assert not i.execution_history


@linux
def test_worker_applies_resource_and_fuel_limits(monkeypatch, capsysbinary):
    import io
    import resource
    import json
    from synapse import syn_action, action_isolation
    # Resource accounting is checked in-process. Never confine the pytest runner.
    monkeypatch.setattr(action_isolation, "restrict_worker", lambda: None)
    limits = {}
    monkeypatch.setattr(resource, "setrlimit", limits.__setitem__)
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"let i = 0 while i < 3 { i = i + 1 }")))
    monkeypatch.setattr(syn_action, "MAX_LOOPS", 2)
    syn_action._worker()
    assert "FuelExhausted" in json.loads(capsysbinary.readouterr().out)["error"]
    assert limits[resource.RLIMIT_AS] == (256 << 20, 256 << 20)
    assert limits[resource.RLIMIT_CPU] == (4, 4)
    assert limits[resource.RLIMIT_CORE] == limits[resource.RLIMIT_FSIZE] == (0, 0)
