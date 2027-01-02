"""A second execution must explain decisions without consulting a live environment."""
import io
import json
import sys

import pytest

from synapse import application
from synapse.observation.evidence import load
from synapse.observation.path import ExecutionPath, MissingRecord
from synapse.observation.replay import reconstruct

ROUTE = """fn route(n) {
    let v = n + 1
    if v > 1 {
        return v
    }
    return -1
}
let first = route(3)
let second = route(0)
print(first)
"""


def test_multiple_calls_distinguish_early_return_from_other_branch_and_actual_binding(durable):
    artifact = load(durable(ROUTE)).artifact
    r = reconstruct(artifact, why=6)
    assert r["status"] == "COMPLETED" and r["output"] == "MATCH" and r["path"] == "UNAVAILABLE"
    assert all("value" not in event for event in r["events"])
    assert [item["kind"] for item in r["events"][:5]] == ["call", "let", "branch", "return", "leave"]
    skipped, visited = r["why"]["calls"]
    assert visited["reason"] == "EXECUTED" and skipped["reason"] == "EARLY_RETURN"
    witness = skipped["witness"]
    assert witness["line"] == 4 and witness["guards"][0]["taken"] and witness["guards"][0]["line"] == 3
    assert witness["binding_writes"][0]["line"] == 2
    blocked, = reconstruct(artifact, why=4, call=2)["why"]["calls"]
    assert blocked["reason"] == "OTHER_BRANCH" and blocked["witness"]["taken"] is False
    assert reconstruct(artifact, why=4, call=42)["why"]["state"] == "CALL_NOT_OBSERVED"
    assert reconstruct(artifact, why=7)["why"]["state"] == "NO_STATEMENT"


@pytest.mark.skipif(sys.platform != "linux", reason="requires the constrained Linux replay worker")
def test_cli_runs_out_of_process_and_never_promotes_a_reconstruction(durable, debug):
    path = durable(ROUTE)
    original = path.read_bytes()
    item = debug("why", path, "--line", 6, "--call", 1)["reconstruction"]
    assert item["why"]["calls"][0]["reason"] == "EARLY_RETURN"
    assert item["path"] == "UNAVAILABLE" and item["origin"] == "RECONSTRUCTED"
    assert debug("trace", path, "--values", expected=1)["error"] == "INVALID_SELECTION"
    selected = debug("trace", path, "--values", "--line", 2, "--limit", 1)["reconstruction"]
    assert selected["events"][0]["value"] == 4 and selected["omitted_from_selection"] == 1
    assert path.read_bytes() == original
    path.write_bytes(original.replace(b'route', b'other'))
    assert debug("trace", path, expected=8) == {"error": "INVALID_EVIDENCE"}


def test_sync_and_async_observers_are_local_and_passive(durable):
    observer = ExecutionPath(limit=100)
    engine = application.Interpreter()
    engine.observation = observer
    engine.interpret(application.compile_to_ast(ROUTE))
    attached = ExecutionPath(limit=100)
    a = load(durable(ROUTE, "observed", observer=attached)).artifact
    b = load(durable(ROUTE, "plain")).artifact
    assert attached.fingerprint() == observer.fingerprint()
    assert a["replay_state"] == b["replay_state"] and a["output_state"] == b["output_state"]
    assert attached.counts["branch"] == attached.counts["call"] == 2
    assert application.Interpreter().observation is None


def test_loop_visits_have_independent_snapshots(durable):
    program = """fn adjust(n) {
    let obj = {"n": 0}
    for i in range(n) {
        obj.n = i
    }
    while obj.n < 4 {
        obj.n = obj.n + 1
    }
    return obj.n
}
print(adjust(3))
"""
    result = reconstruct(load(durable(program)).artifact, lines=[4, 7], values=True)
    writes = [e for e in result["events"] if e["kind"] == "member_write"]
    assert [e["value"] for e in writes] == [0, 1, 2, 3, 4]
    assert [e["visit"] for e in writes] == [1, 2, 3, 1, 2]
    assert result["counts"]["iteration"] == 5 and result["counts"]["loop_end"] == 2


