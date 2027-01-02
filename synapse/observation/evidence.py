"""Bounded projections of existing records. No agent or output semantics here."""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
from pathlib import Path
import re

from .. import application
from ..agents.codec import canonical_bytes, decode_json
from ..agents.invocation_observation import _observed_item
from ..agents.policy import AgentFailureCode
from ..agents.retention import InvocationStore

_INVOCATION_EVENTS = frozenset({"PROCESS_STARTED", "PROCESS_FINISHED", "REMOTE_SEND_INTENT", "REMOTE_TASK",
                                "REMOTE_CANCEL_REQUESTED", "REMOTE_INTERRUPTED", "ADAPTER_FAILURE"})

MAX_DOCUMENT = 16 * 1024 * 1024
MAX_EVENTS = 512


def check(condition):
    if not condition:
        raise ValueError("invalid evidence")


def read_bytes(path: Path, limit=MAX_DOCUMENT):
    check(not path.is_symlink())
    if not path.is_file():
        raise FileNotFoundError()
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    check(len(raw) <= limit)
    return raw


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def label(value):
    """Only protocol identifiers belong in the default view."""
    return value if type(value) is str and re.fullmatch(r"[a-zA-Z0-9._:/@+-]{1,192}", value) else None


@dataclass
class Evidence:
    card: dict
    facts: dict = field(default_factory=dict)
    artifact: dict | None = None
    attachments: list = field(default_factory=list)

    def attach(self, raw: bytes, *, filename=None):
        value = application._json_loads_strict_artifact(raw.decode("utf-8"))
        check(type(value) is dict)
        application._validate_artifact(value, Path(filename or (value["run_id"] + ".json")))
        history = value["replay_state"]["execution_history"]
        self.artifact = value
        if self.card["kind"] == "invocation":
            # A selected Syn step has its own inputs and output, distinct from the invocation envelope.
            for key in ("inputs", "environment", "events", "output", "execution_status"):
                self.facts["invocation_" + key] = self.facts.pop(key)
        self.facts.update(program=value["source"]["hash"], inputs=value["initial_bindings"]["hash"],
                          environment=value["versions"], events=sha(canonical_bytes(history)),
                          output=value["output_state"]["digest"], execution_status=value["status"])
        self.card["syn"] = {
            "origin": "LOCAL_ARTIFACT" if filename else "AGENT_SUPPLIED_ARTIFACT",
            "integrity": "CHECKED", "run_id": value["run_id"], "status": value["status"],
            "event_count": len(history), "program": value["source"]["hash"],
            "occurrences": [{"sequence": i, "type": label(event.get("type"))}
                            for i, event in enumerate(history[:MAX_EVENTS])],
            "omitted": max(0, len(history) - MAX_EVENTS), "recorded_path": "UNAVAILABLE",
            "session_bound": value.get("memory") is not None, "output_lines": value["output_state"]["line_count"]}


def _events(db, invocation_id, refs):
    """Preserve log order. Pending calls have no terminal evidence set to corroborate these rows."""
    events = []
    digest = hashlib.sha256()
    count = 0
    for seq, payload in db.execute("SELECT sequence,payload FROM events WHERE invocation_id=? ORDER BY sequence",
                                   (invocation_id,)):
        check(seq == count)
        identity = hashlib.sha256(payload).digest()
        if refs is not None:
            check(identity.hex() in refs)
        digest.update(identity)
        if count < MAX_EVENTS:
            kind = decode_json(payload).get("kind")
            events.append({"sequence": seq, "kind": kind if kind in _INVOCATION_EVENTS else "OTHER",
                           "evidence": identity.hex()})
        count += 1
    return events, count, digest.hexdigest()


