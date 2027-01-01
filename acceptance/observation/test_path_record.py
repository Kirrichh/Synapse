"""Only a complete original stream can corroborate a reconstructed path."""
import json
import sys

import pytest

from synapse import cli
from synapse.agents.codec import canonical_bytes, digest
from synapse.observation import records
from synapse.observation.evidence import load
from synapse.observation.path import ExecutionPath
from synapse.observation.replay import reconstruct

CHOICE = 'if direction > 0 {\n    print(7)\n} else {\n    print(7)\n}\n'


def _record(durable, name, value):
    observed = ExecutionPath()
    file = durable(CHOICE, name, inputs={"direction": value}, observer=observed)
    sidecar = file.with_suffix(".path")
    records.write(sidecar, file, observed, records.build_id())
    return file, sidecar


def test_output_path_and_inputs_are_separate_dimensions(durable, debug):
    a, left = _record(durable, "a", 1)
    b, right = _record(durable, "b", -1)
    c, third = _record(durable, "c", 2)
    result = debug("compare", a, b, "--details", "--left-path-record", left, "--right-path-record", right, expected=7)
    d = result["dimensions"]
    assert d["path"] == d["inputs"] == "DIFFERENT" and d["output"] == d["build"] == "MATCH"
    assert result["first_different_block"] == 0
    d = debug("compare", a, c, "--details", "--left-path-record", left, "--right-path-record", third,
              expected=7)["dimensions"]
    assert d["inputs"] == "DIFFERENT" and d["path"] == d["output"] == "MATCH"
    assert debug("inspect", a, "--path-record", right, expected=8) == {"error": "INVALID_EVIDENCE"}


def test_missing_changed_and_incomplete_records_never_corroborate(durable, debug):
    a, left = _record(durable, "a", 1)
    e = load(a)
    result = reconstruct(e.artifact)
    records.compare_reconstruction(e, result)
    assert result["path"] == "UNAVAILABLE"
    original = json.loads(left.read_bytes())
    original["data"]["path"]["blocks"][0] = "0"*64
    left.write_bytes(canonical_bytes(original))
    assert debug("inspect", a, "--path-record", left, expected=8)["error"] == "INVALID_EVIDENCE"
    for change in ("block", "gap", "build"):
        data = json.loads(left.read_bytes())["data"]
        if change == "gap":
            data["path"]["gaps"] = 1
        if change == "build":
            data["path"]["gaps"] = 0
            data["build"] = "0"*64
        left.write_bytes(canonical_bytes({"data": data, "checksum": digest(data)}))
        e = load(a)
        records.attach(e, left)
        result = reconstruct(e.artifact)
        records.compare_reconstruction(e, result)
        if change == "block":
            assert result["path"] == "DIFFERENT" and result["first_different_block"] == 0
        else:
            assert result["path"] == "UNAVAILABLE"
        if change == "build":
            assert result["build"] == "DIFFERENT"


def test_overflow_is_visible_and_cannot_be_confused_with_a_display_limit(monkeypatch):
    from synapse import ast
    from synapse.observation import path
    monkeypatch.setattr(path, "MAX_BLOCKS", 1)
    observer = ExecutionPath(limit=1)
    for _ in range(path.BLOCK + 3):
        observer.emit("iteration", ast.ForStmt(line=1))
    assert observer.fingerprint()["lost"] == [path.BLOCK, path.BLOCK + 3]
    assert observer.report()["omitted_from_selection"] == path.BLOCK + 2


@pytest.mark.skipif(sys.platform != "linux", reason="requires the constrained Linux replay worker")
def test_cli_sidecar_does_not_change_results_or_overwrite_a_file(tmp_path, debug, capsys):
    program = tmp_path / "source.syn"
    program.write_text('let marker = "private-marker"\nprint(marker)\n')
    record = tmp_path / "observation"
    def run(name):
        return cli.main(["run", str(program), "--durable", "--state-dir", str(tmp_path),
                         "--run-id", name, "--observe", str(record)])
    assert run("first") == 0
    first = capsys.readouterr()
    assert json.loads(first.out)["output_delta"] == ["private-marker"] and first.err == ""
    raw = record.read_bytes()
    assert b"private-marker" not in raw and b"source.syn" not in raw and b'"value"' not in raw
    assert debug("trace", tmp_path/"first.json", "--path-record", record)["reconstruction"]["path"] == "MATCH"
    assert run("second") == 0
    second = capsys.readouterr()
    assert "not written" in second.err and record.read_bytes() == raw
    assert json.loads(second.out)["output_delta"] == ["private-marker"]
