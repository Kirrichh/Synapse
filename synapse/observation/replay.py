"""Reconstruct a durable step without resuming a project, serving a suspension, or binding memory."""
from __future__ import annotations

import contextlib
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from .. import application as app, ast
from ..durable_profile import MEMORY_BUILTINS, _walk, validate_cognitive_program
from .causes import LineQuery
from .path import ExecutionPath, MissingRecord


def _engine(artifact, tree):
    state = artifact["replay_state"]
    source, history = state["source_code"], state["execution_history"]
    inputs = copy.deepcopy(artifact["initial_bindings"]["value"])
    cognitive = artifact.get("execution_profile") == app.DURABLE_COGNITIVE_PROFILE
    owned = validate_cognitive_program(tree) if cognitive else app._validate_durable_ast(tree)
    app._validate_initial_bindings(inputs, owned)
    # Never restore a host environment or an object graph supplied by the recording.
    snapshot = {"source_code": source, "execution_history": copy.deepcopy(history)}
    if cognitive:
        return app._cognitive.open_cognitive_interpreter(
            run_id=artifact["run_id"], source_code=source, initial_bindings=inputs,
            factory=None, run=None, replay_state=snapshot if history else None)
    engine = app.Interpreter()
    engine.source_code = source
    engine._durable_mailbox_wait_enabled = True
    if history:
        engine.load_snapshot(snapshot)
    app._apply_initial_bindings(engine, inputs)
    return engine


def reconstruct(artifact, *, lines=(), limit=100, start=0, stop=None, values=False, why=None, call=None, column=None):
    if artifact.get("memory") is not None:
        return {"status": "MEMORY_BOUND"}
    tree = app.compile_to_ast(artifact["source"]["content"])
    for node in _walk(tree):
        if isinstance(node, (ast.MemoryPalaceDef, ast.ConsolidateStmt)) or (
                isinstance(node, ast.CallExpr) and isinstance(node.callee, ast.Variable)
                and node.callee.name in MEMORY_BUILTINS):
            return {"status": "EXTERNAL_SESSION_REQUIRED"}
    engine = _engine(artifact, tree)
    observed = ExecutionPath(offline=True, lines=lines, limit=limit, start=start, stop=stop, values=values,
                             why=LineQuery(tree, why, call, column) if why else None)
    engine.observation = observed
    history = artifact["replay_state"]["execution_history"]
    flow = engine.interpret_async(tree)
    outcome = {"origin": "RECONSTRUCTED", "output": "UNAVAILABLE", "path": "UNAVAILABLE"}
    try:
        # Never send anything into a suspension, including None.
        next(flow)
    except StopIteration:
        lines_out = [str(line) for line in engine.output_buffer]
        actual = {"line_count": len(lines_out), "digest": app._sha256_prefixed_value(lines_out)}
        matches = actual == artifact["output_state"]
        consumed = engine.execution_history == history and engine.runtime.replay.recorded_length() == len(history)
        outcome["output"] = "MATCH" if matches else "DIFFERENT"
        outcome["status"] = ("COMPLETED" if consumed and matches and artifact["status"] == "COMPLETED"
                             else "DIVERGED")
    except MissingRecord:
        outcome["status"] = "MISSING_RECORD"
    except Exception as error:
        outcome.update(status="STOPPED", exception=type(error).__name__)
    else:
        outcome["status"] = "SUSPENDED"
    finally:
        flow.close()
    outcome.update(observed.report())
    outcome["fingerprint"] = observed.fingerprint()
    if "why" in outcome and (outcome["status"] != "COMPLETED" or observed.gaps):
        outcome["why"]["coverage"] = "PARTIAL"
    return outcome


def _deny_effects(event, args):
    if event.startswith(("socket.", "subprocess.", "os.exec", "os.spawn", "os.fork", "os.posix_spawn")) or event in {
            "os.system", "os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.link", "os.symlink",
            "os.truncate", "os.chmod", "os.chown", "sqlite3.connect", "ctypes.dlopen"}:
        raise MissingRecord()
    if event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
        raise MissingRecord()


def worker():
    """Private entry point. No project paths, application secrets or session handles in the child."""
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CPU, (35, 36))
    resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
    request = json.load(sys.stdin)
    sys.addaudithook(_deny_effects)
    # Avoid forwarding any program output or diagnostics to the operator.
    try:
        with contextlib.redirect_stdout(None), contextlib.redirect_stderr(None):
            result = reconstruct(**request)
    except Exception:
        result = {"status": "RECONSTRUCTION_UNAVAILABLE"}
    print(json.dumps(result, allow_nan=False))


def isolated(artifact, **options):
    if artifact is None:
        return {"status": "NO_PROGRAM"}
    if sys.platform != "linux":
        return {"status": "ISOLATION_UNAVAILABLE"}
    launcher = ("import sys; sys.path.insert(0, sys.argv[1]); "
                "from synapse.observation.replay import worker; worker()")
    try:
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, "-I", "-B", "-c", launcher, str(Path(__file__).resolve().parents[2])],
                input=json.dumps({"artifact": artifact, **options}).encode("ascii"),
                cwd=directory, env={"LC_ALL": "C.UTF-8"}, timeout=45,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
            return json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"status": "WORKER_UNAVAILABLE"}