def invocation(root, invocation_id):
    """Use only the existing invocation owner. No directory creation or recovery."""
    from .retained import attachments
    store = InvocationStore.open_existing(root)
    store.require_membership((invocation_id,))
    with store.connect() as db:
        db.execute("BEGIN")
        # Use the owner's snapshot projection in the same read transaction as the events
        # and timestamps. Older retained stores need no change-feed tables.
        row = db.execute("SELECT binding,state,result,result_sha256,cancelled,started,finished "
                         "FROM invocations WHERE id=?", (invocation_id,)).fetchone()
        check(row is not None)
        observation = _observed_item(invocation_id, row)
        terminal = observation["state"] == "TERMINAL"
        refs = None
        if terminal:
            binding, record = store.restore(invocation_id)
            check(canonical_bytes(binding) == row[0] and canonical_bytes(record) == row[2])
            refs = set(record.evidence_refs)
        events, count, event_digest = _events(db, invocation_id, refs)
    card = {"kind": "invocation", "invocation_id": invocation_id, "state": observation["state"],
            "cancel_requested": observation["cancel_requested"], "origin": "INVOCATION_OWNER",
            "verification": "UNAVAILABLE", "internal_execution": "UNAVAILABLE"}
    result = Evidence(card)
    card.update(started_at=row[5], finished_at=row[6] if terminal else None, effect="UNAVAILABLE",
                revision=observation["revision"], events=events, event_count=count, omitted=count-len(events),
                event_origin="ADAPTER_LOG")
    if not terminal:
        card["integrity"] = "NO_TERMINAL_RECORD"
        return result
    request = binding["request"]
    check(sha(canonical_bytes(binding)) in refs and request["invocation_id"] == record.invocation_id == invocation_id)
    admission = binding["admission"]
    check(admission["profile_sha256"] == sha(canonical_bytes(binding["profile"]))
          and record.agent_profile_id == binding["profile"]["profile_id"]
          and set(request["required_capabilities"]).issubset(admission["capabilities"]))
    delivery = record.delivery_evidence
    check(delivery.invocation_id == invocation_id and delivery.context_id == request["context_id"]
          and delivery.task_sha256 == request["task_sha256"]
          and delivery.task_byte_length == request["task_byte_length"]
          and delivery.envelope_sha256 == request["envelope_sha256"]
          and delivery.information_sha256 == request.get("information_sha256")
          and delivery.information_byte_length == request.get("information_byte_length"))
    outputs = [{"schema": label(item.output_schema), "bytes": item.byte_length, "sha256": item.sha256}
               for item in record.outputs]
    card.update(request={"origin": "BOUND_REQUEST", "output_schema": label(request["required_output_profile"])},
                authorization={"origin": "BOUND_ADMISSION", "evidence": admission["evidence_sha256"],
                               "effects": [label(v) for v in request["allowed_effects"]]},
                record_sha256=observation["result_sha256"],
                integrity="CHECKED", attempt_id=label(request.get("attempt_id")), context_id=label(request["context_id"]),
                transport=label(delivery.transport_name), execution_status=record.status.value,
                process_started=delivery.process_started, profile=label(record.agent_profile_id),
                capabilities=[label(v) for v in request["required_capabilities"]], task_bytes=delivery.task_byte_length,
                outputs=outputs,
                evidence_count=len(refs), agent_report={"origin": "AGENT_REPORTED", "present": bool(
                    record.diagnostics or record.report.summary or record.report.failure_reason)})
    result.facts.update(inputs=(delivery.task_sha256, delivery.information_sha256,
                                [a["sha256"] for a in request.get("artifacts", [])]),
                        environment=sha(canonical_bytes(binding["profile"])), events=event_digest,
                        output=outputs, execution_status=record.status.value)
    result.facts["delivery"] = (delivery.invocation_id, delivery.context_id, request["attempt_id"],
                                delivery.envelope_sha256, delivery.task_sha256, delivery.task_byte_length,
                                delivery.information_sha256, delivery.information_byte_length)
    result.attachments = attachments(record.diagnostics)
    failure = record.diagnostics.get("failure_code")
    if isinstance(failure, str) and any(failure == code.value for code in AgentFailureCode):
        result.facts["reported_failure"] = failure
    return result


