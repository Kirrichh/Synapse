"""Invented operator inputs and complete project CLI experiments.

No product owner is invoked directly. Imports of the evidence reader only
inspect immutable output after completion and canonical resume.
"""

import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from acceptance.syn_agent.evidence import inspect

ROOT = Path(__file__).resolve().parents[2]
AGENT = Path(os.environ.get("SYN_AGENT_PACKAGE", ROOT / "agents/syn_coding")).resolve()
# Literal owned assets also let the repository's existing dependency selector
# follow Syn and configuration changes to every full-route consumer.
POLICY = ROOT / "agents/syn_coding/agent.syn"
CONFIGURATION = ROOT / "agents/syn_coding/model.json"
TRANSPORT = ROOT / "agents/syn_coding/stdio_agent.py"
CONFIGURATOR = ROOT / "agents/syn_coding/configure.py"
CARRY = ROOT / "agents/syn_coding/carry.py"


def initial(*, explore=1, mode="BROKER"):
    model = json.loads(CONFIGURATION.read_text())
    model["explore_every"] = explore
    model["execution_mode"] = mode
    model["procedures"] = [{"id": "sum-review", "operation": "require_replacement" if mode == "BROKER" else "replace_unique",
        "task_terms": ["sum"], "path_suffix": ".py", "old": "a - b", "memory_key": "sum.replacement"}]
    model["commands"] = [put("sum.replacement", "a + b", "sum-v1")]
    return model


def put(key, value, identity, *, replaces=""):
    return {"op": "PUT", "namespace": "syn-agent-default", "key": key, "value": value,
        "id": identity, "source": hashlib.sha256(("invented-operator-fact:" + identity).encode()).hexdigest(),
        "replaces": replaces}


def act(operation, key):
    return {"op": operation, "namespace": "syn-agent-default", "key": key}


def query(key, *, text="", as_of=0, limit=8):
    return {**act("RECALL", key), "text": text, "as_of": as_of, "limit": limit}


def run(root, model=None, *, scenario="success", variant="training", agent=AGENT):
    root = Path(root)
    root.parent.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "-B", str(Path(__file__).with_name("full_run.py")),
        "--synapse", str(ROOT), "--root", str(root), "--agent", str(agent),
        "--scenario", scenario, "--variant", variant]
    if model is not None:
        path = root.with_suffix(".model.json")
        path.write_text(json.dumps(model, sort_keys=True, indent=2))
        command.extend(("--model", str(path)))
    process = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=1100,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"})
    root.with_suffix(".stdout").write_text(process.stdout)
    root.with_suffix(".stderr").write_text(process.stderr)
    if process.returncode:
        raise RuntimeError("canonical experiment failed: " + process.stdout[-2500:] + process.stderr[-1500:])
    return inspect(root)


def carry(root):
    root = Path(root)
    output = root.with_suffix(".carried.json")
    process = subprocess.run([sys.executable, "-B", str(root / "admitted-agent/carry.py"), "--synapse", str(ROOT),
        "--run-dir", str(root / "run"), "--output", str(output)], cwd=ROOT,
        capture_output=True, text=True, timeout=1100,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"})
    if process.returncode:
        raise RuntimeError("canonical state handoff failed: " + process.stdout[-1500:] + process.stderr[-1500:])
    return json.loads(output.read_text())


def learned(root, *, mode="BROKER", package=AGENT):
    summary, agent = run(root, initial(mode=mode), scenario="transfer", agent=package)
    assert summary["outcome"] == "FULL", "exploratory review did not solve the task"
    assert summary["provider_calls"] == (2 if mode == "BROKER" else 0), "unexpected provider use"
    assert agent["selected"]["review"]["procedure"] == "sum-review", "memory procedure not selected"
    model = carry(root)
    model["explore_every"] = 0
    return copy.deepcopy(model), summary, agent
