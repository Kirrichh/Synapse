"""Readers for existing envelopes. Domain-specific packing ends here."""
from __future__ import annotations

from collections.abc import Mapping
import base64
import re
import zlib

from ..agents.codec import canonical_bytes, decode_json
from .evidence import Evidence, MAX_DOCUMENT, check, label, read_bytes, sha


def attachments(diagnostics):
    """Only explicit durable attachments or the known legacy wrapper are candidates."""
    found = []
    if not isinstance(diagnostics, Mapping):
        return found
    for value in diagnostics.values():
        if not isinstance(value, Mapping):
            continue
        if value.get("schema") in ("syn-agent.execution/v2", "syn-agent.execution/v3"):
            rows = value.get("transitions")
            if isinstance(rows, (list, tuple)):
                found.extend(t["durable"] for t in rows if isinstance(t, Mapping) and "durable" in t)
            if value.get("failed_transition") is not None:
                found.append(value["failed_transition"])
        elif value.get("schema") == "syn-agent.retained-durable/v1":
            found.append(value)
    return found


def extract(item):
    check(item["schema"] == "syn-agent.retained-durable/v1" and item["codec"] == "zlib+base64url")
    n, encoded = item["byte_length"], item["payload"]
    check(type(n) is int and 0 < n <= MAX_DOCUMENT and type(encoded) is str and len(encoded) < 1_400_000)
    compressed = base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True)
    check(len(compressed) <= 1024 * 1024)
    decoder = zlib.decompressobj()
    raw = decoder.decompress(compressed, n + 1)
    check(len(raw) == n and decoder.eof and not decoder.unused_data and not decoder.unconsumed_tail
          and sha(raw) == item["sha256"])
    decoded = decode_json(raw)
    check(decoded["source"]["hash"] == item["source_hash"]
          and decoded["history_integrity"]["final_hash"] == item["history_hash"])
    return raw


def _payload(value, key):
    raw = canonical_bytes(value["payload"])
    check(len(raw) == value[key]["byte_length"] and sha(raw) == value[key]["sha256"])
    return value["payload"]


def _link(root, verification, row, owner):
    """Match the exact worker delivery referenced by the verifier, never just an attempt number."""
    ref = verification["worker_result_ref"]
    attempt = row["attempt_id"]
    check(re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", attempt))
    records = root / "run" / "run-records"
    directory = records / "attempt-progress"
    check(not records.is_symlink() and not directory.is_symlink())
    files = directory.glob(attempt + ".worker_completed.*.json")
    file = next(files, None)
    check(file is not None and next(files, None) is None)
    item = decode_json(read_bytes(file))
    data = item["payload"]
    check(item["record_sha256"] == sha(canonical_bytes(data)) and data["payload_ref"] == ref
          and data["phase"] == "WORKER_COMPLETED" and data["attempt_id"] == {"value": attempt}
          and data["context_sha256"] == verification["context_sha256"]
          and data["gold_run_id"] == row["gold_run_id"])
    payload = data["payload_base64url"]
    raw = base64.b64decode(payload + "=" * (-len(payload) % 4), altchars=b"-_", validate=True)
    check(sha(raw) == ref["sha256"] and len(raw) == ref["byte_length"])
    delivery = decode_json(raw)
    inv = delivery["invocation"]
    check(delivery["schema_version"] == ref["schema_id"] == "synapse.stage4.gold.runner.completed-worker-delivery/v2")
    check(owner.facts["delivery"] == (inv["invocation_id"], inv["context_id"], inv["attempt_id"],
                                     inv["envelope_sha256"], inv["payload_sha256"], inv["payload_byte_length"],
                                     inv["information_sha256"], inv["information_byte_length"]))
    check(delivery["worker_result"]["diagnostics"] == row["materialization_diagnostics"]["worker_diagnostics"])
    return ref["sha256"]


def gold_export(root, attempt, *, owner=None):
    """Resolve the terminal C1 reference inside a local export, never a path named by a worker."""
    terminal = decode_json(read_bytes(root / "terminal.json"))
    if (root / "resumed.json").exists():
        check(terminal == decode_json(read_bytes(root / "resumed.json")))
    attempts = terminal["result"]["structured_outcome"]["payload"]["attempt_outcomes"]
    verified = [_payload(_payload(a["outcome"], "outcome_ref")["verification"], "verification_ref")
                for a in attempts]
    if attempt is not None:
        verified = [v for v in verified if v["attempt_id"] == attempt]
    check(len(verified) == 1)
    c1 = verified[0]["c1"]
    ref = c1["c1_result_ref"]
    check(not (root / "run").is_symlink())
    data = read_bytes(root / "run" / "gold_attempts.jsonl")
    rows = [r for r in data.splitlines() if len(r) == ref["byte_length"] and sha(r) == ref["sha256"]]
    check(len(rows) == 1)
    row = decode_json(rows[0])["payload"]
    check(row["gold_run_id"] == terminal["result"]["gold_run_id"] == verified[0]["run_id"]
          and row["attempt_id"] == verified[0]["attempt_id"])
    steps = attachments(row["materialization_diagnostics"].get("worker_diagnostics"))
    card = {"kind": "gold_export", "origin": "LOCAL_EXPORT", "integrity": "C1_REFERENCE_MATCHED",
            "attempt_id": label(row["attempt_id"]), "run_id": label(row["gold_run_id"]),
            "outcome": label(terminal["outcome_status"]), "verification": label(c1["c1_status"]),
            "c1_evidence": ref["sha256"], "oracle_invoked": row["oracle_invoked"] is True,
            "worker_status": label(row["materialization_diagnostics"].get("worker_status"))}
    verdict = (card["outcome"], card["verification"])
    if owner is not None:
        card["worker_evidence"] = _link(root, verified[0], row, owner)
        check(canonical_bytes(steps) == canonical_bytes(owner.attachments))
        owner.facts["verdict"] = verdict
        owner.card.update(gold=card, verification=card["verification"])
        return owner
    return Evidence(card, {"verdict": verdict}, attachments=steps)
