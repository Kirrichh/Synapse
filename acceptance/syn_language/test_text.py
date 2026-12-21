"""Language-level behavior across the interpreter, durable runner and CVM."""
import json
import subprocess
import sys

import pytest

from synapse import CognitiveCompiler, CognitiveVM, Interpreter, compile_to_ast, run
from synapse.durable_profile import validate_cognitive_program
from synapse.golden_replay import record_source, replay_mock_artifact


@pytest.mark.parametrize("expression, expected", [
    ('join(["a","b"], "/")', "a/b"),
    ('join([], "")', ""),
    ('join("/", split("a,,b", ","))', "a//b"),
    ('join("|", split("aß", ""))', "a|ß"),
    ('find("abc", "z")', "-1"),
    ('find("abc", "b")', "1"),
    ('contains("first", "fir")', "True"),
    ('contains("first", "z")', "False"),
    ('replace("aba", "a", "z")', "zbz"),
    ('strip(" a b ")', "a b"),
    ('upper("aß")', "ASS"),
    ('lower("TEST")', "test"),
    ('substring("abcd", 1, 3)', "bc"),
    ('substring("abcd", -2)', "cd"),
    ('pick("  tech ", ["billing", "tech"])', "tech"),
    ('extract_choice("choose C++.", ["C++", "Java"])', "C++"),
    ('extract_choice("new york", ["new york", "york"])', "new york"),
])
def test_text(expression, expected):
    source = f"print({expression})"
    tree = compile_to_ast(source)
    validate_cognitive_program(tree)
    interpreter = Interpreter()
    assert run(source, interpreter) == expected
    assert interpreter.execution_history == []
    vm = CognitiveVM(CognitiveCompiler().compile(tree))
    assert vm.run()["output"] == [expected]


@pytest.mark.parametrize("expr, error", [
    ('pick("not billing", ["billing", "tech"])', "none"),
    ('pick("a", ["a","a"])', "duplicate"),
    ('pick("a", [""])', "nonempty"),
    ('extract_choice("a or b", ["a", "b"])', "ambiguous"),
    ('extract_choice("totally", ["a"])', "none"),
    ('substring("xx", true)', "integer"),
    ('split("a", 1)', "strings"),
    ('join(["a"], ["b"])', "list"),
    ('join("a", "b")', "list"),
])
def test_refusals(expr, error):
    with pytest.raises((TypeError, ValueError), match=error):
        run(expr)


def test_durable_cli(tmp_path):
    source = tmp_path / "parse.syn"
    source.write_text('fn parse() { let a = split("city=Berlin","=") print(upper(a[1])) }\nparse()')
    result = subprocess.run([sys.executable, "-m", "synapse", "run", str(source), "--durable",
                             "--run-id", "parse", "--state-dir", str(tmp_path)],
                            text=True, capture_output=True, check=True)
    assert json.loads(result.stdout)["output_delta"] == ["BERLIN"]


def test_thought_renders_once_and_replays(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNAPSE_LLM_PROVIDER", "mock")
    source = ('let x = "{y}" let y = "hidden" let n = 7 '
              'let answer = thought { step "{x} {n} {{n}} {unknown}" } aggregate "chain" print(answer)')
    assert "{y} 7 {n} {unknown}" in run(source)
    record_source(source, tmp_path / "thought")
    assert replay_mock_artifact(tmp_path / "thought").drift == 0


def test_deterministic_transaction():
    interpreter = Interpreter()
    run('let x = "no" integrate x { x = pick(strip(" ok "), ["ok"]) } on fail rollback', interpreter)
    assert interpreter.global_env.get("x") == "ok"


def test_thought_is_an_effect():
    from synapse import IntegrateIsolationViolation
    with pytest.raises(IntegrateIsolationViolation, match="thought"):
        run('let x=1 integrate x { let y = thought { step "{x}" } aggregate "chain" } on fail rollback')


def test_pure_graph_text_node():
    source = 'parallel p limit 1 { node q = upper("test") commit q => tool("send", {"v": q}) }'
    assert "q" in validate_cognitive_program(compile_to_ast(source))


def test_guard_distinguishes_text_from_execution():
    from synapse import RuntimeMode
    from synapse.runtime.vm_bridge import VMBridge, VMHostError
    host = Interpreter()
    bridge = VMBridge(lambda: host, live_mode=RuntimeMode.LIVE, replay_mode=RuntimeMode.REPLAY)
    vm = CognitiveVM(CognitiveCompiler().compile(compile_to_ast("print(1)")))
    vm.state.guard_violation_active = True
    assert bridge.dispatch_host_call(vm, "strip", [" hello "]) == "hello"
    with pytest.raises(VMHostError, match="blocked"):
        bridge.dispatch_host_call(vm, "run_syn", ["print(1)"])
