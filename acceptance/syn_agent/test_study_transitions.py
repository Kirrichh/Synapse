"""Language-level boundary checks via the durable CLI. No simulated Gold verdicts."""

import ast
import hashlib
import json
import subprocess
import sys

import pytest

from acceptance.syn_agent.experiments import AGENT, ROOT, initial, put

STUB = "def sequence_term(a, b):\n    raise NotImplementedError\n\n"
FORMULA = "# u_j = u_{j-1} * r; u_0 = z.\n"
PROSE = ("# The next term equals the previous term multiplied by the common ratio. "
         "The sequence starts at index zero.\n")
TASK = ("Implement sequence_term in src/count.py to return term b of the sequence "
        "with first term 1 and common ratio a, for nonnegative integers a and b.")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def request(sources, statement=TASK):
    model = initial(mode="LOCAL", explore=0)
    task = {"statement": statement, "repository_revision": "example", "allowed_scope": list(sources),
            "effects": [{"kind": "PATH_MODIFIED", "subject_path": path, "disposition": "EXPECTED"}
                        for path in sources]}
    return {"schema": "syn-agent.transition/v2", "mode": "LOCAL", "namespace": model["namespace"],
            "memory": model["memory"], "commands": [], "feedback": [], "procedures": [],
            "explore_every": 0, "max_calls": 3, "task": task, "text_format": {"line_feed": "\n", "carriage_return": "\r"},
            "sources": [{"role": "REFERENCE", "revision": "example", "applicability": "UNASSESSED",
                         "text": text, "path": path} for path, text in sources.items()],
            "event": {"kind": "BEGIN", "step": 0, "invocation_id": "example", "task_sha256": digest(task)}}


def decide(folder, value):
    artifact = subprocess.run([sys.executable, "-B", "-m", "synapse", "run", str(AGENT / "agent.syn"),
        "--durable", "--state-dir", str(folder), "--input-file", "-"], cwd=ROOT, timeout=60,
        capture_output=True, text=True, input=json.dumps({"agent_input": value}), check=True)
    record = json.loads(artifact.stdout)
    assert record["status"] == "COMPLETED"
    return ast.literal_eval(record["output_delta"][0])


@pytest.mark.parametrize("source,statement", [
    (FORMULA, TASK.replace("term 1", "term -1")),
    (FORMULA, TASK.replace("term 1", "term 1.5")),
    (FORMULA, TASK.replace("src/count.py", "src/wrong.py")),
    (FORMULA.replace("u_0", "u_1"), TASK.replace("term b", "term b (0-indexed)")),
    (FORMULA.replace("u_0", "u_1"), TASK.replace("term b", "term b (zero-based)")),
    (FORMULA.replace("{j-1}", "j-1"), TASK),
    (FORMULA.replace("}", ""), TASK),
    (FORMULA.replace("= z", "= r"), TASK),
    (FORMULA.replace("= z", "= ¬z"), TASK),
    (FORMULA + FORMULA.replace("u_0", "u_1"), TASK),
    ('"""\n' + FORMULA + '"""\n', TASK),
    (PROSE.replace("zero", "-1"), TASK),
    (PROSE.replace("multiplied", "¬multiplied"), TASK),
    (PROSE.replace("equals", "does not equal"), TASK),
    (PROSE.replace(". The sequence", ".\n# A different sequence.\n# The sequence"), TASK),
])
def test_invalid_or_unrelated_lesson_abstains(tmp_path, source, statement):
    result = decide(tmp_path, request({"src/count.py": source + STUB}, statement))
    assert result["action"] == "ABSTAIN", "ambiguous evidence produced a patch"


def test_placeholder_inside_string_is_not_a_function(tmp_path):
    result = decide(tmp_path, request({"src/count.py": FORMULA + '"""\n' + STUB + '"""\n'}))
    assert result["action"] == "ABSTAIN", "string literal was edited"


@pytest.mark.parametrize("formula,seed,index,operation", [
    (PROSE, 1, 0, "*"),
    (r"# a_n = a_{n-1}\cdot r; a_0 = a\text{.}" + "\n", 1, 0, "*"),
    ("# t_k = t_{k-1} + d; t_1 = 0.\n", 0, 1, "+"),
])
def test_rule_controls_the_rendered_loop(tmp_path, formula, seed, index, operation):
    statement = TASK.replace("common ratio", "parameter").replace("term 1", f"term {seed}")
    result = decide(tmp_path, request({"src/count.py": formula + STUB}, statement))
    assert result["action"] == "RETAIN_LOCAL", "supported lesson not applied"
    observation, = result["review"]["observations"]
    assert observation["lines"] == [1] and observation["base_index"] == index
    patch = result["candidate"]["diff_text"].splitlines()
    counter = "b - 1" if index else "b"
    assert f"+    x, y = {seed}, {counter}" in patch, "initial term or offset changed"
    assert f"+    if a < 0 or b < {index}:" in patch, "incorrect argument domain"
    assert f"+        x, y = x {operation} a, y - 1" in patch, "incorrect recurrence"


def test_prepared_lesson_still_uses_examples(tmp_path):
    source = ("# syn-study sequence_term\n# inputs: nonnegative\n# hints: add multiply hold decrement halve\n"
              "# case: 2 3 8\n# case: 3 3 27\n# case: 5 0 1\n# case: 0 2 0\n# end-study\n")
    result = decide(tmp_path, request({"src/count.py": source + STUB}))
    assert result["review"]["reason"] == "LOCAL_STUDY_SYNTHESIS", "numeric search failed"
    assert "+        x, y = x * a, y - 1" in result["candidate"]["diff_text"].splitlines()


def test_composition_tracks_every_fact_and_forgets_the_decision(tmp_path):
    value = request({"src/left.py": "left = 0\n", "src/right.py": "right = 0\n"}, "Repair both constants")
    value["explore_every"] = 1
    for side in ("left", "right"):
        value["commands"].append(put(side, f"{side} = 1", side))
        value["procedures"].append({"id": side, "signature": digest(side), "operation": "replace_unique",
            "task_terms": ["constants"], "path_suffix": side + ".py", "old": side + " = 0", "memory_key": side})
    first = decide(tmp_path, value)
    assert first["review"]["reason"] == "LOCAL_COMPOSED_PROCEDURES", "incomplete composition"
    assert first["candidate"]["touched_files"] == ["src/left.py", "src/right.py"]
    value.update(memory=first["memory"], commands=[])
    event = value["event"]
    value["event"] = dict(event, kind="LOCAL_READY", candidate=first["candidate"], proposal_sha256=digest(first["candidate"]))
    second = decide(tmp_path, value)
    assert second["memory"]["episodes"][0]["basis_keys"] == ["left", "right"], "lost composition dependencies"
    value.update(memory=second["memory"], event=event,
                 commands=[{"namespace": value["namespace"], "op": "FORGET", "key": "left"}])
    final = decide(tmp_path, value)
    assert final["action"] == "ABSTAIN" and not final["memory"]["episodes"], "forgotten dependency survived"
