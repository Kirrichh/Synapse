"""Read-only local debugger commands. No fall-through to a live runner."""
import json
from pathlib import Path

from ..commands.binding import CommandRefused
from . import evidence, records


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
        cmd.add_argument("--line", action="append", type=int, required=name == "why")
        cmd.add_argument("--values", action="store_true", help="reveal bounded previews at selected lines")
        cmd.add_argument("--limit", type=int, default=100)
        cmd.add_argument("--start", type=int, default=0, help="first zero-based event index to display")
        if name == "why":
            cmd.add_argument("--call", type=int)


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
    item = _load(args.artifact, args.invocation, args.step, args.path_record, args.attempt, args.gold)
    if args.debug_cmd == "inspect":
        return item.card, 0
    from .replay import isolated
    lines = args.line or []
    why = args.debug_cmd == "why"
    call = getattr(args, "call", None)
    if (args.start < 0 or not 0 <= args.limit <= 1000 or len(lines) > 128 or any(line <= 0 for line in lines)
            or (args.values and not lines) or (why and len(lines) != 1) or (call is not None and call < 0)):
        return {"error": "INVALID_SELECTION"}, 1
    result = isolated(item.artifact, lines=lines, values=args.values, limit=args.limit, start=args.start,
                      why=lines[0] if why else None, call=call)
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
