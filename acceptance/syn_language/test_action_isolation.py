"""Confinement is installed in a subprocess, never in the test runner."""
import io
import json
from pathlib import Path
import subprocess
import sys

import pytest

from synapse import action_isolation, syn_action

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux action worker")


def test_kernel_restricts_worker():
    # Probe the same policy with harmless operations. No connection is made.
    probe = """
import errno, json, os, socket, sys
sys.path.insert(0, sys.argv[1])
from synapse.action_isolation import restrict_worker
def available(operation):
    try:
        operation()
    except PermissionError as exc:
        assert exc.errno == errno.EPERM
        return False
    return True
def local_socket():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM):
        pass
before = available(local_socket)
restrict_worker()
checks = [
    lambda: os.open(os.devnull, os.O_RDONLY),
    lambda: os.read(0, 0),
    lambda: os.write(2, b""),
    lambda: os.pipe(),
    local_socket,
]
print(json.dumps([before, [available(operation) for operation in checks]]))
"""
    process = subprocess.run(
        [sys.executable, "-I", "-B", "-S", "-c", probe, str(Path(__file__).resolve().parents[2])],
        capture_output=True, check=True, timeout=6, env={}, cwd="/")
    before, after = json.loads(process.stdout)
    assert after == [False] * 5
    print("socket creation before filter:", before, "after:", after[-1])


def test_isolation_failure_precedes_parsing(monkeypatch, capsysbinary):
    import resource
    import synapse

    def unavailable():
        raise OSError("private diagnostic")

    monkeypatch.setattr(action_isolation, "restrict_worker", unavailable)
    monkeypatch.setattr(resource, "setrlimit", lambda *args: None)
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"print(1)")))
    monkeypatch.setattr(synapse, "compile_to_ast", lambda src: pytest.fail("unfiltered parse"))
    syn_action._worker()
    error = json.loads(capsysbinary.readouterr().out)["error"]
    assert "isolation unavailable" in error and "private" not in error


@pytest.mark.parametrize("stage", ["library", "init", "resolve", "rule", "load"])
def test_failed_policy_is_fatal(monkeypatch, stage):
    from unittest.mock import Mock

    lib = Mock()
    lib.seccomp_init.return_value = 0 if stage == "init" else 1
    lib.seccomp_syscall_resolve_name.return_value = -1 if stage == "resolve" else 1
    lib.seccomp_rule_add_array.return_value = -1 if stage == "rule" else 0
    lib.seccomp_load.return_value = -1 if stage == "load" else 0
    loader = Mock(return_value=lib, side_effect=OSError() if stage == "library" else None)
    monkeypatch.setattr(action_isolation.c, "CDLL", loader)
    with pytest.raises((OSError, RuntimeError)):
        action_isolation.restrict_worker()
    if stage not in {"library", "init"}:
        lib.seccomp_release.assert_called_once_with(1)


def test_user_expressions_still_work_under_filter():
    assert syn_action.run_syn('print(upper("Straße")) print(llm(prompt "triage"))') == (
        "STRASSE\n[mock] Processing: triage...")


def test_durable_boundaries():
    from synapse import compile_to_ast
    from synapse.durable_profile import CognitiveProfileViolation, validate_cognitive_program
    with pytest.raises(CognitiveProfileViolation):
        validate_cognitive_program(compile_to_ast('fn work() { run_syn("print(1)") } work()'))


def test_policy_permits_only_anonymous_non_executable_mappings(monkeypatch):
    """Check the argument filters supplied to the kernel without mapping executable pages."""
    import errno
    import mmap
    from unittest.mock import Mock

    lib = Mock()
    names = []
    calls = {}
    def resolve(name):
        names.append(name.decode("ascii"))
        return len(names) - 1
    def add(context, action, number, length, rules):
        assert action == 0x7fff0000
        calls[names[number]] = [(rule.index, rule.op, rule.a, rule.b) for rule in rules]
        return 0
    lib.seccomp_init.return_value = 1
    lib.seccomp_syscall_resolve_name.side_effect = resolve
    lib.seccomp_rule_add_array.side_effect = add
    lib.seccomp_load.return_value = 0
    monkeypatch.setattr(action_isolation.c, "CDLL", lambda name: lib)
    action_isolation.restrict_worker()
    lib.seccomp_init.assert_called_once_with(0x00050000 | errno.EPERM)
    lib.seccomp_load.assert_called_once_with(1)
    assert calls["mmap"] == [(2, 7, mmap.PROT_EXEC, 0), (3, 7, mmap.MAP_ANONYMOUS, mmap.MAP_ANONYMOUS)]
    assert calls["write"] == [(0, 4, 1, 0)]
    assert not ({"fork", "clone", "execve", "execveat", "mprotect", "openat", "socket", "connect"} & calls.keys())
