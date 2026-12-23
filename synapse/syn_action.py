"""Experimental, resource-bounded execution of the computational Syn subset."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

MAX_SOURCE = 64 * 1024
MAX_OUTPUT = 64 * 1024
MAX_LOOPS = 1_000_000


def validate_source(source: str) -> None:
    if type(source) is not str or len(source) > MAX_SOURCE or len(source.encode("utf-8")) > MAX_SOURCE:
        raise ValueError("run_syn expects at most 64 KiB of Syn source")


def run_syn(source: str) -> str:
    validate_source(source)
    # Source is data on stdin, never part of a command line.
    entry = "import sys; sys.path.insert(0, sys.argv[1]); "
    environment = {}
    if sys.platform == "linux":
        entry += "from synapse.syn_action import _worker; _worker()"
        cwd = "/"
    elif sys.platform == "win32":
        entry += "from synapse.windows_action import launch; launch()"
        from .windows_action import system_environment
        cwd = str(Path(sys.executable).resolve().parent)
        try:
            environment = system_environment()
        except OSError as exc:
            raise RuntimeError("run_syn: Windows isolation unavailable") from exc
    else:
        raise RuntimeError("run_syn: isolation unavailable on this platform")
    try:
        process = subprocess.run(
            [sys.executable, "-I", "-B", "-S", "-c", entry, str(Path(__file__).resolve().parent.parent)],
            input=source.encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=environment, cwd=cwd, timeout=6, check=True,
        )
        result = json.loads(process.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise RuntimeError("run_syn: worker unavailable or resource limit reached") from exc
    if "error" in result:
        raise RuntimeError("run_syn: sub-program failed: " + result["error"])
    return result["output"]


def _validate(root, nodes):
    from . import ast
    from .builtins import BUILTINS
    from .pure_operations import PURE_OPERATIONS

    allowed = (ast.Program, ast.FnDef, ast.LetStmt, ast.AssignStmt, ast.ReturnStmt,
               ast.ExprStmt, ast.IfStmt, ast.WhileStmt, ast.ForStmt, ast.CallExpr,
               ast.Variable, ast.Literal, ast.BinaryExpr, ast.UnaryExpr, ast.ListExpr,
               ast.DictExpr, ast.LLMCall, ast.PromptExpr, ast.MemberAccess)
    functions = {s.name for s in root.statements if isinstance(s, ast.FnDef)}
    calls = {*PURE_OPERATIONS, "print", "len", "range", "str", "int", "float", "type",
             "abs", "sum", "min", "max", "sorted", "reversed", "any", "all"}
    if functions.intersection(BUILTINS):
        raise ValueError("reserved function name")
    for node in nodes:
        if type(node) not in allowed:
            raise ValueError(f"{type(node).__name__} outside the action profile")
        if isinstance(node, ast.Variable) and node.name in BUILTINS and node.name not in calls:
            raise ValueError("builtin outside the action profile")
        if isinstance(node, ast.MemberAccess) and node.member != "__getitem__":
            raise ValueError("member outside the action profile")
        if isinstance(node, ast.CallExpr):
            if isinstance(node.callee, ast.MemberAccess) and len(node.args) == 1:
                continue
            if not isinstance(node.callee, ast.Variable) or node.callee.name not in calls | functions:
                raise ValueError("call outside the action profile")


def _linux_limits():
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    resource.setrlimit(resource.RLIMIT_CPU, (4, 4))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))


def _worker():
    from . import Interpreter, compile_to_ast
    from .durable_profile import _walk

    if sys.platform == "linux":
        from .action_isolation import restrict_worker
        _linux_limits()
    elif sys.platform == "win32":
        from .windows_action import verify_worker as restrict_worker
    else:
        raise RuntimeError("unsupported action worker")

    class Output(list):
        used = 0

        def append(self, line):
            self.used += len(line.encode("utf-8")) + int(bool(self))
            if self.used > MAX_OUTPUT:
                raise ValueError("output limit exceeded")
            super().append(line)

    try:
        interpreter = Interpreter(environ={}, loop_fuel_limit=MAX_LOOPS)
        interpreter.output_buffer = Output()
        # Initialize lazy imports before sealing the process.
        if interpreter.llm_backend.gateway_config.provider != "mock":
            raise RuntimeError("only the mock provider is permitted")
        source = sys.stdin.buffer.read(MAX_SOURCE + 1)
        if len(source) > MAX_SOURCE:
            raise ValueError("input limit exceeded")
        try:
            restrict_worker()
        except Exception:
            raise RuntimeError("required worker isolation unavailable") from None
        root = compile_to_ast(source.decode("utf-8"))
        _validate(root, _walk(root))
        interpreter.interpret(root)
        result = {"output": interpreter.get_output()}
    except Exception as exc:
        result = {"error": f"{type(exc).__name__}: {str(exc)[:240]}"}
    sys.stdout.buffer.write(json.dumps(result).encode("ascii"))
