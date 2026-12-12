"""Gold STDIO transport for a Syn policy. No direct interpreter/model access.

Only the admitted supervisor starts this file. Model traffic goes exclusively
to the supplied local Synapse broker. The policy runs through the Synapse CLI.
"""

import argparse
import ast
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

MAX_FRAME = 16 * 1024 * 1024
MAX_MODEL = 256 * 1024


def strict_json(raw):
    def unique(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate key")
            result[key] = value
        return result

    def nonfinite(_):
        raise ValueError("nonfinite number")
    return json.loads(raw, object_pairs_hook=unique, parse_constant=nonfinite)


def wire(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read_exact(size):
    raw = sys.stdin.buffer.read(size)
    if len(raw) != size:
        raise ValueError("truncated frame")
    return raw


def bound_channel(channel):
    if type(channel) is not dict or set(channel) != {"text", "sha256", "byte_length"}:
        raise ValueError("invalid channel")
    raw = channel["text"].encode("utf-8")
    if len(raw) != channel["byte_length"] or digest(raw) != channel["sha256"]:
        raise ValueError("channel binding mismatch")


def load_model(path):
    raw = path.read_bytes()
    if len(raw) > MAX_MODEL:
        raise ValueError("configuration bound")
    model = strict_json(raw)
    fields = {"schema", "namespace", "memory", "feedback", "commands", "max_calls"}
    if type(model) is not dict:
        raise ValueError("unknown configuration contract")
    if model.get("schema") == "syn-agent.configuration/v2" and set(model) == fields:
        model = {**model, "schema": "syn-agent.configuration/v3", "procedures": [], "explore_every": 0}
    if model.get("schema") == "syn-agent.configuration/v3" and set(model) == fields | {"procedures", "explore_every"}:
        model = {**model, "execution_mode": "BROKER"}
    if (model.get("schema") != "syn-agent.configuration/v3"
            or set(model) != fields | {"procedures", "explore_every", "execution_mode"}
            or model["execution_mode"] not in {"BROKER", "LOCAL"}):
        raise ValueError("unknown configuration contract")
    return model, digest(raw)


def bound_procedures(procedures, mode, policy_sha256):
    # Bind the complete operator-declared contract, including ordering and
    # literal edit conditions. Syn owns its validation and decision semantics.
    if type(procedures) is not list or len(procedures) > 8:
        raise ValueError("procedure budget")
    result = []
    for procedure in procedures:
        if type(procedure) is not dict or set(procedure) != {"id", "operation", "task_terms", "path_suffix", "old", "memory_key"}:
            raise ValueError("procedure contract shape")
        result.append({**procedure, "signature": digest(wire({"mode": mode, "procedure": procedure, "policy_sha256": policy_sha256}))})
    return result


def delivered_sources(request):
    """Decode the delivered byte envelopes, without opening any source path.

    Syn checks revision, role, applicability, scope, ambiguity and text bounds.
    Other reference contents never enter the agent's cognitive input or memory.
    """
    from synapse.worker.input_contract import WorkerTaskInput, LocalInformationInput
    task = WorkerTaskInput(request["task"]["text"].encode()).to_dict()
    information = LocalInformationInput(request["local_information"]["text"].encode()).to_dict()
    sources = []
    for item in information["items"]:
        if item["media_type"] != "application/json":
            continue
        encoded = item["content_base64url"]
        value = strict_json(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
        if type(value) is not dict or type(value.get("sources")) is not list:
            continue
        for source in value["sources"]:
            if type(source) is not dict or set(source) != {"path", "content_base64url"}:
                continue
            encoded = source["content_base64url"]
            raw = base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True)
            if base64.urlsafe_b64encode(raw).rstrip(b"=").decode() != encoded or b"\x00" in raw:
                raise ValueError("noncanonical source bytes")
            sources.append({"role": item["role"], "revision": value.get("repository_revision"),
                "applicability": value.get("applicability"), "path": source["path"], "text": raw.decode("utf-8")})
    return task, sources


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("broker redirect refused")


class TransitionRefusal(RuntimeError):
    def __init__(self, retained):
        super().__init__("syn_transition_refused")
        self.retained = retained


class Broker:
    def __init__(self):
        self.endpoint = os.environ["SYNAPSE_MODEL_ENDPOINT"].rstrip("/")
        parts = urllib.parse.urlsplit(self.endpoint)
        if (parts.scheme != "http" or parts.hostname != "127.0.0.1" or not parts.port
                or parts.username or parts.password or parts.query or parts.fragment or parts.path):
            raise ValueError("expected invocation-local broker")
        self.capability = os.environ["SYNAPSE_MODEL_CAPABILITY"]
        self.model = os.environ["SYNAPSE_MODEL_NAME"]
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def call(self, method, path, value=None):
        request = urllib.request.Request(self.endpoint + path, method=method,
            data=None if value is None else wire(value), headers={
                "Authorization": "Bearer " + self.capability, "Content-Type": "application/json"})
        try:
            with self.opener.open(request, timeout=30) as response:
                raw = response.read(MAX_FRAME + 1)
                if len(raw) > MAX_FRAME:
                    raise ValueError("broker response bound")
                return strict_json(raw), response.headers.get("X-Synapse-Logical-Call")
        except urllib.error.HTTPError as error:
            raise RuntimeError("broker_status_" + str(error.code)) from None


def run_transition(source_root, program, value, step):
    # Strict JSON is a data input, never interpolated into executable source.
    with tempfile.TemporaryDirectory(prefix="syn-agent-state-") as temp:
        directory = Path(temp)
        invocation = [sys.executable, "-B", "-m", "synapse"]
        run_id = "agent-step-" + str(step)
        command = [*invocation, "run", str(program), "--durable", "--state-dir", temp,
                   "--run-id", run_id, "--input-file", "-"]
        start = time.monotonic()
        process = subprocess.run(command, input=wire({"agent_input": value}), cwd=source_root,
            capture_output=True, timeout=60)
        result = strict_json(process.stdout)
        artifact = directory / (run_id + ".json")
        if not artifact.is_file():
            raise TransitionRefusal(None)
        raw = artifact.read_bytes()
        if len(raw) > MAX_FRAME:
            raise ValueError("durable artifact bound")
        compressed = zlib.compress(raw)
        if len(compressed) > 1024 * 1024:
            raise ValueError("retained artifact bound")
        retained = {"schema": "syn-agent.retained-durable/v1", "codec": "zlib+base64url",
            "sha256": digest(raw), "byte_length": len(raw),
            "payload": base64.urlsafe_b64encode(compressed).rstrip(b"=").decode(),
            "source_hash": result["source_hash"], "history_hash": result["history_hash"],
            "persistence": "CANONICAL_DURABLE_ARTIFACT", "elapsed_seconds": time.monotonic() - start}
        if process.returncode:
            raise TransitionRefusal(retained)
        if result["status"] != "COMPLETED" or len(result["output_delta"]) != 1:
            raise ValueError("incomplete Syn transition")
        # print() in the current Syn CLI renders structured values as literals.
        # literal_eval parses data only; it cannot execute code or call functions.
        output = ast.literal_eval(result["output_delta"][0])
        if type(output) is not dict or output.get("schema") != "syn-agent.transition-result/v2":
            raise ValueError("unknown transition result")
        return output, retained


def execute(request, args):
    from synapse.worker.local_edits import parse_local_edit_command, LOCAL_EDIT_COMMAND, LOCAL_EDIT_PROPOSAL_V1
    model, model_sha = load_model(args.model)
    responses, transitions = [], []
    namespace = model["namespace"]
    mode = model["execution_mode"]
    memory = model["memory"]
    public_task = ""
    selected, selected_decision, failure = None, None, None
    step = 0
    broker = None
    failed_transition = None
    empty = LOCAL_EDIT_COMMAND + wire({"schema_version": LOCAL_EDIT_PROPOSAL_V1, "alternatives": []}).decode()
    event = {"kind": "BEGIN", "step": 0, "invocation_id": request["invocation_id"],
             "task_sha256": request["task"]["sha256"]}
    commands, feedback = model["commands"], model["feedback"]
    try:
        procedures = bound_procedures(model["procedures"], mode, digest(args.policy.read_bytes()))
        task, sources = delivered_sources(request) if mode == "LOCAL" else ({}, [])
        while True:
            # Syn owns memory, feature extraction, learning and the call budget.
            output, artifact = run_transition(args.synapse, args.policy, {
                "schema": "syn-agent.transition/v2", "namespace": namespace, "memory": memory,
                "max_calls": model["max_calls"], "commands": commands, "feedback": feedback, "event": event,
                "procedures": procedures, "explore_every": model["explore_every"],
                "mode": mode, "task": task, "sources": sources,
                "text_format": {"line_feed": "\n", "carriage_return": "\r"}}, len(transitions))
            memory = output["memory"]
            commands, feedback = [], []
            decision = {"step": step, "kind": event["kind"], "action": output["action"],
                "features": output["features"], "score": output["score"], "recalls": output["recalls"],
                "proposal_sha256": event.get("proposal_sha256"), "durable": artifact,
                "review": output["review"], "decision_id": output["decision_id"]}
            transitions.append(decision)
            if output["action"] == "RETAIN_LOCAL":
                if mode != "LOCAL" or event["kind"] != "BEGIN":
                    raise ValueError("unexpected local preparation")
                event = {"kind": "LOCAL_READY", "step": 0, "invocation_id": request["invocation_id"],
                    "task_sha256": request["task"]["sha256"], "candidate": output["candidate"],
                    "proposal_sha256": digest(wire(output["candidate"]))}
                continue
            if output["action"] == "SUBMIT_LOCAL":
                if (mode != "LOCAL" or event["kind"] != "LOCAL_READY"
                        or output["candidate"] != event["candidate"]
                        or digest(wire(output["candidate"])) != event["proposal_sha256"]):
                    raise ValueError("local candidate binding mismatch")
                selected = output["candidate"]
                selected_decision = {k: v for k, v in decision.items() if k != "durable"}
                break
            if output["action"] == "SUBMIT":
                if mode != "BROKER":
                    raise ValueError("model proposal outside broker mode")
                selected, selected_decision = content, {k: v for k, v in decision.items() if k != "durable"}
                break
            if output["action"] == "ABSTAIN":
                selected = empty if mode == "BROKER" else None
                break
            if mode != "BROKER" or output["action"] != "CALL_MODEL" or step >= 3:
                raise ValueError("transport call ceiling")
            if broker is None:
                broker = Broker()
                conversation, _ = broker.call("GET", "/synapse/conversation")
                messages, correction = conversation["messages"], conversation["correction"]
                public_task = messages[1]["content"]
            body, logical = broker.call("POST", "/v1/chat/completions", {"model": broker.model, "messages": messages})
            responses.append({"logical_call_id": logical, "usage": body.get("usage")})
            reply = body["choices"][0]["message"]
            content = reply.get("content")
            if type(content) is not str:
                raise ValueError("nontext model reply")
            messages = messages + [reply, correction]
            step += 1
            event = {"kind": "INVALID", "step": step, "invocation_id": request["invocation_id"],
                     "task_sha256": request["task"]["sha256"], "proposal_sha256": digest(content.encode()),
                     "public_task": public_task}
            if content.strip() == "COMPLETE":
                event["kind"] = "EMPTY"
            else:
                try:
                    proposal = parse_local_edit_command(content)
                except (ValueError, TypeError):
                    proposal = None
                if proposal is not None:
                    event.update(kind="PROPOSAL" if proposal["alternatives"] else "EMPTY", proposal=proposal)
    except (ValueError, KeyError, TypeError, RuntimeError, OSError, subprocess.SubprocessError) as error:
        failure = str(error) if str(error).startswith(("broker_status_", "syn_transition_", "canonical_restore_")) else type(error).__name__
        if isinstance(error, TransitionRefusal):
            failed_transition = error.retained
    state = {"schema": "syn-agent.execution/v3", "namespace": namespace, "model_sha256": model_sha,
        "task_sha256": request["task"]["sha256"], "memory": memory, "transitions": transitions,
        "selected": selected_decision, "max_calls": model["max_calls"],
        "procedures": model["procedures"], "explore_every": model["explore_every"], "execution_mode": mode,
        "failed_transition": failed_transition}
    diagnostics = {"response_inventory": {"schema_version": "synapse.agent.response-inventory/v1",
        "worker_profile": "synapse.agent.model-broker/v1", "declared_calls": len(responses), "responses": responses},
        "syn_agent": state}
    if failure:
        diagnostics["failure_code"] = failure
    candidate = {"status": "NO_PATCH", "diff_text": None, "touched_files": [],
        "diagnostics": {"local_edit_proposal": selected, "syn_agent": state},
        "report": {"summary": "LOCAL_EDIT_PROPOSAL", "failure_reason": None}}
    if mode == "LOCAL":
        diagnostics.pop("response_inventory")
        candidate = {"status": "PROPOSED_PATCH" if selected is not None else "NO_PATCH",
            "diff_text": None if selected is None else selected["diff_text"],
            "touched_files": [] if selected is None else selected["touched_files"],
            "diagnostics": {"syn_proposal": selected, "syn_agent": state},
            "report": {"summary": "LOCAL_SYN_PROCEDURE", "failure_reason": None}}
    return response(request, "ERROR" if failure else "COMPLETED", None if failure else candidate, diagnostics, responses, local=mode == "LOCAL")


def response(request, status, candidate, diagnostics, responses=(), *, local=False):
    totals = [item["usage"].get("total_tokens") if type(item["usage"]) is dict else None for item in responses]
    available = bool(responses) and all(type(x) is int and x >= 0 for x in totals)
    return {"schema_version": "synapse.agent.stdio-response/v1", "invocation_id": request["invocation_id"],
        "status": status, "outputs": [] if candidate is None else [{
            "output_schema": "synapse.agent.output.patch-candidate/v1",
            "media_type": "application/vnd.synapse.patch-candidate+json",
            "payload_base64url": base64.urlsafe_b64encode(wire(candidate)).rstrip(b"=").decode()}],
        "usage": {"token_status": "TOOL_REPORTED" if local else "PROVIDER_REPORTED" if available else "UNAVAILABLE",
            "input_tokens": 0 if local else None, "output_tokens": 0 if local else None, "thinking_tokens": 0 if local else None,
            "total_tokens": 0 if local else sum(totals) if available else None, "thinking_included": False, "diagnostics": {}},
        "diagnostics": diagnostics, "report": {"summary": None, "failure_reason": diagnostics.get("failure_code")}}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--synapse", type=Path, required=True)
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    args = parser.parse_args()
    length = int.from_bytes(read_exact(4), "big")
    if not 0 < length <= MAX_FRAME:
        raise ValueError("frame limit")
    request = strict_json(read_exact(length))
    if request.get("schema_version") != "synapse.agent.stdio-request/v1":
        raise ValueError("unknown request")
    try:
        bound_channel(request["task"])
        bound_channel(request["local_information"])
        if (request["information_policy"] != "LOCAL_ONLY" or request["required_capabilities"] != ["repository.edit"]
                or request["required_output_profile"] != "synapse.agent.output.patch-candidate/v1"):
            raise ValueError("unsupported invocation contract")
        result = execute(request, args)
    except Exception:
        result = response(request, "ERROR", None, {"failure_code": "INPUT_OR_RUNTIME_REFUSED"})
    raw = wire(result)
    if len(raw) > MAX_FRAME:
        raise ValueError("output frame limit")
    sys.stdout.buffer.write(len(raw).to_bytes(4, "big") + raw)
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
