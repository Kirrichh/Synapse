"""Bind this external agent to an operator's Gold input; never run it directly."""

import argparse
import json
import os
from pathlib import Path
import site
import sys


def definition(*, synapse_root, agent_root, model_path, evidence_path, endpoint, credential_env,
               provider_model="gpt-4o-mini", effect_classes=("PATH_MODIFIED",)):
    from synapse.agents.configuration import capture_definition
    from synapse.agents.contracts import AgentProfile, AgentTransportKind, LocalInformationPolicy
    from synapse.agents.model_broker import MODEL_BROKER_PROFILE
    from synapse.agents.outputs import PATCH_CANDIDATE_OUTPUT_V1
    from synapse.agents.policy import IsolationKind, ResourceBudget, RuntimePolicy
    from synapse.worker.local_edits import LOCAL_EDIT_PROFILE_V6
    settings = json.loads(model_path.read_text(encoding="utf-8"))
    mode = settings.get("execution_mode", "BROKER")
    if mode not in {"BROKER", "LOCAL"}:
        raise ValueError("unknown agent execution mode")
    if not effect_classes or set(effect_classes) != {"PATH_MODIFIED"}:
        raise ValueError("this agent supports existing-file modifications only")
    profile = AgentProfile(profile_id="syn-weighted-coding-v2", agent_id="syn-weighted-coding", agent_version="0.2.0",
        adapter_id="synapse-stdio", adapter_version="1", transport=AgentTransportKind.STDIO,
        capabilities=("repository.edit",), accepted_media_types=(), output_profiles=(PATCH_CANDIDATE_OUTPUT_V1,),
        local_information_policy=LocalInformationPolicy.LOCAL_ONLY, effect_classes=effect_classes,
        provider_name="syn-weighted", model_name=provider_model if mode == "BROKER" else "syn-local-v1",
        runtime_policy=RuntimePolicy(isolation=IsolationKind.TRUSTED_PROCESS, network="LOCAL_BROKER" if mode == "BROKER" else "NONE", writable_workspace=False),
        resource_limits=ResourceBudget(timeout_seconds=180, cpu_seconds=120, memory_bytes=1024**3, process_limit=8))
    native = {"command": [sys.executable, "-B", str(agent_root / "stdio_agent.py"), "--synapse", str(synapse_root),
        "--policy", str(agent_root / "agent.syn"), "--model", str(model_path)],
        "environment": {"PYTHONPATH": os.pathsep.join((str(synapse_root), site.getusersitepackages())),
                        "PYTHONDONTWRITEBYTECODE": "1"}}
    if mode == "BROKER":
        if not endpoint or not credential_env:
            raise ValueError("broker mode requires an explicit provider binding")
        native.update(protocol=LOCAL_EDIT_PROFILE_V6,
            model_access={"profile": MODEL_BROKER_PROFILE, "model": provider_model, "endpoint": endpoint,
                          "credential_env": credential_env, "timeout_seconds": 40})
    files = [*agent_root.glob("*.py"), agent_root / "agent.syn", model_path,
             *sorted((synapse_root / "synapse").rglob("*.py"))]
    return capture_definition(factory="stdio", profile=profile, native=native, distributions=("cryptography",),
        runtime_files=tuple(str(p.resolve()) for p in files), evidence_paths=(evidence_path,), capabilities=("repository.edit",))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synapse", required=True, type=Path)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--model", type=Path, default=Path(__file__).parent / "model.json")
    parser.add_argument("--admission-evidence", required=True, type=Path)
    parser.add_argument("--endpoint")
    parser.add_argument("--credential-env")
    parser.add_argument("--provider-model", default="gpt-4o-mini")
    args = parser.parse_args()
    sys.path.insert(0, str(args.synapse.resolve()))
    value = json.loads(args.input.read_text())
    if value["schema_version"] != "synapse.stage4.gold.experiment-input/v4":
        raise ValueError("requires an existing Gold v4 declaration")
    value["agents"] = {"schema_version": "synapse.agent.configuration/v1", "preferred_profiles": [], "profiles": [
        definition(synapse_root=args.synapse.resolve(), agent_root=Path(__file__).parent.resolve(),
            model_path=args.model.resolve(), evidence_path=args.admission_evidence.resolve(), endpoint=args.endpoint,
            credential_env=args.credential_env, provider_model=args.provider_model,
            effect_classes=tuple(sorted({e["kind"] for e in value["task_contract"]["effects"]
                                         if e["disposition"] == "EXPECTED"})))]}
    settings = json.loads(args.model.read_text(encoding="utf-8"))
    value["config"].update(provider="syn-weighted", model="syn-local-v1" if settings.get("execution_mode") == "LOCAL" else args.provider_model)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, sort_keys=True, indent=2)


if __name__ == "__main__":
    main()