def test_clock_history_required_and_live_builtin_is_never_called(durable, monkeypatch):
    file = durable("print(time())\nprint(random())\nprint(uuid())\n")
    artifact = load(file).artifact
    from synapse.interpreter import BUILTINS
    for name in ("time", "random", "uuid"):
        monkeypatch.setitem(BUILTINS, name, lambda: pytest.fail("live effect reached"))
    assert reconstruct(artifact)["status"] == "COMPLETED"
    history = artifact["replay_state"]["execution_history"]
    history[-1].pop("result")
    assert reconstruct(artifact)["status"] == "MISSING_RECORD"
    history.pop()
    result = reconstruct(artifact)
    assert result["status"] == "MISSING_RECORD" and result["counts"]["expression"] == 2
    assert result["output"] == "UNAVAILABLE"
    history.clear()
    assert reconstruct(artifact)["status"] == "MISSING_RECORD"


def test_model_requires_recorded_matching_request_and_never_uses_a_backend(durable, monkeypatch):
    path = durable('let p = prompt "private prompt"\nlet answer = llm(p)\nprint(answer)\n', status=20)
    pending = load(path).artifact
    assert reconstruct(pending)["status"] == "MISSING_RECORD"
    request = application.DurableResumeRequest(path, pending["active_suspension"]["suspension_id"],
                                               signal_from_stdin=True)
    assert application.execute_durable_resume(request, stdin=io.StringIO('"private answer"')).exit_code == 0
    artifact = load(path).artifact
    monkeypatch.setattr("synapse.interpreter.LLMBackend", lambda **kw: pytest.fail("provider loaded"))
    result = reconstruct(artifact)
    assert result["status"] == "COMPLETED" and result["counts"]["model_request"] == 1
    assert "private" not in json.dumps(result)
    event = next(e for e in artifact["replay_state"]["execution_history"] if e["type"] == "llm_call")
    event["prompt_hash"] = "0"*64
    assert reconstruct(artifact)["status"] == "MISSING_RECORD"


def test_session_and_missing_suspension_never_fall_through(durable):
    a = load(durable('print(1)\n')).artifact
    a["memory"] = {"untrusted": "private"}
    assert reconstruct(a) == {"status": "MEMORY_BOUND"}
    engine = application.Interpreter()
    engine.observation = ExecutionPath(offline=True)
    with pytest.raises(MissingRecord):
        _ = engine.llm_backend


def test_dream_transaction_gap_and_rollback_are_distinct(durable):
    dream = load(durable('dream {\n  scenario "a trial"\n  return 3\n}\nprint(7)\n', "dream")).artifact
    reconstructed = reconstruct(dream)
    assert reconstructed["status"] == "COMPLETED"
    assert reconstructed["counts"]["dream_start"] == reconstructed["counts"]["dream_completed"] == 1
    tx = 'let x = 1\nintegrate x {\n    x = 2\n} on fail rollback\nprint(x)\n'
    observer = ExecutionPath(limit=50)
    artifact = load(durable(tx, "committed", observer=observer)).artifact
    assert observer.counts["transaction_commit"] == 1
    assert next(e for e in observer.events if e["kind"] == "assign")["scope"] == "ATTEMPT"
    result = reconstruct(artifact, why=3)
    assert result["status"] == "COMPLETED" and result["gaps"] == 1 and "assign" not in result["counts"]
    assert result["why"]["coverage"] == "PARTIAL" and result["counts"]["skipped_body"] == 1
    engine = application.Interpreter()
    engine.integrate_i2_skeleton_enabled = True
    engine.observation = ExecutionPath(limit=50)
    with pytest.raises(Exception):
        engine.interpret(application.compile_to_ast(tx.replace("x = 2", 'x = 2\n    assert false, "private"')))
    counts = engine.observation.counts
    assert counts["exception"] == counts["rollback"] == counts["transaction_failed"] == 1
    assert counts["transaction_commit"] == 0 and engine.global_env.get("x") == 1
    assert "private" not in json.dumps(engine.observation.report())


