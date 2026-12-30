"""Local synchronous tool bindings and the model-facing MCP result adapter."""
from __future__ import annotations

import json
import re
from copy import deepcopy


class ToolProtocolError(ValueError):
    """Malformed CallToolRequest or unknown tool (JSON-RPC invalid params)."""

    code = -32602


def _check_schema(schema):
    # Closed, local subset. Never accept a constraint the validator would ignore.
    if not isinstance(schema, dict):
        raise ValueError("expected a schema object")
    allowed = {"type", "properties", "required", "items", "additionalProperties",
               "minimum", "maximum", "enum", "description", "title", "minLength",
               "maxLength", "minItems", "maxItems"}
    unsupported = schema.keys() - allowed
    if unsupported:
        raise ValueError(f"unsupported schema keywords: {sorted(unsupported)}")
    for child in schema.get("properties", {}).values():
        _check_schema(child)
    for field in ("items", "additionalProperties"):
        if field in schema and type(schema[field]) is not bool:
            _check_schema(schema[field])


def json_value(value):
    """Detach JSON data without accepting host objects, tuples or non-finite numbers."""
    if type(value) is dict:
        if not all(type(key) is str for key in value):
            raise ValueError("expected string keys")
        return {key: json_value(item) for key, item in value.items()}
    if type(value) is list:
        return [json_value(item) for item in value]
    if type(value) not in (str, int, float, bool, type(None)):
        raise ValueError("expected a JSON value")
    json.dumps(value, allow_nan=False)
    return value


def _error(kind, message):
    return {"isError": True, "content": [{"type": "text", "text": message}],
            "_meta": {"kind": kind}}


class MCPToolRegistry:
    def __init__(self):
        self._bindings = {}

    def register(self, name, description, input_schema, handler):
        from jsonschema import Draft202012Validator

        if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", name):
            raise ValueError("invalid tool name")
        if name in self._bindings:
            raise ValueError("duplicate tool")
        if not isinstance(description, str) or not callable(handler):
            raise TypeError("expected description and callable")
        schema = json_value(input_schema)
        if not isinstance(schema, dict) or schema.get("type") != "object":
            raise ValueError("tool input schema must describe an object")
        Draft202012Validator.check_schema(schema)
        _check_schema(schema)
        descriptor = {"name": name, "description": description, "inputSchema": schema}
        self._bindings[name] = (descriptor, Draft202012Validator(schema), handler)

    def list_tools(self):
        return [deepcopy(self._bindings[k][0]) for k in sorted(self._bindings)]

    def invoke(self, name, arguments):
        """Keep protocol failures distinct at the host boundary."""
        if type(name) is not str or name not in self._bindings:
            raise ToolProtocolError("unknown tool")
        if type(arguments) is not dict:
            raise ToolProtocolError("arguments must be an object")
        try:
            values = json_value(arguments)
        except (ValueError, RecursionError) as exc:
            raise ToolProtocolError("invalid JSON arguments") from exc
        _, validator, handler = self._bindings[name]
        error = next(validator.iter_errors(values), None)
        if error is not None:
            path = ".".join(["arguments", *map(str, error.absolute_path)])
            if error.validator == "required":
                missing = [k for k in error.validator_value if k not in error.instance]
                detail = f"missing required fields {missing}"
            elif error.validator == "type":
                detail = f"expected {error.validator_value}, got {type(error.instance).__name__}"
            else:
                detail = f"violates {error.validator} constraint"
            return _error("validation", f"Invalid arguments for {name}: {path}: {detail}")
        try:
            result = json_value(handler(**values))
            text = json.dumps(result, sort_keys=True, ensure_ascii=False, allow_nan=False)
        except Exception:
            return _error("execution", "Tool execution failed")
        return {"content": [{"type": "text", "text": text}], "isError": False,
                "structuredContent": result}

    def call(self, name, arguments):
        """Convert protocol failures to feedback only at the model boundary."""
        try:
            return self.invoke(name, arguments)
        except ToolProtocolError as exc:
            result = _error("protocol", str(exc))
            result["_meta"]["code"] = exc.code
            return result
