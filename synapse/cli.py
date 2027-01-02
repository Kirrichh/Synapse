"""Synapse CLI for alpha3e tooling."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Iterable, Optional, TextIO, TYPE_CHECKING

from .application import (
    DurableResumeRequest,
    DurableRunRequest,
    DurableRunResult,
    FileExecutionRequest,
    ReplRequest,
    SourceExecutionRequest,
    RuntimeExecutionResult,
    durable_error_result,
    execute_durable_run,
    execute_durable_resume,
    execute_file,
    execute_source as execute_runtime_source,
    metrics_text,
    run_repl as run_runtime_repl,
)
from .golden_replay import (
    replay_mock_artifact,
    ArtifactIntegrityError,
    DeterministicReplayError,
    ReplayArtifactError,
)
if TYPE_CHECKING:
    from .change import ControlledChangeResult
    from .experiments.gold.knowledge_environment import ConnectProjectResult, ProjectStatusResult
from .debugger_core import (
    EventInjectionValidator,
    GoldenArtifactTraceAdapter,
    ForkDisposedError,
    ForkLifecycleError,
    ForkRegistry,
    ForkResourceLimitError,
    find_trace_divergence,
    GovernanceViolationError,
    REPLAY_DETERMINISTIC,
    REPLAY_EXPLORATORY_LIVE,
)


ARGUMENT_PARSER = argparse.ArgumentParser


def __getattr__(name):
    # Preserve the public change-handler bindings without loading the change
    # subsystem for unrelated commands. There is still one operation owner.
    if name in {"ControlledChangeRequest", "ControlledChangeResult", "execute_controlled_change"}:
        from . import change
        value = getattr(change, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

class CLIArgError(ValueError):
    """Raised for transport-level CLI argument errors."""


class CLICompareIntegrityError(RuntimeError):
    """Raised when debug compare cannot trust artifact/replay integrity."""


class SynapseDebugParser (argparse.ArgumentParser):
    """Debug CLI parser with Synapse-stable transport error semantics.

    argparse defaults to SystemExit(2) for syntax errors. The debugger CLI
    contract reserves exit 1 for transport-level CLI argument/JSON errors, so
    parse errors are converted into CLIArgError and mapped by run_debug_cli.
    Help remains the normal argparse success path via SystemExit(0).
    """

    def error(self, message: str) -> None:  # pragma: no cover - exercised through run_debug_cli
        raise CLIArgError(message)


DEBUG_PARSER_CLASS = SynapseDebugParser


_DEBUG_REGISTRY = ForkRegistry()



def _json_dump(data: Any) -> str:
    return json.dumps(data, sort_keys=True)


def _parse_json_payload(raw: str) -> dict[str, Any]:
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise CLIArgError(f"malformed json: {exc.msg}") from exc
    if not isinstance(payload, dict):
        raise CLIArgError("payload must be a JSON object")
    return payload


def _error_exit(exc: Exception, stderr: TextIO) -> int:
    if isinstance(exc, CLIArgError):
        print(f"cli: invalid argument / malformed json — {exc}", file=stderr)
        return 1
    if isinstance(exc, CLICompareIntegrityError):
        print(f"core: replay artifact integrity error — {exc}", file=stderr)
        return 8
    if isinstance(exc, GovernanceViolationError):
        print(f"core: governance violation — {exc}", file=stderr)
        return 2
    if isinstance(exc, DeterministicReplayError):
        print(f"core: deterministic replay constraint violated — {exc}", file=stderr)
        return 3
    if isinstance(exc, ForkDisposedError):
        print(f"core: {exc}", file=stderr)
        return 4
    if isinstance(exc, ForkLifecycleError):
        print(f"core: invalid fork lifecycle transition — {exc}", file=stderr)
        return 5
    if isinstance(exc, ForkResourceLimitError):
        print(f"core: fork resource limit exceeded — {exc}", file=stderr)
        return 6
    if isinstance(exc, (KeyError, ValueError)):
        print(f"cli: invalid argument / malformed json — {exc}", file=stderr)
        return 1
    print(f"cli: invalid argument / malformed json — {exc}", file=stderr)
    return 1


def _record_view(record: Any) -> dict[str, Any]:
    return {
        "fork_id": record.fork_id,
        "parent_history_hash": record.parent_history_hash,
        "parent_fork_id": record.parent_fork_id,
        "mode": record.mode,
        "status": record.status,
        "metadata": dict(record.metadata),
    }


def _fork_resource_deltas(registry: ForkRegistry, fork_id: str) -> list[dict[str, Any]]:
    """Return read-only state deltas for attached debugger resources.

    Patch 3 has no session persistence and no long-lived daemon. This helper is
    intentionally read-only and only supports process-scoped tests/diagnostics.
    """
    deltas: list[dict[str, Any]] = []
    for resource in getattr(registry, "_resources", {}).get(fork_id, []):
        if hasattr(resource, "state_delta"):
            deltas.append(resource.state_delta())
    return deltas


def _debug_fork(args: argparse.Namespace, registry: ForkRegistry, stdout: TextIO) -> int:
    record = registry.create_fork(parent_history_hash=args.parent_hash, mode=args.mode)
    print(_json_dump({"created": _record_view(record)}), file=stdout)
    return 0


def _debug_dispose(args: argparse.Namespace, registry: ForkRegistry, stdout: TextIO) -> int:
    record = registry.dispose(args.fork_id)
    print(_json_dump({"disposed": _record_view(record)}), file=stdout)
    return 0


def _debug_status(args: argparse.Namespace, registry: ForkRegistry, stdout: TextIO) -> int:
    record = registry.get(args.fork_id)
    print(_json_dump({"status": _record_view(record)}), file=stdout)
    return 0


def _debug_inject_event(args: argparse.Namespace, registry: ForkRegistry, stdout: TextIO) -> int:
    payload = _parse_json_payload(args.payload)
    validator = EventInjectionValidator(registry)
    result = validator.validate_injection(
        fork_id=args.fork_id,
        event_type=args.event_type,
        payload=payload,
    )
    print(_json_dump({
        "validated": {
            "allowed": result.allowed,
            "event_type": result.event_type,
            "fork_id": result.fork_id,
            "payload": result.sanitized_payload,
            "reason": result.reason,
        }
    }), file=stdout)
    return 0


def _debug_compare(args: argparse.Namespace, registry: ForkRegistry, stdout: TextIO) -> int:
    """Compare two artifact-backed traces via the core divergence engine.

    P7 intentionally compares artifact directories, not fork ids. ForkRecord is
    identity/lifecycle metadata and does not yet carry execution_history. The
    CLI does not compute hashes; it loads read-only trace adapters and delegates
    forensic comparison to find_trace_divergence().
    """
    left = Path(args.left_artifact)
    right = Path(args.right_artifact)
    if not left.exists() or not left.is_dir():
        raise CLIArgError(f"left artifact directory not found: {left}")
    if not right.exists() or not right.is_dir():
        raise CLIArgError(f"right artifact directory not found: {right}")
    try:
        result = find_trace_divergence(
            GoldenArtifactTraceAdapter(left),
            GoldenArtifactTraceAdapter(right),
        )
    except (ReplayArtifactError, DeterministicReplayError) as exc:
        raise CLICompareIntegrityError(str(exc)) from exc
    print(_json_dump(result.to_dict()), file=stdout)
    return 0 if result.equal else 7


def _build_debug_parser() -> argparse.ArgumentParser:
    parser = DEBUG_PARSER_CLASS(prog="synapse debug")
    sub = parser.add_subparsers(dest="debug_cmd", required=True, parser_class=DEBUG_PARSER_CLASS)

    fork = sub.add_parser("fork")
    fork.add_argument("--from", dest="parent_hash", required=True)
    fork.add_argument(
        "--mode",
        choices=[REPLAY_DETERMINISTIC, REPLAY_EXPLORATORY_LIVE],
        default=REPLAY_DETERMINISTIC,
    )

    dispose = sub.add_parser("dispose")
    dispose.add_argument("fork_id")

    inject = sub.add_parser("inject-event")
    inject.add_argument("--fork-id", required=True)
    inject.add_argument("--type", dest="event_type", required=True)
    inject.add_argument("--payload", required=True)

    compare = sub.add_parser("compare")
    compare.add_argument("left_artifact")
    compare.add_argument("right_artifact")
    from .observation.commands import register
    register(sub, compare)

    status = sub.add_parser("status")
    status.add_argument("fork_id")
    return parser


def run_debug_cli(
    argv: Optional[Iterable[str]] = None,
    *,
    registry: Optional[ForkRegistry] = None,
    stdout: Optional[TextIO] = None,
    stderr: Optional[TextIO] = None,
) -> int:
    """Run the process-scoped debugger CLI surface.

    This is a thin transport layer. It parses command-line arguments and JSON,
    then delegates structural/governance decisions to debugger_core.
    """
    registry = registry or _DEBUG_REGISTRY
    stdout = stdout or sys.stdout
    stderr = stderr or sys.stderr
    parser = _build_debug_parser()
    try:
        args = parser.parse_args(list(argv or []))
        if args.debug_cmd == "fork":
            return _debug_fork(args, registry, stdout)
        if args.debug_cmd == "dispose":
            return _debug_dispose(args, registry, stdout)
        if args.debug_cmd == "inject-event":
            return _debug_inject_event(args, registry, stdout)
        if args.debug_cmd == "compare" and not args.details:
            if any(x is not None for x in (args.left_invocation, args.right_invocation, args.step, args.attempt,
                                            args.left_path_record, args.right_path_record)):
                raise CLIArgError("evidence options require --details")
            return _debug_compare(args, registry, stdout)
        if args.debug_cmd in {"inspect", "trace", "why", "compare"}:
            from .observation.commands import run
            return run(args, stdout, stderr)
        if args.debug_cmd == "status":
            return _debug_status(args, registry, stdout)
        raise CLIArgError(f"unknown debug command: {args.debug_cmd}")
    except SystemExit as exc:  # argparse transport error
        if exc.code == 0:
            return 0
        print("cli: invalid argument / malformed json", file=stderr)
        return 1
    except Exception as exc:  # mapped core/transport errors
        return _error_exit(exc, stderr)


def _display_change_result(result: ControlledChangeResult) -> None:
    print(f"Controlled Change outcome: {result.outcome}")
    if result.report_path:
        print(f"Report: {result.report_path}")
    if result.verified_commit:
        print(f"Verified commit: {result.verified_commit}")
    if result.verified_tree:
        print(f"Verified tree: {result.verified_tree}")
    if result.evidence_ref:
        print(f"Evidence ref: {result.evidence_ref}")
    if result.application:
        print(f"Application status: {result.application.status}")
    print(f"Cleanup status: {result.cleanup_status}")
    if result.worktree_path:
        print(f"Worktree: {result.worktree_path}")


def handle_change_apply(args: argparse.Namespace) -> int:
    module = sys.modules[__name__]
    request = module.ControlledChangeRequest(
        base=args.base,
        task_path=args.task,
        keep_worktree=args.keep_worktree,
        report_dir=args.report_dir,
        environment_kind=args.environment_kind,
    )
    result = module.execute_controlled_change(request)
    _display_change_result(result)
    return result.exit_code


def _render_connect_result(result: ConnectProjectResult) -> None:
    if result.record_path is not None:
        print(f"Project connected: {result.record_path}")
    for diagnostic in result.diagnostics:
        print(diagnostic, file=sys.stderr)


def handle_project_connect(args: argparse.Namespace) -> int:
    from .experiments.gold.knowledge_environment import ConnectProjectRequest, execute_connect_project

    request = ConnectProjectRequest(
        repo_root=Path(args.repo).resolve(),
        state_root=Path(args.state_dir).resolve(),
        declaration_path=Path(args.declaration).resolve(),
    )
    result = execute_connect_project(request)
    _render_connect_result(result)
    return result.exit_code


def _render_status_result(result: ProjectStatusResult) -> None:
    status = result.status
    if status is not None:
        print(f"Repository: {status.repo_root}")
        print(f"Connected revision: {status.connected_revision}")
        print(f"Current revision: {status.current_revision}")
        if status.current_revision != status.connected_revision:
            print("Revision drift: the repository has moved since it was connected")
        print(f"Policy version: {status.policy_version}")
        print(f"Environment profile: {status.environment_profile_id}")
        if status.python_roots:
            print(f"Python import roots: {', '.join(status.python_roots)}")
        print(f"Entitlements declared: {status.entitlements_declared}")
        print(f"Library candidates: {status.library_candidates}")
        print(f"Gold available: {status.gold_available}")
        if status.gold_unavailable_reason:
            print(f"Gold unavailable: {status.gold_unavailable_reason}")
    for diagnostic in result.diagnostics:
        print(diagnostic, file=sys.stderr)


def handle_project_status(args: argparse.Namespace) -> int:
    from .experiments.gold.knowledge_environment import ProjectStatusRequest, execute_project_status

    result = execute_project_status(
        ProjectStatusRequest(state_root=Path(args.state_dir).resolve())
    )
    _render_status_result(result)
    return result.exit_code


def _render_runtime_result(result: RuntimeExecutionResult) -> None:
    if result.artifact:
        print(json.dumps(result.artifact.to_json(), sort_keys=True))
        return
    if result.output:
        print(result.output)
    elif result.exit_code == 0:
        print("")
    for diagnostic in result.diagnostics:
        print(f"Error: {diagnostic}", file=sys.stderr)


def _render_durable_result(result: DurableRunResult) -> None:
    if result.public_payload:
        print(json.dumps(result.public_payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")))
    for diagnostic in result.diagnostics:
        print(diagnostic, file=sys.stderr)


def _memory_factory(args: argparse.Namespace):
    """The memory owner a durable run binds: a connected project and its frozen configuration."""
    if args.project_state is None:
        return None
    from .memory_consolidation.configuration import read_memory_configuration
    from .memory_consolidation.factory import MemoryFactory

    if (args.exam_mode is None) != (args.exam_snapshot is None):
        raise ValueError("an exam names both its mode and the snapshot it reads")
    exam = None if args.exam_mode is None else {"mode": args.exam_mode, "snapshot": args.exam_snapshot}
    if args.exam_trial is not None:
        if exam is None:
            raise ValueError("a trial arm is an exam: it names its mode and snapshot")
        exam["trial"] = args.exam_trial
    factory = MemoryFactory(Path(args.project_state), read_memory_configuration(Path(args.memory_config)), exam=exam)
    # A configuration the owner has not adopted is refused here, by name, before anything runs.
    factory.check_binding()
    return factory


def _handle_run(args: argparse.Namespace) -> int:
    if args.durable:
        input_from_stdin = args.input_file == "-"
        try:
            memory = _memory_factory(args)
        except (OSError, ValueError) as exc:
            print(f"memory: {exc}", file=sys.stderr)
            result = _durable_invalid_input()
            _render_durable_result(result)
            return result.exit_code
        observation = None
        if args.observe:
            from .observation import records
            from .observation.path import ExecutionPath
            try:
                build = records.build_id()
                observation = ExecutionPath()
            except OSError:
                print("observation: build unavailable", file=sys.stderr)
        result = execute_durable_run(
            DurableRunRequest(
                source_path=Path(args.file),
                state_dir=Path(args.state_dir),
                run_id=args.run_id,
                correlation_id=args.correlation_id,
                input_file=None if input_from_stdin or args.input_file is None else Path(args.input_file),
                input_from_stdin=input_from_stdin,
                memory=memory,
                observation=observation,
            ),
            stdin=sys.stdin,
        )
        if observation is not None and "artifact_path" in result.public_payload:
            try:
                records.write(args.observe, Path(result.public_payload["artifact_path"]), observation, build)
            except Exception:
                print("observation: path record not written", file=sys.stderr)
        _render_durable_result(result)
        return result.exit_code
    if args.source is not None:
        result = execute_runtime_source(SourceExecutionRequest(args.source))
    else:
        result = execute_file(
            FileExecutionRequest(
                path=Path(args.file),
                record=args.record,
                output_dir=Path(args.output) if args.output else None,
                layer=args.layer or "strict",
            )
        )
    _render_runtime_result(result)
    return result.exit_code


def _handle_memory(args: argparse.Namespace, ap) -> int:
    """``synapse memory forget|restore|reassess|trial``: operator acts, recorded by the owner before any body changes.

    ``reassess`` judges the recorded memory again under the given configuration and the court policy in force,
    without calling any tool or model, publishes what changed and adopts the configuration."""
    from .memory_consolidation.configuration import read_memory_configuration
    from .memory_consolidation.factory import MemoryFactory

    if args.memory_cmd not in {"forget", "restore", "reassess", "trial"}:
        ap.error("synapse memory requires forget, restore, reassess or trial")
    try:
        factory = MemoryFactory(Path(args.project_state), read_memory_configuration(Path(args.memory_config)))
        if args.memory_cmd == "forget":
            result = {"acts": factory.forget(args.quantum, reason=args.reason, operator=args.operator)}
        elif args.memory_cmd == "reassess":
            result = {"consolidation": factory.reassess()}
        elif args.memory_cmd == "trial":
            result = {"trial": factory.trial([Path(item) for item in args.arm], stand=args.stand,
                                             scope=json.loads(args.scope))}
        else:
            result = {"acts": [factory.restore(args.quantum)]}
    except (OSError, ValueError) as exc:
        print(_json_dump({"status": "REFUSED", "reason": str(exc)}))
        return 2
    print(_json_dump({"status": "RECORDED", **result}))
    return 0


def _resolve_memory(descriptor):
    """The memory factory a run recorded; the subsystem loads only for a run that has one."""
    from .memory_consolidation.factory import resolve_memory

    return resolve_memory(descriptor)


def _handle_resume(args: argparse.Namespace) -> int:
    signal_from_stdin = args.signal_file == "-"
    result = execute_durable_resume(
        DurableResumeRequest(
            state_file=Path(args.state_file),
            suspension_id=args.suspension_id,
            signal_file=None if signal_from_stdin or args.signal_file is None else Path(args.signal_file),
            signal_from_stdin=signal_from_stdin,
            memory_resolver=_resolve_memory,
        ),
        stdin=sys.stdin,
    )
    _render_durable_result(result)
    return result.exit_code


def _durable_invalid_input() -> DurableRunResult:
    return durable_error_result(2, "INVALID_CLI_INPUT", "Invalid durable input")


def main(argv=None) -> int:
    ap = ARGUMENT_PARSER(prog="synapse")
    sub = ap.add_subparsers(
        dest="cmd", metavar="{run,repl,replay,resume,project,memory,debug,metrics,change,approve,revoke-approval,machine,access}")

    sub.add_parser("machine", help="serve the bounded desktop control protocol over binary stdin/stdout")
    from .access.cli import configure as configure_access
    configure_access(sub.add_parser("access", help="manage explicit operator-delegated application access"))

    run = sub.add_parser("run")
    run.add_argument("file", nargs="?")
    run.add_argument("-c", "--source", help="execute a Synapse source string")
    run.add_argument("--record", action="store_true", help="record a golden replay artifact")
    run.add_argument("--output", help="artifact output directory for --record")
    run.add_argument("--layer", choices=["strict", "smoke"], default=None)
    run.add_argument("--durable", action="store_true", help="execute initial durable run")
    run.add_argument("--observe", type=Path, help="write a separate execution fingerprint to a new file")
    run.add_argument("--state-dir", help="existing durable state directory")
    run.add_argument("--run-id", help="durable run id")
    run.add_argument("--correlation-id", help="durable correlation id")
    run.add_argument("--input-file", help="strict JSON object file for initial bindings, or - for stdin")
    run.add_argument("--project-state", help="connected project state that owns this run's memory")
    run.add_argument("--memory-config", help="frozen memory configuration JSON for --project-state")
    run.add_argument("--exam-mode", choices=("A", "B", "C"),
                     help="exam on a fixed snapshot: A no experience, B admitted habits, C all learned slow-only")
    run.add_argument("--exam-snapshot", help="complete snapshot boundary id an exam reads (bnd_...)")
    run.add_argument("--exam-trial", help="a trial arm: the one learned habit (hab_...) an exam in mode B runs alone")

    sub.add_parser("repl", help="start the Synapse REPL")

    replay = sub.add_parser("replay")
    replay.add_argument("--mock", required=True, help="golden replay artifact directory")

    resume = sub.add_parser("resume")
    resume.add_argument("--state-file", help="durable state artifact JSON")
    resume.add_argument("--suspension-id", help="durable suspension id to resolve")
    resume.add_argument("--signal-file", help="strict JSON signal file, or - for stdin")

    debug = sub.add_parser("debug", description=(
        "Use inspect, trace, why or compare --details for recorded evidence. "
        "Use COMMAND --help for its options."))
    debug.add_argument("debug_args", nargs=argparse.REMAINDER)

    sub.add_parser("metrics")

    project = sub.add_parser("project", help="connect a repository to Synapse and read its standing")
    project_sub = project.add_subparsers(dest="project_cmd")
    project_connect = project_sub.add_parser("connect")
    project_connect.add_argument("--repo", required=True, help="repository to connect")
    project_connect.add_argument("--state-dir", required=True, help="state root for the project's durable world")
    project_connect.add_argument("--declaration", required=True, help="project authority declaration JSON")
    project_status = project_sub.add_parser("status")
    project_status.add_argument("--state-dir", required=True, help="state root of a connected project")
    project_learn = project_sub.add_parser("learn", help="retain source experience and verify explicit source claims")
    project_learn.add_argument("--state-dir", required=True, help="connected project state")
    project_learn.add_argument("--input", required=True, help="source verification declaration JSON")
    project_recall = project_sub.add_parser("recall", help="select retained source experience for a task")
    project_recall.add_argument("--state-dir", required=True, help="connected project state")
    project_recall.add_argument("--input", required=True, help="task scope and statement query JSON")
    project_run = project_sub.add_parser("run", help="start a frozen Gold experiment on a connected project")
    project_run.add_argument("--state-dir", required=True, help="connected project state")
    project_run.add_argument("--input", required=True, help="experimental input declaration JSON")
    project_run.add_argument("--run-dir", required=True, help="new durable run directory outside the worker repository")
    project_resume = project_sub.add_parser("resume", help="resume a frozen Gold run")
    project_resume.add_argument("--run-dir", required=True, help="existing durable run directory")

    memory = sub.add_parser("memory", help="the governing operator's acts on a memory owner's retained experience")
    memory_sub = memory.add_subparsers(dest="memory_cmd")
    for name, text in (("forget", "remove a retained case behind a tombstone (legally significant)"),
                       ("restore", "return a compacted case to processing from its recorded results"),
                       ("reassess", "judge the recorded memory again under a new configuration and adopt it"),
                       ("trial", "record a stand trial of two learned competitors from their two exam arms")):
        act = memory_sub.add_parser(name, help=text)
        act.add_argument("--project-state", required=True, help="connected project state that owns the memory")
        act.add_argument("--memory-config", required=True,
                         help="the owner's memory configuration JSON (for reassess: the one to adopt)")
        if name == "reassess":
            continue
        if name == "trial":
            act.add_argument("--arm", action="append", required=True,
                             help="run artifact of one arm (an exam in mode B with --exam-trial); twice")
            act.add_argument("--stand", required=True, help="the stand both arms ran on, restored before each")
            act.add_argument("--scope", required=True,
                             help='transfer scope JSON: {"fields": {name: [values the stand reproduces]}}')
            continue
        act.add_argument("--quantum", required=True,
                         help="case quantum id (sha256:..., as a court report's quantization names it)")
        if name == "forget":
            act.add_argument("--reason", required=True, help="why the case is forgotten (recorded in the tombstone)")
            act.add_argument("--operator", required=True, help="the operator holding the authority")

    change = sub.add_parser("change")
    change_sub = change.add_subparsers(dest="change_cmd")
    change_apply = change_sub.add_parser("apply")
    change_apply.add_argument("--base", required=True, help="base revision containing the committed task JSON")
    change_apply.add_argument("--task", required=True, help="repository-relative task JSON path")
    change_apply.add_argument("--keep-worktree", action="store_true", help="preserve isolated worktree for inspection")
    change_apply.add_argument("--report-dir", help="directory for the JSON report")
    change_apply.add_argument("--environment-kind", default="UNSPECIFIED", help="environment label recorded in the report")

    approve = sub.add_parser("approve", help="approve repeated matching plans for one frozen run")
    approve.add_argument("request", help="pending approval request JSON")
    approve.add_argument("--store", required=True, help="operator-owned approval store outside worker worktrees")
    approve.add_argument("--for-seconds", type=int, default=3600, help="grant lifetime, default one hour")
    approve.add_argument("--resume-run", help="continue this frozen run after granting approval")
    revoke = sub.add_parser("revoke-approval", help="revoke a run approval grant")
    revoke.add_argument("grant_sha256")
    revoke.add_argument("--store", required=True)

    args = ap.parse_args(argv)

    if args.cmd == "machine":
        from .machine.entry import run_machine
        return run_machine()
    if args.cmd == "access":
        from .access.cli import run as run_access
        return run_access(args, sys.stdout, sys.stderr)

    if args.cmd in {"approve", "revoke-approval"}:
        from .experiments.gold.stage10_composition import execute_approval_action

        try:
            result = execute_approval_action(
                store_root=Path(args.store),
                request_path=Path(args.request) if args.cmd == "approve" else None,
                grant_sha256=args.grant_sha256 if args.cmd == "revoke-approval" else None,
                duration_seconds=args.for_seconds if args.cmd == "approve" else 3600,
            )
        except (OSError, ValueError, TypeError) as exc:
            print(f"approval: {exc}", file=sys.stderr)
            return 2
        print(_json_dump(result))
        if args.cmd == "approve" and args.resume_run is not None:
            from .experiments.gold.runner_composition import execute_gold_project_run
            from .memory_consolidation.project_port import ProjectMemoryCourt

            code, continuation = execute_gold_project_run(run_root=Path(args.resume_run), court=ProjectMemoryCourt())
            print(_json_dump(continuation))
            return code
        return 0

    if args.cmd == "run":
        has_file = args.file is not None
        has_source = args.source is not None
        durable_conditional = {
            "--state-dir": args.state_dir is not None,
            "--observe": args.observe is not None,
            "--run-id": args.run_id is not None,
            "--correlation-id": args.correlation_id is not None,
            "--input-file": args.input_file is not None,
            "--project-state": args.project_state is not None,
            "--memory-config": args.memory_config is not None,
            "--exam-mode": args.exam_mode is not None,
            "--exam-snapshot": args.exam_snapshot is not None,
            "--exam-trial": args.exam_trial is not None,
        }
        if not args.durable:
            forbidden = [flag for flag, present in durable_conditional.items() if present]
            if forbidden:
                ap.error(f"{', '.join(forbidden)} require --durable")
        if args.durable:
            if not has_file or has_source:
                result = _durable_invalid_input()
                _render_durable_result(result)
                return result.exit_code
            if (args.state_dir is None or (args.project_state is None) != (args.memory_config is None)
                    or (args.exam_mode is not None and args.project_state is None)):
                result = _durable_invalid_input()
                _render_durable_result(result)
                return result.exit_code
            if args.record:
                result = _durable_invalid_input()
                _render_durable_result(result)
                return result.exit_code
            if args.output:
                result = _durable_invalid_input()
                _render_durable_result(result)
                return result.exit_code
            if args.layer is not None:
                result = _durable_invalid_input()
                _render_durable_result(result)
                return result.exit_code
            return _handle_run(args)
        if has_file == has_source:
            ap.error("synapse run requires exactly one source origin: <file> or -c/--source")
        if has_source and args.record:
            ap.error("synapse run -c/--source cannot be combined with --record")
        if has_source and args.output:
            ap.error("synapse run -c/--source cannot be combined with --output")
        if has_source and args.layer is not None:
            ap.error("synapse run -c/--source cannot be combined with --layer")
        if has_file and args.record and not args.output:
            ap.error("synapse run --record requires --output <artifact_dir>")
        if has_file and not args.record and args.output:
            ap.error("synapse run --output requires --record")
        if has_file and not args.record and args.layer is not None:
            ap.error("synapse run --layer applies only with --record")
        return _handle_run(args)
    if args.cmd == "repl":
        result = run_runtime_repl(ReplRequest(), stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr)
        if result.status == "ERROR":
            # The session ended on a failed channel. What a closed stdout still holds is never written,
            # so the interpreter's final flush does not report the same failure again.
            try:
                sys.stdout.flush()
            except OSError:
                os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return result.exit_code
    if args.cmd == "replay":
        try:
            result = replay_mock_artifact(args.mock)
        except ReplayArtifactError as exc:
            print(f"ReplayArtifactError: {exc}", file=sys.stderr)
            return 8
        except ArtifactIntegrityError as exc:
            # The integrity exit code, as ``debug compare`` reports the same broken artifact.
            print(f"ArtifactIntegrityError: {exc}", file=sys.stderr)
            return 8
        except DeterministicReplayError as exc:
            print(f"DeterministicReplayError: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(result.to_dict(), sort_keys=True))
        return 0
    if args.cmd == "resume":
        # Without a suspension and a signal, resume recovers a cognitive run from its last crash point.
        if args.state_file is None or (args.suspension_id is None) != (args.signal_file is None):
            result = _durable_invalid_input()
            _render_durable_result(result)
            return result.exit_code
        return _handle_resume(args)
    if args.cmd == "debug":
        return run_debug_cli(args.debug_args)
    if args.cmd == "metrics":
        print(metrics_text())
        return 0
    if args.cmd == "memory":
        return _handle_memory(args, ap)
    if args.cmd == "project":
        if args.project_cmd == "recall":
            from .experiments.gold.source_ingestion import execute_source_recall
            code, result = execute_source_recall(state_root=Path(args.state_dir), input_path=Path(args.input))
            print(_json_dump(result))
            return code
        if args.project_cmd == "learn":
            from .experiments.gold.source_ingestion import execute_source_ingestion
            code, result = execute_source_ingestion(state_root=Path(args.state_dir), input_path=Path(args.input))
            print(_json_dump(result))
            return code
        if args.project_cmd in {"run", "resume"}:
            from .experiments.gold.runner_composition import execute_gold_project_run
            from .memory_consolidation.project_port import ProjectMemoryCourt

            code, result = execute_gold_project_run(
                run_root=Path(args.run_dir), court=ProjectMemoryCourt(),
                state_root=Path(args.state_dir) if args.project_cmd == "run" else None,
                declaration_path=Path(args.input) if args.project_cmd == "run" else None,
            )
            print(_json_dump(result))
            return code
        if args.project_cmd == "connect":
            return handle_project_connect(args)
        if args.project_cmd == "status":
            return handle_project_status(args)
        project.print_help()
        return 0
    if args.cmd == "change":
        if args.change_cmd == "apply":
            return handle_change_apply(args)
        change.print_help()
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