def test_parallel_nodes_are_recorded_in_execution_order(durable):
    program = """parallel shape {
    node seed = {"n": 2}
    node result = seed.n + 1
    commit result
}
print(shape.value)
"""
    observer = ExecutionPath(limit=20)
    artifact = load(durable(program, observer=observer)).artifact
    assert [v["kind"] for v in observer.events[:4]] == ["parallel_task", "parallel_result"] * 2
    assert reconstruct(artifact)["status"] == "COMPLETED"


def test_actor_send_and_wait_mark_attempts_and_stop_at_suspension(durable):
    source = ('agent A { model "mock" }\nlet worker = spawn A()\n'
              'worker => process()\nlet result = await worker.process()\n')
    path = durable(source, status=20)
    artifact = load(path).artifact
    result = reconstruct(artifact)
    assert result["status"] == "SUSPENDED" and result["output"] == "UNAVAILABLE"
    assert result["counts"]["spawn_attempt"] == result["counts"]["send_attempt"] == result["counts"]["await_attempt"] == 1
    assert [item["type"] for item in load(path).card["syn"]["occurrences"]] == ["actor_spawned", "message_sent"]


def test_recorded_events_are_distinct_from_an_opaque_call_and_unrecorded_effects_stop(durable):
    a = load(durable('print(1)\n')).artifact
    a["source"]["content"] = 'tool("opaque", {})\n'
    assert reconstruct(a) == {"status": "EXTERNAL_SESSION_REQUIRED"}
    engine = application.Interpreter()
    engine.observation = ExecutionPath(offline=True)
    touched = []
    with pytest.raises(MissingRecord):
        engine.call_value(lambda: touched.append("host"), [], engine.global_env)
    assert not touched
    engine.interpret(application.compile_to_ast(
        'agent Worker { model "mock" }\nsend Worker.process("value")\nlet self = Worker\n'
        'receive {\n sender => msg {\n print(msg.method)\n }\n}\n'))
    assert engine.observation.counts["send_attempt"] == engine.observation.counts["receive_attempt"] == 1


def test_selected_page_has_stable_indices_and_visit_numbers(durable):
    a = load(durable(ROUTE)).artifact
    report = reconstruct(a, lines=(2,), start=4, values=True)
    assert len(report["events"]) == 1 and report["events"][0]["visit"] == 2
    assert report["events"][0]["value"] == 1 and report["events"][0]["index"] >= 4
    first = reconstruct(a)["events"][0]
    assert first["line"] == 1 and first["caller_line"] == 8 and first["parent"] == 0


def test_async_top_level_records_the_branch_taken_and_its_input(durable):
    artifact = load(durable('let n = 2\nif n > 1 {\n    print(n)\n}\n')).artifact
    outcome = reconstruct(artifact, why=2)
    witness = outcome["why"]["calls"][0]["witness"]
    assert witness["kind"] == "branch" and witness["taken"] is True
    assert witness["binding_writes"][0]["line"] == 1
    assert outcome["counts"]["expression"] == 1


def test_replay_never_imports_a_signal_from_the_current_process(durable):
    pending = load(durable('let approved = suspend await_approval("test")\nprint(approved)\n', status=20)).artifact
    r = reconstruct(pending)
    assert r["status"] == "SUSPENDED" and r["counts"]["suspend_attempt"] == 1
    assert r["output"] == "UNAVAILABLE" and "expression" not in r["counts"]


def test_immutable_bounded_previews_and_line_selection(durable):
    source = 'let obj = {"n": 0}\nobj.n = 3\nlet data = [1] * 100\nprint(obj.n)\n'
    a = load(durable(source)).artifact
    result = reconstruct(a, lines=(1, 3), values=True)
    first, third = [e for e in result["events"] if e["kind"] == "let"]
    assert first["value"] == {"n": 0} and third["value"]["size"] == 100
    assert len(third["value"]["sample"]) == 16
    assert all(e["line"] in {1, 3} for e in result["events"])


