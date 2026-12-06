"""Export the agent's own state from a canonically reopened completed run.

This operator transport neither reads project memory nor runs learning logic.
It copies a hash-bound agent output and C1 observation into the next immutable
agent configuration. Syn decides how memory changes at the next admitted run.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


def export(synapse_root, run_root):
    process = subprocess.run([sys.executable, "-B", "-m", "synapse", "project", "resume", "--run-dir", str(run_root)],
        cwd=synapse_root, env={**os.environ, "PYTHONPATH": str(synapse_root), "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True, text=True, timeout=1000)
    if process.returncode:
        raise ValueError("canonical resume refused: " + process.stdout[-1000:])
    terminal = json.loads(process.stdout.splitlines()[-1])
    attempts = terminal["result"]["structured_outcome"]["payload"]["attempt_outcomes"]
    if len(attempts) != 1:
        raise ValueError("this export requires one unambiguous completed attempt")
    outcome = attempts[0]["outcome"]["payload"]
    c1 = outcome["verification"]["payload"]["c1"]
    ref = c1["c1_result_ref"]
    # The canonical terminal output names these exact bytes. A rewritten log,
    # another task or the agent's self-report cannot substitute a training label.
    raw_path = Path(terminal["worker_records"])
    path = raw_path.resolve()
    if not path.is_relative_to(run_root.resolve()) or raw_path.is_symlink():
        raise ValueError("worker evidence escaped its completed run")
    matched = []
    for raw in path.read_bytes().splitlines():
        if len(raw) == ref["byte_length"] and hashlib.sha256(raw).hexdigest() == ref["sha256"]:
            matched.append(json.loads(raw))
    if len(matched) != 1:
        raise ValueError("hash-bound C1 record is absent or ambiguous")
    row = matched[0]
    payload = row["payload"]
    diagnostics = payload["materialization_diagnostics"]["worker_diagnostics"]
    agent = diagnostics["syn_agent"]
    if agent["schema"] not in {"syn-agent.execution/v2", "syn-agent.execution/v3"}:
        raise ValueError("unknown agent output")
    selected = agent["selected"]
    feedback = []
    if selected is not None:
        if agent.get("execution_mode", "BROKER") == "LOCAL":
            proposal = json.dumps(diagnostics["syn_proposal"], sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()
        else:
            proposal = diagnostics["local_edit_proposal"].encode()
        if hashlib.sha256(proposal).hexdigest() != selected["proposal_sha256"]:
            raise ValueError("selected proposal binding differs")
        feedback = [{"namespace": agent["namespace"], "task": agent["task_sha256"],
            "proposal": selected["proposal_sha256"], "source": ref["sha256"],
            "terminal": outcome["status"], "c1": c1["c1_status"],
            "oracle": c1["oracle_resolved"], "infra": c1["infra_error"]}]
        if agent["schema"] == "syn-agent.execution/v3":
            feedback[0]["decision"] = selected["decision_id"]
    return {"schema": "syn-agent.configuration/v3", "namespace": agent["namespace"],
        "max_calls": agent.get("max_calls", 3), "memory": agent["memory"], "feedback": feedback, "commands": [],
        "procedures": agent.get("procedures", []), "explore_every": agent.get("explore_every", 0),
        "execution_mode": agent.get("execution_mode", "BROKER")}, terminal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synapse", required=True, type=Path)
    parser.add_argument("--run-dir", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    value, terminal = export(args.synapse.resolve(), args.run_dir.resolve())
    # Never overwrite an admitted version. The next profile fingerprints this
    # new version before project run can consume it.
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, sort_keys=True, indent=2)
    print(json.dumps({"output": str(args.output.resolve()), "outcome": terminal["outcome_status"],
                      "feedback_count": len(value["feedback"])}))


if __name__ == "__main__":
    main()