def expected_output(item):
    """Answer only the delivery question in the retained contract, without decoding the payload."""
    card = item.card
    answer = {"subject": "REQUIRED_OUTPUT", "state": "UNDETERMINED", "internal_cause": "UNAVAILABLE"}
    if card["state"] != "TERMINAL":
        return answer
    schema = card["request"]["output_schema"]
    check(schema is not None)
    matches = [output["sha256"] for output in card["outputs"] if output["schema"] == schema]
    answer.update(schema=schema, matches=matches, execution_status=card["execution_status"],
                  state="OUTPUT_RETAINED" if matches else "NO_RETAINED_OUTPUT",
                  origin="INVOCATION_OWNER", evidence=card["record_sha256"])
    if "reported_failure" in item.facts:
        answer["reported_failure"] = {"origin": "RESULT_DIAGNOSTICS", "code": item.facts["reported_failure"]}
    return answer


def golden(path):
    from ..debugger_core import GoldenArtifactTraceAdapter
    from ..golden_replay import program_hash_for_source
    manifest = decode_json(read_bytes(path / "manifest.json"))
    check(manifest["files"]["history"] == "history.json" and manifest["files"]["source"] == "source.syn")
    source = read_bytes(path / "source.syn").decode("utf-8")
    check(program_hash_for_source(source) == manifest["metadata"]["program_hash"])
    recorded = decode_json(read_bytes(path / "history.json"))
    check(len(recorded) == manifest["final"]["history_length"]
          and bool(recorded) == bool(manifest["final"]["final_history_hash"]))
    reader = GoldenArtifactTraceAdapter(path)
    history = list(reader.execution_history)
    check(history == recorded)
    return Evidence({"kind": "golden", "origin": "GOLDEN_HISTORY", "event_count": len(history),
                     "integrity": "HISTORY_CHECKED"},
                    {"program": manifest["metadata"]["program_hash"], "events": sha(canonical_bytes(history)),
                     "environment": manifest["environment"]})


def load(path: Path, *, invocation_id=None, step=None, attempt=None, gold=None):
    """Local operator files only. No path is taken from diagnostics or an exported terminal."""
    from .retained import extract, gold_export
    check(not path.is_symlink())
    check(gold is None or invocation_id is not None)
    if invocation_id is not None:
        check(attempt is None)
        result = invocation(path, invocation_id)
        if gold is not None:
            check(not gold.is_symlink() and "delivery" in result.facts)
            gold_export(gold, result.card["attempt_id"], owner=result)
    elif path.is_file():
        check(attempt is None)
        result = Evidence({"kind": "durable"})
        result.attach(read_bytes(path), filename=path.name)
    elif attempt is not None or (path / "terminal.json").is_file():
        result = gold_export(path, attempt)
    else:
        result = golden(path)
    if result.attachments:
        result.card["available_steps"] = len(result.attachments)
    if step is not None:
        check(0 <= step < len(result.attachments))
        result.attach(extract(result.attachments[step]))
        result.card["step"] = step
    return result


def compare(left: Evidence, right: Evidence):
    comparison = {}
    keys = ["program", "inputs", "environment", "build", "events", "path", "output",
            "execution_status", "verdict"]
    if any("invocation_inputs" in item.facts for item in (left, right)):
        keys.extend("invocation_" + k for k in ("inputs", "environment", "events", "output", "execution_status"))
    for key in keys:
        a, b = left.facts.get(key), right.facts.get(key)
        if key == "verdict" and left.card["kind"] == right.card["kind"] == "durable":
            comparison[key] = "NOT_APPLICABLE"
        elif a is None or b is None or (key == "path" and left.facts["build"] != right.facts["build"]):
            comparison[key] = "UNAVAILABLE"
        elif left.card["kind"] != right.card["kind"] and not (left.artifact and right.artifact):
            comparison[key] = "NOT_APPLICABLE"
        elif bool(left.artifact) != bool(right.artifact) and key != "verdict":
            comparison[key] = "NOT_APPLICABLE"
        else:
            comparison[key] = "MATCH" if a == b else "DIFFERENT"
    return {"dimensions": comparison, "left": left.card, "right": right.card}
