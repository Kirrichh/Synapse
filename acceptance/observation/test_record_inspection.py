"""Read-only inspection across schemas, missing acknowledgements and damaged evidence."""
import base64
import hashlib
import json
from types import MappingProxyType
import zlib

import pytest

from acceptance.agents.test_execution_retention_acceptance import ReferenceAdapter, execution, AgentExecutionError
from synapse.agents.codec import canonical_bytes, digest
from synapse.agents.retention import InvocationStore
from synapse.golden_replay import record_source
from synapse.observation.retained import attachments, extract


def test_unfamiliar_output_has_a_card_without_decoding_payload_or_dispatch(tmp_path, debug):
    agent = ReferenceAdapter()
    port, request, runtime = execution(tmp_path, (agent,))
    result = port.execute(request=request, runtime=runtime)
    root = port.evidence_root
    card = debug("inspect", root, "--invocation", request.invocation_id)
    assert card["state"] == "TERMINAL" and card["execution_status"] == "COMPLETED"
    assert card["profile"] == result.agent_profile_id and card["capabilities"] == ["bytes.measure"]
    assert card["authorization"]["effects"] == ["READ_ONLY"] and card["task_bytes"] == request.task_byte_length
    assert card["outputs"] == [{"schema": request.required_output_profile, "bytes": result.outputs[0].byte_length,
                                "sha256": result.outputs[0].sha256}]
    assert card["event_count"] == 0 and card["internal_execution"] == card["verification"] == "UNAVAILABLE"
    assert request.task_text not in json.dumps(card) and "payload" not in json.dumps(card)
    assert debug("trace", root, "--invocation", request.invocation_id, expected=8)["reconstruction"] == {
        "status": "NO_PROGRAM"}
    assert debug("inspect", root, "--invocation", "different", expected=8) == {"error": "UNAVAILABLE"}
    assert agent.calls == 1
    with InvocationStore(root).connect() as db:
        db.execute("UPDATE artifacts SET payload=? WHERE sha256=?", (b"secret", result.outputs[0].sha256))
        db.commit()
    assert debug("inspect", root, "--invocation", request.invocation_id, expected=8) == {"error": "INVALID_EVIDENCE"}


def test_unknown_is_read_without_recovery_or_a_false_stop(tmp_path, debug):
    agent = ReferenceAdapter(interrupted=True)
    port, request, runtime = execution(tmp_path, (agent,))
    with pytest.raises(AgentExecutionError):
        port.execute(request=request, runtime=runtime)
    store = InvocationStore(port.evidence_root)
    store.event(request.invocation_id, {"kind": "REMOTE_SEND_INTENT", "detail": "private"})
    store.cancel(request.invocation_id)
    item = debug("inspect", port.evidence_root, "--invocation", request.invocation_id)
    assert item["state"] == "EXECUTION_STATE_UNKNOWN" and item["cancel_requested"]
    assert item["events"][0]["kind"] == "REMOTE_SEND_INTENT" and item["integrity"] == "NO_TERMINAL_RECORD"
    assert "private" not in json.dumps(item)
    assert item["finished_at"] is None and "execution_status" not in item and agent.calls == 1
    absent = tmp_path / "missing"
    assert debug("inspect", absent, "--invocation", "unknown", expected=8)["error"] == "UNAVAILABLE"
    assert not absent.exists()


def test_event_injection_is_not_accepted_as_owner_evidence(tmp_path, debug):
    agent = ReferenceAdapter()
    port, request, runtime = execution(tmp_path, (agent,))
    port.execute(request=request, runtime=runtime)
    InvocationStore(port.evidence_root).event(request.invocation_id, {"kind": "PROCESS_STARTED"})
    assert debug("inspect", port.evidence_root, "--invocation", request.invocation_id,
                 expected=8)["error"] == "INVALID_EVIDENCE"


def test_empty_logs_do_not_imply_identical_outputs(tmp_path, durable, debug):
    left, right = durable("print(1)\n", "a"), durable("print(999)\n", "b")
    d = debug("compare", left, right, "--details", expected=7)["dimensions"]
    assert d["events"] == "MATCH" and d["output"] == d["program"] == "DIFFERENT"
    assert d["path"] == d["build"] == "UNAVAILABLE" and d["verdict"] == "NOT_APPLICABLE"
    a, b = tmp_path / "one", tmp_path / "two"
    record_source("print(1)\n", a, source_path="one.syn")
    record_source("print(999)\n", b, source_path="two.syn")
    assert debug("compare", a, b)["equal"] is True
    dimensions = debug("compare", a, b, "--details", expected=7)["dimensions"]
    assert dimensions["events"] == "MATCH" and dimensions["program"] == "DIFFERENT"
    assert dimensions["output"] == dimensions["path"] == "UNAVAILABLE"


def _wrapped(payload, name):
    return {"payload": payload, name: {"sha256": digest(payload), "byte_length": len(canonical_bytes(payload))}}


