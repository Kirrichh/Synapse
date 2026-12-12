"""MCP host protocol and recorded Syn method calls with model-visible errors."""
import json
import pytest

from synapse import Interpreter, RuntimeMode, run
from synapse.golden_replay import RecordedSideEffects, DeterministicReplayError
from synapse.interpreter import IntegrateIsolationViolation, ReplayIntegrityError
from synapse.llm import MCPToolRegistry, ToolProtocolError

SCHEMA = {"type": "object", "properties": {"days": {"type": "integer", "minimum": 1}},
          "required": ["days"], "additionalProperties": False}


def setup_tool():
    registry = MCPToolRegistry()
    calls = []
    def weather(days):
        calls.append(days)
        return {"days": days}
    registry.register("weather", "forecast", SCHEMA, weather)
    return registry, calls


@pytest.mark.parametrize("name", ["", "a" * 129, "with space", "é", "a/b"])
def test_name(name):
    with pytest.raises(ValueError):
        MCPToolRegistry().register(name, "forecast", SCHEMA, lambda: None)


def test_descriptor_ownership():
    registry, _ = setup_tool()
    registry.register("A-1._", "first", SCHEMA, lambda: None)
    with pytest.raises(ValueError, match="duplicate"):
        registry.register("weather", "", SCHEMA, lambda: None)
    schema = registry.list_tools()[0]["inputSchema"]
    schema.clear()
    assert [t["name"] for t in registry.list_tools()] == ["A-1._", "weather"]
    assert registry.list_tools()[0]["inputSchema"] == SCHEMA


@pytest.mark.parametrize("name, args", [("unknown", {}), ("weather", []), ("weather", {"days": float("nan")})])
def test_protocol_and_feedback(name, args):
    registry, calls = setup_tool()
    with pytest.raises(ToolProtocolError):
        registry.invoke(name, args)
    error = registry.call(name, args)
    assert error["isError"] and error["_meta"] == {"kind": "protocol", "code": -32602}
    assert not calls


@pytest.mark.parametrize("arguments, expected", [
    ({}, "missing required fields"), ({"days": True}, "expected integer"),
    ({"days": 0}, "minimum"), ({"days": 1, "other": 2}, "additionalProperties"),
])
def test_validation(arguments, expected):
    registry, calls = setup_tool()
    result = registry.invoke("weather", arguments)
    assert result["isError"] and expected in result["content"][0]["text"]
    assert not calls


def test_nested_validation_and_unknown_keywords():
    registry = MCPToolRegistry()
    with pytest.raises(ValueError, match="unsupported"):
        registry.register("x", "", {"type": "object", "properties": {"a": {"foo": 1}}}, lambda: 1)
    registry.register("x", "", {"type": "object", "properties": {
        "a": {"type": "array", "items": {"enum": ["one", "two"]}}}}, lambda **values: values)
    assert registry.call("x", {"a": ["three"]})["isError"]
    assert registry.call("x", {"a": ["two"], "extra": 1})["structuredContent"]["extra"] == 1


def test_handler_exception_is_sanitized():
    registry = MCPToolRegistry()
    def fail():
        raise RuntimeError("private diagnostic")
    registry.register("fail", "", {"type": "object"}, fail)
    result = registry.call("fail", {})
    assert result["isError"] and result["_meta"]["kind"] == "execution"
    assert "private" not in json.dumps(result)


def configured():
    interpreter = Interpreter()
    run('agent Guide { model "mock" }', interpreter)
    agent = interpreter.global_env.get("Guide")
    calls = []
    def weather(days):
        calls.append(days)
        return {"days": days}
    agent.register_mcp_tool("weather", "forecast", SCHEMA, weather)
    return interpreter, calls


def test_syn_retry_replay_and_detachment():
    live, calls = configured()
    source = ('let inventory = Guide.tools_list() '
              'let bad = Guide.tools_call("weather", {"days": "three"}) '
              'if bad.isError { let ok = Guide.tools_call("weather", {"days": 3}) '
              'print(ok.structuredContent.days) }')
    assert run(source, live) == "3"
    assert calls == [3]
    assert "arguments.days" in live.global_env.get("bad")["content"][0]["text"]
    live.global_env.get("inventory").clear()
    history = live.execution_history
    assert [e["name"] for e in history] == ["mcp.tools_list", "mcp.tools_call", "mcp.tools_call"]
    assert history[0]["result"][0]["name"] == "weather"
    replay, replay_calls = configured()
    replay.execution_history = history
    replay.runtime_mode = RuntimeMode.REPLAY
    assert run(source, replay) == "3"
    assert not replay_calls
    cached, cached_calls = configured()
    cached.runtime.replay.builtins = RecordedSideEffects(history).registry(cached.runtime.replay.builtins)
    assert run(source, cached) == "3"
    assert not cached_calls
    cached.global_env.get("inventory").clear()
    assert history[0]["result"][0]["name"] == "weather"


def test_argument_binding():
    live, calls = configured()
    run('Guide.tools_call("weather", {"days": 3})', live)
    replay, replay_calls = configured()
    replay.execution_history = live.execution_history
    replay.runtime_mode = RuntimeMode.REPLAY
    with pytest.raises(ReplayIntegrityError):
        run('Guide.tools_call("weather", {"days": 4})', replay)
    assert not replay_calls
    live.runtime.replay.builtins = RecordedSideEffects([]).registry(live.runtime.replay.builtins)
    with pytest.raises(DeterministicReplayError):
        run('Guide.tools_call("weather", {"days": 3})', live)
    assert calls == [3]


def test_transaction_refuses_before_handler():
    live, calls = configured()
    with pytest.raises(IntegrateIsolationViolation):
        run('let x=1 integrate x { Guide.tools_call("weather", {"days": 1}) } on fail rollback', live)
    assert not calls


def test_syn_consumes_corrected_model_output():
    from synapse.builtins import LLMBackend

    class Scripted(LLMBackend):
        def complete(self, prompt, **kwargs):
            if prompt == "number of days":
                return "three"
            assert "arguments.days: expected integer" in prompt
            return "3"

    interpreter, calls = configured()
    interpreter.llm_backend = Scripted(environ={})
    source = '''
    let answer = llm(prompt "number of days")
    let first = Guide.tools_call("weather", {"days": answer})
    if first.isError {
        let detail = first.content[0].text
        let retry = llm(prompt "correct this: {detail}")
        let second = Guide.tools_call("weather", {"days": int(retry)})
        print(second.structuredContent.days)
    }
    '''
    assert run(source, interpreter) == "3"
    assert calls == [3]
    assert [event["type"] for event in interpreter.execution_history] == [
        "llm_call", "side_effect", "llm_call", "side_effect"]
