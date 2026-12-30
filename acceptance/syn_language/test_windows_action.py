"""Portable launcher contract tests plus real execution on Windows hosts."""
import ctypes as c
import io
import json
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from synapse import syn_action, windows_action as windows


def test_windows_route(monkeypatch):
    platform = SimpleNamespace(platform="win32", executable=sys.executable)
    monkeypatch.setattr(syn_action, "sys", platform)
    monkeypatch.setattr(windows, "system_environment", lambda: {"SystemRoot": r"C:\Windows"})
    launch = Mock(return_value=SimpleNamespace(stdout=b'{"output":"7"}'))
    monkeypatch.setattr(subprocess, "run", launch)
    assert syn_action.run_syn("print(7)") == "7"
    args, = launch.call_args.args
    options = launch.call_args.kwargs
    assert "windows_action import launch" in args[5] and "print(7)" not in str(args)
    assert options["input"] == b"print(7)" and options["env"] == {"SystemRoot": r"C:\Windows"}
    assert options["timeout"] == 6 and options["check"]
    launch.side_effect = subprocess.CalledProcessError(1, args)
    with pytest.raises(RuntimeError, match="worker unavailable"):
        syn_action.run_syn("print(7)")
    assert launch.call_count == 2, "unexpected unconfined retry"
    platform.platform = "unsupported"
    with pytest.raises(RuntimeError, match="isolation unavailable"):
        syn_action.run_syn("print(7)")
    assert launch.call_count == 2


def test_system_directory(monkeypatch):
    def directory(buffer, size):
        buffer.value = r"C:\Windows"
        return len(buffer.value)
    monkeypatch.setattr(windows, "_kernel", lambda *args: directory)
    assert windows.system_environment() == {"SystemRoot": r"C:\Windows"}
    monkeypatch.setattr(windows, "_kernel", lambda *args: lambda *args: 0)
    with pytest.raises(OSError):
        windows.system_environment()


@pytest.mark.parametrize("fail", [None, "job", "sid", "handles", "capabilities", "jobs", "create", "wait"])
def test_launch_requires_every_boundary(monkeypatch, fail):
    calls = []
    attrs = {}

    def api(dll, name, *types):
        def call(*args):
            calls.append(name)
            if name == "CreateJobObjectW":
                return 42
            if name == "GetStdHandle":
                return -args[0]
            if name == "SetInformationJobObject":
                limits = args[2]._obj
                assert args[1] == 9 and limits.basic.flags == 0x210A
                assert limits.basic.process_time == 40000000 and limits.basic.active == 1
                assert limits.memory == 256 << 20
                return fail != "job"
            if name == "DeriveAppContainerSidFromAppContainerName":
                args[1]._obj.value = 123
                return int(fail == "sid")
            if name == "InitializeProcThreadAttributeList":
                args[3]._obj.value = 256
            if name == "UpdateProcThreadAttribute":
                key = {0x20002: "handles", 0x20009: "capabilities", 0x2000D: "jobs"}[args[2]]
                attrs[key] = args[3]._obj
                return key != fail
            if name == "CreateProcessW":
                assert list(attrs["jobs"]) == [42] and list(attrs["handles"]) == [10, 11, 12]
                caps = attrs["capabilities"]
                assert caps.sid == 123 and not caps.capabilities and caps.count == 0
                assert args[5] == 0x08080000 and args[8]._obj.attributes
                assert "synapse.syn_action import _worker" in args[1].value
                return fail != "create"
            if name == "WaitForSingleObject":
                return int(fail == "wait")
            return True
        return call

    monkeypatch.setattr(windows, "_api", api)
    monkeypatch.setattr(c, "WinError", OSError, raising=False)
    monkeypatch.setattr(c, "get_last_error", lambda: 5, raising=False)
    monkeypatch.setattr(windows, "sys", SimpleNamespace(argv=["", "package"], executable=sys.executable))
    if fail:
        with pytest.raises(OSError):
            windows.launch()
    else:
        windows.launch()
    assert ("CreateProcessW" in calls) == (fail in (None, "create", "wait"))
    assert calls[-1] == "CloseHandle"


@pytest.mark.parametrize("job, app", [(0, 1), (1, 0), (1, 1)])
def test_before_parsing(monkeypatch, job, app):
    def api(dll, name, *types):
        def call(*args):
            if name == "IsProcessInJob":
                args[-1]._obj.value = job
            if name == "GetTokenInformation":
                assert args[1] == 29
                args[2]._obj.value = app
            return 1
        return call
    monkeypatch.setattr(windows, "_api", api)
    stream = io.BytesIO()
    monkeypatch.setattr(syn_action, "sys", SimpleNamespace(
        platform="win32", stdin=SimpleNamespace(buffer=io.BytesIO(b"print(1)")),
        stdout=SimpleNamespace(buffer=stream)))
    if not (job and app):
        monkeypatch.setattr("synapse.compile_to_ast", lambda src: pytest.fail("unconfined parse"))
    syn_action._worker()
    result = json.loads(stream.getvalue())
    if job and app:
        assert result == {"output": "1"}
    else:
        assert "isolation unavailable" in result["error"]


@pytest.mark.skipif(sys.platform != "win32", reason="requires actual Windows AppContainer")
def test_windows_native_worker(monkeypatch):
    monkeypatch.setenv("SYNAPSE_LLM_PROVIDER", "invalid")
    assert syn_action.run_syn('print(join(["a","b"], "/"))') == "a/b"
    with pytest.raises(RuntimeError, match="action profile"):
        syn_action.run_syn("print(time())")
    with pytest.raises(RuntimeError, match="limit|FuelExhausted"):
        syn_action.run_syn("while true {}")
