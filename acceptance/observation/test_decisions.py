"""Questions about individual decisions in an existing, effect-free reconstruction."""
import io
import json
import sys

import pytest

from synapse import application
from synapse.observation.evidence import load
from synapse.observation.replay import reconstruct


def query(path, line, **options):
    artifact = load(path).artifact
    outcome = reconstruct(artifact, lines=[line], why=line, **options)
    assert outcome["status"] == "COMPLETED" and outcome["output"] == "MATCH"
    answer, = outcome["why"]["calls"]
    return answer


@pytest.mark.parametrize("header", ["for x in []", "while flag"])
def test_empty_loop_has_a_witness_without_a_phantom_iteration(durable, header):
    source = f"let flag = false\n{header} {{\n    print(1)\n}}\nprint(2)\n"
    answer = query(durable(source), 3)
    assert answer["reason"] == "LOOP_NOT_ENTERED"
    assert answer["witness"]["kind"] == "loop_end" and answer["witness"]["line"] == 2
    if header.startswith("while"):
        assert answer["witness"]["binding_writes"][0]["line"] == 1


def test_iteration_decisions_keep_actual_order_and_their_own_guards(durable):
    source = """fn sample(xs) {
    for x in xs {
        if x < 0 {
            return 0
        }
        if x > 5 {
            print(x)
        }
    }
}
sample([1, 7, -1])
"""
    path = durable(source)
    result = query(path, 7, limit=0)
    assert result["reason"] == "MIXED"
    assert result["counts"] == {"OTHER_BRANCH": 1, "EXECUTED": 1, "EARLY_RETURN": 1}
    decisions = result["decisions"]
    assert [d["reason"] for d in decisions] == ["OTHER_BRANCH", "EXECUTED", "EARLY_RETURN"]
    assert [d["witness"]["line"] for d in decisions] == [6, 7, 4]
    assert [d["witness"]["guards"][0]["visit"] for d in decisions] == [1, 2, 3]
    assert decisions[0]["witness"]["binding_writes"][0]["kind"] == "iteration"
    at = decisions[-1]["witness"]["index"]
    selected = query(path, 7, start=at, stop=at+1)
    assert selected == dict(call=1, **decisions[-1])
    empty = reconstruct(load(path).artifact, why=7, start=at+1)["why"]
    assert empty["state"] == "NO_DECISION_IN_RANGE" and not empty["calls"]
    assert query(path, 7, stop=at)["counts"] == {"OTHER_BRANCH": 1, "EXECUTED": 1}


def test_repeated_inner_loop_separates_empty_and_nonempty_runs(durable):
    source = """for group in [[], [3, 5], []] {
    for n in group {
        print(n)
    }
}
"""
    result = query(durable(source), 3)
    assert [d["reason"] for d in result["decisions"]] == [
        "LOOP_NOT_ENTERED", "EXECUTED", "EXECUTED", "LOOP_NOT_ENTERED"]
    assert [d["witness"]["guards"][0]["visit"] for d in result["decisions"]] == [1, 2, 2, 3]


def test_bounded_decisions_can_be_paged_without_losing_context(durable):
    path = durable("for n in range(90) {\n    print(n)\n}\n")
    answer = query(path, 2)
    assert answer["counts"] == {"EXECUTED": 90}
    assert answer["omitted"] > 0 and len(answer["decisions"]) + answer["omitted"] == 90
    last = answer["decisions"][-1]["witness"]
    rest = query(path, 2, start=last["index"]+1)
    assert rest["counts"]["EXECUTED"] == answer["omitted"]
    assert rest["decisions"][0]["witness"]["visit"] == last["visit"]+1


