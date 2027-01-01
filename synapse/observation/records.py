"""Optional, local execution fingerprints. Never a source of runtime authority."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import sys

from ..agents.codec import canonical_bytes, decode_json
from .evidence import check, load, read_bytes, sha
from .path import BLOCK, MAX_BLOCKS

SCHEMA = "synapse.execution-path/1"


def build_id():
    """Identify local Synapse Python sources and Python version, including uncommitted changes."""
    root = Path(__file__).resolve().parents[1]
    result = hashlib.sha256(sys.version.encode())
    for path in sorted(root.rglob("*.py")):
        if path.is_file() and not path.is_symlink() and "node_modules" not in path.parts:
            result.update(canonical_bytes([path.relative_to(root).as_posix(), sha(path.read_bytes())]))
    return result.hexdigest()


def write(path: Path, artifact_path: Path, observed, build):
    artifact = load(artifact_path).artifact
    data = {"schema": SCHEMA, "artifact": artifact["artifact_hash"], "build": build,
            "profile": artifact.get("execution_profile"), "program": artifact["source"]["hash"],
            "inputs": artifact["initial_bindings"]["hash"], "versions": artifact["versions"],
            "path": observed.fingerprint()}
    raw = canonical_bytes({"checksum": sha(canonical_bytes(data)), "data": data})
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as stream:
        stream.write(raw)


def attach(evidence, path):
    artifact = evidence.artifact
    check(artifact is not None)
    envelope = decode_json(read_bytes(path, 1024 * 1024))
    data = envelope["data"]
    check(envelope["checksum"] == sha(canonical_bytes(data)) and data["schema"] == SCHEMA
          and data["artifact"] == artifact["artifact_hash"] and data["program"] == artifact["source"]["hash"]
          and data["inputs"] == artifact["initial_bindings"]["hash"] and data["versions"] == artifact["versions"]
          and data["profile"] == artifact.get("execution_profile") and re.fullmatch("[0-9a-f]{64}", data["build"]))
    summary = data["path"]
    count = summary["count"]
    capacity = BLOCK * MAX_BLOCKS
    check(type(count) is int and count >= 0 and summary["block_size"] == BLOCK
          and type(summary["gaps"]) is int and 0 <= summary["gaps"] <= count
          and summary["lost"] == ([capacity, count] if count > capacity else None)
          and type(summary["blocks"]) is list and len(summary["blocks"]) == min(MAX_BLOCKS, (count+BLOCK-1)//BLOCK)
          and all(re.fullmatch("[0-9a-f]{64}", part) for part in summary["blocks"]))
    evidence.facts["build"] = data["build"]
    complete = not summary["lost"] and not summary["gaps"] and artifact["status"] == "COMPLETED"
    evidence.card["syn"].update(recorded_path="COMPLETE" if complete else "PARTIAL",
                                path_source="OPERATOR_FILE", path_authenticated=False,
                                lost=summary["lost"], gaps=summary["gaps"], path_events=count)
    if complete:
        evidence.facts["path"] = summary


def difference(left, right):
    different = next((i for i, (a, b) in enumerate(zip(left["blocks"], right["blocks"])) if a != b), None)
    if different is None and len(left["blocks"]) != len(right["blocks"]):
        different = min(len(left["blocks"]), len(right["blocks"]))
    return different


def compare_reconstruction(evidence, result):
    actual = result.pop("fingerprint", None)
    expected = evidence.facts.get("path")
    if "build" not in evidence.facts:
        return
    same = evidence.facts["build"] == build_id()
    result["build"] = "MATCH" if same else "DIFFERENT"
    if (expected is None or actual is None or not same or actual["gaps"] or actual["lost"]
            or result["status"] != "COMPLETED"):
        return
    result["path"] = "MATCH" if actual == expected else "DIFFERENT"
    if actual != expected:
        result["first_different_block"] = difference(expected, actual)
