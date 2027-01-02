"""Read-only local debugger commands. No fall-through to a live runner."""
import json
from pathlib import Path

from ..commands.binding import CommandRefused
from . import evidence, records

DEFAULT_LIMIT = 100


def register(sub, compare):
    compare.add_argument("--details", action="store_true", help="compare evidence dimensions separately")
    compare.add_argument("--step", type=int)
    compare.add_argument("--attempt")
    for side in ("left", "right"):
        compare.add_argument(f"--{side}-invocation")
        compare.add_argument(f"--{side}-path-record", type=Path)
    for name in ("inspect", "trace", "why"):
        cmd = sub.add_parser(name)
        cmd.add_argument("artifact", type=Path)
        cmd.add_argument("--invocation")
        cmd.add_argument("--attempt")
        cmd.add_argument("--step", type=int)
        cmd.add_argument("--gold", type=Path, help="link an owner invocation to its confirmed Gold export")
        cmd.add_argument("--path-record", type=Path)
        if name == "inspect":
            continue
        cmd.add_argument("--line", action="append", type=int)
        cmd.add_argument("--values", action="store_true", help="reveal bounded previews at selected lines")
        cmd.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
        cmd.add_argument("--start", type=int, default=0, help="first zero-based event index to display")
        cmd.add_argument("--stop", type=int, help="exclusive event index for the selected range")
        if name == "why":
            cmd.add_argument("--expected-output", action="store_true",
                             help="check the requested output profile of a retained invocation")
            cmd.add_argument("--call", type=int)
            cmd.add_argument("--column", type=int, help="Syn column from the trace, on the selected line")


def _load(path, invocation, step, record, attempt, gold=None):
    item = evidence.load(Path(path), invocation_id=invocation, step=step, attempt=attempt, gold=gold)
    if record:
        records.attach(item, record)
    return item


def _read(args):
    if args.debug_cmd == "compare":
        left = _load(args.left_artifact, args.left_invocation, args.step, args.left_path_record, args.attempt)
        right = _load(args.right_artifact, args.right_invocation, args.step, args.right_path_record, args.attempt)
        report = evidence.compare(left, right)
        if report["dimensions"]["path"] == "DIFFERENT":
            report["first_different_block"] = records.difference(left.facts["path"], right.facts["path"])
        return report, 7 if "DIFFERENT" in report["dimensions"].values() else 0
    output_query = getattr(args, "expected_output", False)
    if output_query and (not args.invocation or args.step is not None or args.path_record or args.line or args.values
                         or args.call is not None or args.column is not None or args.start or args.stop is not None
                         or args.limit != DEFAULT_LIMIT or args.attempt is not None):
        return {"error": "INVALID_SELECTION"}, 1
    item = _load(args.artifact, args.invocation, args.step, args.path_record, args.attempt, args.gold)
    if args.debug_cmd == "inspect":
        return item.card, 0
    if output_query:
        answer = evidence.expected_output(item)
        return {"record": item.card, "why": answer}, 8 if answer["state"] == "UNDETERMINED" else 0
    from .replay import isolated
    lines = args.line or []
    why = args.debug_cmd == "why"
    call = getattr(args, "call", None)
    column = getattr(args, "column", None)
    if (args.start < 0 or not 0 <= args.limit <= 1000 or len(lines) > 128 or any(line <= 0 for line in lines)
            or (args.stop is not None and args.stop <= args.start) or (column is not None and column <= 0)
            or (args.values and not lines) or (why and len(lines) != 1) or (call is not None and call < 0)):
        return {"error": "INVALID_SELECTION"}, 1
    result = isolated(item.artifact, lines=lines, values=args.values, limit=args.limit, start=args.start,
                      stop=args.stop, why=lines[0] if why else None, call=call, column=column)
    records.compare_reconstruction(item, result)
    code = 0 if result["status"] == "COMPLETED" else 8
    if result.get("path") == "DIFFERENT" or result.get("output") == "DIFFERENT":
        code = 7
    return {"record": item.card, "reconstruction": result}, code


def run(args, stdout, stderr):
    try:
        report, code = _read(args)
        print(json.dumps(report, allow_nan=False, sort_keys=True), file=stdout)
        return code
    except Exception as error:
        # Never pass parser messages, file paths, exception details or payloads through this API.
        missing = isinstance(error, OSError) or (
            isinstance(error, CommandRefused) and error.code == "OBJECT_UNAVAILABLE")
        print(json.dumps({"error": "UNAVAILABLE" if missing else "INVALID_EVIDENCE"}), file=stderr)
        return 8