@pytest.mark.skipif(sys.platform != "linux", reason="requires the constrained Linux replay worker")
def test_column_and_range_in_the_existing_cli(durable, debug):
    path = durable("fn f(n) {\n if n { return 1 } else { return 0 }\n}\nprint(f(false))\n")
    before = path.read_bytes()
    trace = debug("trace", path)["reconstruction"]
    site, = [e for e in trace["events"] if e["kind"] == "return"]
    args = ("why", path, "--line", 2, "--column", site["column"])
    got = debug(*args, "--start", site["index"], "--stop", site["index"]+1)["reconstruction"]
    assert [e["index"] for e in got["events"]] == [site["index"]]
    answer, = got["why"]["calls"]
    assert answer["reason"] == "EXECUTED" and answer["witness"]["kind"] == "return"
    assert answer["witness"]["guards"][0]["taken"] is False
    assert debug("why", path, "--line", 2, "--column", 15)["reconstruction"]["why"]["calls"][0]["reason"] == "OTHER_BRANCH"
    assert debug("why", path, "--line", 2, "--column", 0, expected=1)["error"] == "INVALID_SELECTION"
    assert debug(*args, "--start", 2, "--stop", 2, expected=1)["error"] == "INVALID_SELECTION"
    assert path.read_bytes() == before


@pytest.mark.parametrize("timeout", [True, False])
def test_mailbox_outcome_explains_the_opposite_arm(durable, timeout):
    path = durable('agent Inbox { model "mock" }\nlet self = Inbox\nreceive timeout 10 {\n'
                   '    sender => msg {\n        print(sender)\n    }\n} else {\n    print("expired")\n}\n', status=20)
    pending = reconstruct(load(path).artifact, why=5)
    assert pending["status"] == "SUSPENDED" and pending["why"]["calls"][0]["reason"] == "UNDETERMINED"
    signal = ({"kind": "mailbox_timeout", "actor": "Inbox", "timeout": True} if timeout else
              {"kind": "mailbox_message", "actor": "Inbox", "message_id": "id-1",
               "message": {"sender": "Caller", "receiver": "Inbox", "method": "test", "args": [7]}})
    request = application.DurableResumeRequest(path, load(path).artifact["active_suspension"]["suspension_id"],
                                               signal_from_stdin=True)
    assert application.execute_durable_resume(request, stdin=io.StringIO(json.dumps(signal))).exit_code == 0
    answer = query(path, 5 if timeout else 8)
    assert answer["reason"] == ("RECEIVE_TIMEOUT" if timeout else "MESSAGE_RECEIVED")
    assert answer["witness"]["line"] == 3
    assert query(path, 8 if timeout else 5)["reason"] == "EXECUTED"


def test_replay_gap_keeps_unknown_and_invalidates_pre_transaction_data(durable):
    path = durable("let x = 1\nintegrate x {\n    x = 2\n} on fail rollback\nprint(x)\n")
    missing = query(path, 3)
    assert missing["reason"] == "UNDETERMINED" and missing["witness"]["kind"] == "skipped_body"
    answer = query(path, 5)
    assert not answer["witness"]["binding_writes"]
    assert answer["witness"]["dependencies_incomplete"]


def test_range_reaches_calls_beyond_the_first_page(durable):
    path = durable("fn visit(n) {\n print(n)\n}\nfor i in range(80) {\n visit(i)\n}\n")
    artifact = load(path).artifact
    original = reconstruct(artifact, lines=[2], limit=100)
    last = original["events"][-1]
    result = reconstruct(artifact, why=2, start=last["index"], limit=0)
    assert result["fingerprint"] == original["fingerprint"]
    answer, = result["why"]["calls"]
    assert answer["call"] == last["call"] == 80 and answer["reason"] == "EXECUTED"
    assert result["why"]["outside_range"] == 79 and not result["why"]["omitted"]


def test_repeated_calls_share_a_bound_and_keep_a_witness_each(durable, monkeypatch):
    from synapse.observation import causes
    path = durable("fn f() {\n for i in [3,4,5] {\n  print(i)\n }\n}\nf()\nf()\n")
    monkeypatch.setattr(causes, "MAX_EXTRA_WITNESSES", 1)
    a, b = reconstruct(load(path).artifact, why=3)["why"]["calls"]
    assert a["omitted"] == 1 and b["omitted"] == 2
    assert a["counts"] == b["counts"] == {"EXECUTED": 3}
    assert b["decisions"][0]["witness"]["call"] == b["call"]
    assert len(query(path, 3, call=b["call"])["decisions"]) == 2


def test_simulated_return_does_not_explain_a_real_statement(durable):
    path = durable('dream {\n    scenario "test"\n    return 3\n}\nprint(7)\n')
    assert query(path, 5)["reason"] == "EXECUTED"