def test_old_packed_step_is_bound_to_attempt_and_untrusted_by_default(tmp_path, durable, debug):
    raw = durable('print("private-value")\n').read_bytes()
    item = {"schema": "syn-agent.retained-durable/v1", "codec": "zlib+base64url", "byte_length": len(raw),
            "payload": base64.urlsafe_b64encode(zlib.compress(raw)).decode(), "sha256": hashlib.sha256(raw).hexdigest(),
            "history_hash": "", "source_hash": json.loads(raw)["source"]["hash"]}
    diag = {"unrecognized_name": {"schema": "syn-agent.execution/v3", "transitions": [{"durable": item}]}}
    assert attachments(MappingProxyType(diag)) == [item]
    row = {"payload": {"gold_run_id": "pair", "attempt_id": "one", "oracle_invoked": False,
                       "materialization_diagnostics": {"worker_diagnostics": diag}}}
    ref = {"byte_length": len(canonical_bytes(row)), "sha256": digest(row)}
    verification = {"run_id": "pair", "attempt_id": "one",
                    "c1": {"c1_result_ref": ref, "c1_status": "GOLD_NO_CANDIDATE"}}
    payload = {"verification": _wrapped(verification, "verification_ref")}
    terminal = {"result": {"gold_run_id": "pair", "structured_outcome": {"payload": {"attempt_outcomes": [
        {"outcome": _wrapped(payload, "outcome_ref")}]}}}, "outcome_status": "NO_CANDIDATE"}
    (tmp_path / "terminal.json").write_bytes(canonical_bytes(terminal))
    (tmp_path / "run").mkdir()
    ledger = tmp_path / "run" / "gold_attempts.jsonl"
    ledger.write_bytes(canonical_bytes(row) + b"\n")
    card = debug("inspect", tmp_path, "--step", 0, "--attempt", "one")
    assert card["syn"]["origin"] == "AGENT_SUPPLIED_ARTIFACT" and card["syn"]["status"] == "COMPLETED"
    assert card["verification"] == "GOLD_NO_CANDIDATE" and "private-value" not in json.dumps(card)
    assert not card["oracle_invoked"]
    assert debug("inspect", tmp_path, "--attempt", "two", expected=8)["error"] == "INVALID_EVIDENCE"
    ledger.write_bytes(ledger.read_bytes() * 2)
    assert debug("inspect", tmp_path, "--step", 0, expected=8)["error"] == "INVALID_EVIDENCE"
    for patch in ({"sha256": "0"*64}, {"history_hash": "wrong"}, {"byte_length": 1},
                  {"payload": base64.urlsafe_b64encode(zlib.compress(raw) + b"extra").decode()}):
        with pytest.raises(ValueError):
            extract({**item, **patch})


def test_explicit_gold_join_requires_worker_delivery_identity_not_just_an_attempt(tmp_path, debug):
    agent = ReferenceAdapter()
    port, request, runtime = execution(tmp_path, (agent,))
    port.execute(request=request, runtime=runtime)
    gold = tmp_path / "export"
    directory = gold / "run/run-records/attempt-progress"
    directory.mkdir(parents=True)
    row = {"payload": {"gold_run_id": "trial", "attempt_id": request.attempt_id, "oracle_invoked": False,
                       "materialization_diagnostics": {"worker_diagnostics": {}}}}
    (gold / "run/gold_attempts.jsonl").write_bytes(canonical_bytes(row) + b"\n")
    c1 = {"c1_result_ref": {"byte_length": len(canonical_bytes(row)), "sha256": digest(row)},
          "c1_status": "GOLD_NO_CANDIDATE"}

    def publish(invocation):
        delivery = {"schema_version": "synapse.stage4.gold.runner.completed-worker-delivery/v2",
                    "invocation": {"invocation_id": invocation, "attempt_id": request.attempt_id,
                                   "context_id": request.context_id, "envelope_sha256": request.envelope_sha256,
                                   "payload_sha256": request.task_sha256, "payload_byte_length": request.task_byte_length,
                                   "information_sha256": None, "information_byte_length": None},
                    "worker_result": {"diagnostics": {}}}
        raw = canonical_bytes(delivery)
        ref = {"schema_id": delivery["schema_version"], "sha256": digest(delivery), "byte_length": len(raw)}
        data = {"payload_ref": ref, "phase": "WORKER_COMPLETED", "attempt_id": {"value": request.attempt_id},
                "payload_base64url": base64.urlsafe_b64encode(raw).decode(), "gold_run_id": "trial",
                "context_sha256": "1"*64}
        (directory / "attempt.worker_completed.trial.json").write_bytes(canonical_bytes({
            "payload": data, "record_sha256": digest(data)}))
        verification = {"run_id": "trial", "attempt_id": request.attempt_id, "context_sha256": "1"*64,
                        "c1": c1, "worker_result_ref": ref}
        outcome = _wrapped({"verification": _wrapped(verification, "verification_ref")}, "outcome_ref")
        terminal = {"result": {"gold_run_id": "trial", "structured_outcome": {
            "payload": {"attempt_outcomes": [{"outcome": outcome}]}}}, "outcome_status": "NO_CANDIDATE"}
        (gold / "terminal.json").write_bytes(canonical_bytes(terminal))

    args = ("inspect", port.evidence_root, "--invocation", request.invocation_id, "--gold", gold)
    publish("another")
    assert debug(*args, expected=8) == {"error": "INVALID_EVIDENCE"}
    publish(request.invocation_id)
    card = debug(*args)
    assert card["execution_status"] == "COMPLETED" and card["verification"] == "GOLD_NO_CANDIDATE"
    assert card["gold"]["worker_evidence"] and agent.calls == 1