def test_failed_original_never_gets_a_complete_replay_claim(durable):
    pending = load(durable('let value = 5\nprint(value)\n')).artifact
    pending["status"] = "ERROR"
    result = reconstruct(pending)
    assert result["status"] == "DIVERGED" and result["path"] == "UNAVAILABLE"


@pytest.mark.parametrize("timeout", [True, False])
def test_mailbox_evidence_requires_a_recorded_resolution(durable, timeout):
    source = ('agent Inbox { model "mock" }\nlet self = Inbox\n'
              'receive timeout 10 { sender => msg { print(sender) } } else { print("expired") }\n')
    path = durable(source, status=20)
    initial = load(path).artifact
    assert reconstruct(initial)["status"] == "SUSPENDED"
    signal = ({"kind": "mailbox_timeout", "actor": "Inbox", "timeout": True} if timeout else
              {"kind": "mailbox_message", "actor": "Inbox", "message_id": "id-1",
               "message": {"sender": "Caller", "receiver": "Inbox", "method": "test", "args": [7]}})
    request = application.DurableResumeRequest(path, initial["active_suspension"]["suspension_id"],
                                               signal_from_stdin=True)
    assert application.execute_durable_resume(request, stdin=io.StringIO(json.dumps(signal))).exit_code == 0
    before = path.read_bytes()
    outcome = reconstruct(load(path).artifact)
    assert outcome["status"] == "COMPLETED" and outcome["output"] == "MATCH"
    assert outcome["counts"]["receive_timeout" if timeout else "message_received"] == 1
    assert path.read_bytes() == before


def test_exception_origin_survives_nested_callers_without_duplicate_faults(durable):
    program = """fn broken() {
    assert false, "private failure detail"
    print(1)
}
fn middle() {
    broken()
    print(2)
}
fn caller(run) {
    if run {
        middle()
    }
    print(3)
}
caller(false)
caller(true)
print(4)
"""
    artifact = load(durable(program, status=1)).artifact
    original = reconstruct(artifact)
    fault, = [e for e in original["events"] if e["kind"] == "exception"]
    assert (fault["call"], fault["line"]) == (4, 2)
    for target, call, site in [(3, 4, None), (7, 3, 6), (13, 2, 11), (17, 0, 16)]:
        result = reconstruct(artifact, why=target, call=call, lines=[target], limit=0)
        assert result["status"] == "STOPPED" and result["why"]["coverage"] == "PARTIAL"
        answer, = result["why"]["calls"]
        assert answer["reason"] == "EXCEPTION" and answer["call"] == call
        witness = answer["witness"]
        assert (witness["call"], witness["line"], witness["index"]) == (4, 2, fault["index"])
        if site is None:
            assert "propagated_at" not in witness
        else:
            assert witness["propagated_at"]["line"] == site and witness["propagated_at"]["call"] == call
        assert result["fingerprint"] == original["fingerprint"] and result["counts"]["exception"] == 1
        assert "private failure detail" not in json.dumps(result)
    earlier, failed = reconstruct(artifact, why=13)["why"]["calls"]
    assert earlier["reason"] == "EXECUTED" and earlier["call"] == 1
    assert failed["witness"]["propagated_at"]["guards"][0]["line"] == 10


def test_unwind_at_a_missing_effect_is_a_replay_boundary(durable):
    source = "fn read_clock() {\n    return time()\n}\nread_clock()\nprint(7)\n"
    artifact = load(durable(source)).artifact
    artifact["replay_state"]["execution_history"].clear()
    result = reconstruct(artifact, why=5)
    assert result["status"] == "MISSING_RECORD" and result["counts"]["replay_boundary"] == 1
    assert "exception" not in result["counts"]
    assert result["why"]["calls"] == [{"call": 0, "reason": "UNDETERMINED"}]
