"""Reproduce observation mutations in disposable copies. Every selected test must pass first."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
# Source fragment replacements are confined to the copied package. The test target is an observable behavior.
CASES = (
    ("observation/evidence", 'canonical_bytes(record) == row[2]', 'True', 'snapshot_rejects'),
    ("observation/causes", 'self.extra -= 1', 'pass', 'repeated_calls_share'),
    ("observation/causes", 'self.simulation[key] in (None, self.simulation[id(self.target)])',
     'True', 'simulated_return'),
    ("observation/evidence", 'binding, record = store.restore(invocation_id)',
     'store.restore(invocation_id); binding, record = store.restore(invocation_id)', 'snapshot_reuses'),
    ("observation/evidence", 'if output["schema"] == schema', 'if False', 'output_question'),
    ("observation/evidence", 'if card["state"] != "TERMINAL":', 'if False:', 'pending_and_unrecognized'),
    ("observation/evidence", 'any(failure == code.value for code in AgentFailureCode)', 'True', 'unrecognized_diagnostics'),
    ("observation/evidence", 'origin": "RESULT_DIAGNOSTICS"', 'origin": "INVOCATION_OWNER"', 'failure_code_is'),
    ("observation/evidence", '"internal_cause": "UNAVAILABLE"', '"internal_cause": "REFUSED"', 'output_question'),
    ("observation/commands", 'or args.path_record or args.line or args.values', 'or args.path_record or args.values',
     'output_question'),
    ("observation/commands", 'args.stop <= args.start', 'args.stop < args.start', 'column_and_range'),
    ("observation/commands", 'column <= 0', 'column < 0', 'column_and_range'),
    ("observation/replay", 'LineQuery(tree, why, call, column)', 'LineQuery(tree, why, call)', 'column_and_range'),
    ("observation/path", 'selected or self.why is not None', 'selected', 'iteration_decisions'),
    ("observation/path", 'index < self.stop', 'index <= self.stop', 'iteration_decisions'),
    ("observation/causes", 'visited is None', 'True', 'repeated_inner_loop'),
    ("observation/causes", 'reason = "LOOP_NOT_ENTERED"', 'reason = "EXECUTED"', 'empty_loop'),
    ("observation/causes", 'frame["resolved"] = False', 'pass', 'iteration_decisions'),
    ("observation/causes", 'reason = kind.upper()', 'reason = "EXECUTED"', 'mailbox_outcome'),
    ("observation/causes", 'if not in_range:', 'if False:', 'range_reaches'),
    ("observation/causes", 'self.outside += 1', 'self.outside += 0', 'range_reaches'),
    ("observation/causes", 'len(frame["decisions"]) < MAX_DECISIONS', 'True', 'bounded_decisions'),
    ("observation/causes", 'expected == "transaction_start"', 'False', 'replay_gap_keeps'),
    ("observation/bindings", 'self.writes.clear()', 'pass', 'replay_gap_keeps'),
    ("observation/bindings", 'if ref in sources', 'if True', 'selecting_a_range'),
    ("observation/bindings", 'if entry is not None and entry[0] is obj:', 'if False:', 'false_condition_reaches'),
    ("observation/bindings", 'self.current.reads[id(caller)] = (returned,)', 'pass', 'call_arguments'),
    ("observation/bindings", 'for part in _walk(argument)', 'for part in _walk(site.args)', 'call_arguments'),
    ("observation/bindings", 'len(self.links) > MAX_LINKS', 'False', 'lost_links'),
    ("observation/bindings", 'len(ancestors) == MAX_ANCESTORS', 'False', 'lost_links'),
    ("observation/bindings", 'len(sites) > MAX_INPUTS', 'False', 'lost_links'),
    ("observation/bindings", 'len(self.fields) > MAX_FIELDS', 'False', 'evicted_member'),
    ("interpreter", 'self.observation.why.bindings.member_read(node, obj)', 'pass', 'false_condition_reaches'),
    ("interpreter", 'self.observation.emit("iteration", node, env=loop_env)',
     'self.observation.emit("iteration", node, env=env)', 'iteration_decisions'),
    ("observation/evidence", 'item.output_schema', 'item.sha256', 'unfamiliar_output'),
    ("observation/evidence", 'if not terminal:', 'if False:', 'unknown_is_read'),
    ("observation/evidence", 'check(identity.hex() in refs)', 'check(True)', 'event_injection'),
    ("observation/evidence", 'output=value["output_state"]["digest"]', 'output=len(history)', 'empty_logs'),
    ("observation/retained", 'and sha(raw) == item["sha256"]', '', 'old_packed'),
    ("observation/retained", 'check(len(rows) == 1)', 'check(len(rows) >= 1)', 'old_packed'),
    ("observation/retained", '(inv["invocation_id"], inv["context_id"]',
     '(owner.card["invocation_id"], inv["context_id"]', 'explicit_gold_join'),
    ("observation/path", 'and lines else 0', 'or True else 0', 'multiple_calls'),
    ("observation/path", 'index >= self.start', 'True', 'selected_page'),
    ("observation/path", 'event.get("prompt_hash") != prompt_hash', 'False', 'model_requires'),
    ("observation/path", 'if self.total > capacity else None', 'if False else None', 'overflow_is_visible'),
    ("observation/path", 'self.why.propagate_exception(self.frames[-1], node)', 'pass', 'exception_origin'),
    ("observation/path", 'self.emit("replay_boundary", node)', 'self.emit("exception", node)', 'unwind_at'),
    ("observation/causes", 'self.exception_site = _site(event)', 'self.exception_site = None', 'exception_origin'),
    ("observation/causes", 'frame.get("exception", {}).get("index") == self.exception_site["index"]',
     'False', 'exception_origin'),
    ("observation/causes", 'reason = "EARLY_RETURN"', 'reason = "EXECUTED"', 'multiple_calls'),
    ("observation/causes", 'self.call is None or self.call == call', 'True', 'multiple_calls'),
    ("observation/replay", 'if artifact.get("memory") is not None:', 'if False:', 'session_and_missing'),
    ("observation/replay", 'matches = actual == artifact["output_state"]', 'matches = False', 'multiple_calls'),
    ("observation/records", 'envelope["checksum"] == sha(canonical_bytes(data))', 'True', 'missing_changed'),
    ("observation/records", 'and not summary["gaps"]', '', 'missing_changed'),
    ("observation/records", 'same = evidence.facts["build"] == build_id()', 'same = True', 'missing_changed'),
    ("observation/records", 'os.O_EXCL', 'os.O_TRUNC', 'cli_sidecar'),
    ("observation/commands", 'args.values and not lines', 'False', 'cli_runs_out'),
    ("interpreter", 'observer.enter(fn_def, site, func_env)', 'observer.enter(fn_def, None, func_env)', 'selected_page'),
    ("interpreter", 'taken=condition)', 'taken=not condition)', 'multiple_calls'),
    ("interpreter", 'taken=taken)', 'taken=not taken)', 'async_top_level'),
    ("interpreter", 'self.observation.gap(node)', 'pass', 'dream_transaction'),
    ("interpreter", 'self.observation.emit("rollback", node)', 'pass', 'dream_transaction'),
    ("interpreter", 'self.observation.emit("member_write", node, value, env=env, receiver=obj)', 'pass', 'loop_visits'),
    ("interpreter", 'self.observation.emit("await_attempt", node)', 'pass', 'actor_send'),
    ("runtime/dataflow", 'self.observer.emit("parallel_task", node, attempt=attempt)', 'pass', 'parallel_nodes'),
    ("runtime/replay_engine", 'if recorded_only and "result" not in event:', 'if False:', 'clock_history'),
    ("runtime/replay_engine", 'if recorded_only:\n            from ..observation.path', 'if False:\n            from ..observation.path', 'clock_history'),
    ("interpreter", 'self.observation.emit("receive_timeout", node)', 'pass', 'mailbox_evidence'),
    ("interpreter", 'self.observation.emit("message_received", node)', 'pass', 'mailbox_evidence'),
    ("interpreter", 'self.observation.emit("suspend_attempt", node)', 'pass', 'signal_from'),
    ("observation/path", "value[:16]", "value[:20]", "immutable_bounded"),
    ("application", 'interpreter.observation = request.observation', 'interpreter.observation = None', 'sync_and_async'),
    ("cli", 'records.write(args.observe,', 'records.write(args.observe.with_suffix(".other"),', 'cli_sidecar'),
)


def run(directory):
    shutil.copytree(ROOT / "synapse", directory / "synapse",
                    ignore=shutil.ignore_patterns("ui", "__pycache__", "*.pyc"))
    shutil.copytree(ROOT / "acceptance" / "observation", directory / "suite")
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(map(str, (directory, ROOT))),
               PYTHONDONTWRITEBYTECODE="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", SYNAPSE_LLM_PROVIDER="mock")

    def test(target):
        return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=short",
                               "suite", "-k", target], cwd=directory, env=env, capture_output=True, timeout=100)

    baseline = test("test")
    if baseline.returncode:
        raise RuntimeError(baseline.stdout.decode()[-1500:])
    for name, old, new, target in CASES:
        path = directory / "synapse" / (name + ".py")
        original = path.read_text(encoding="utf-8")
        if old not in original or old == new:
            raise RuntimeError(f"mutation drift in {name}: {old!r}")
        mutated = original.replace(old, new)
        compile(mutated, name, "exec")
        path.write_text(mutated, encoding="utf-8")
        try:
            result = test(target)
            if result.returncode != 1 or b"FAILED suite/" not in result.stdout or b"ERROR " in result.stdout:
                raise RuntimeError(f"review mutation {name} {old!r}: {result.stdout.decode()[-1200:]}")
            print("REJECTED", name, repr(old), target, flush=True)
        finally:
            path.write_text(original, encoding="utf-8")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as working:
        run(Path(working))
