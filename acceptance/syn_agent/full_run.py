"""Only full CLI runs: connect -> learn -> run -> approve -> terminal -> resume.

No direct interpreter, VM, execution-port, publisher, planner, court or oracle
calls. Imports from Synapse below construct/serialize operator input data.
The remote provider is controlled; the real change oracle executes checks.
"""

import argparse
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time


def write(path, value):
    path.write_text(json.dumps(value, sort_keys=True, indent=2, default=str), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synapse", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--agent", type=Path, default=Path(__file__).resolve().parents[2] / "agents/syn_coding")
    parser.add_argument("--model", type=Path)
    parser.add_argument("--scenario", choices=("success", "wrong", "oracle-reject", "correction", "empty", "http-error", "decline", "new-task", "transfer", "transfer-reverse", "transfer-repeat", "recurrence"), default="success")
    parser.add_argument("--variant", choices=("training", "heldout", "different-old", "ambiguous", "overlap", "unicode", "no-newline", "multi-covered", "multi-missing"), default="training")
    args = parser.parse_args()
    source, root, agent = args.synapse.resolve(), args.root.resolve(), args.agent.resolve()
    root.mkdir(parents=True, exist_ok=False)
    # Freeze a concrete package per experiment. Later development must not
    # invalidate a previous completed run or its canonical recovery evidence.
    shutil.copytree(agent, root / "admitted-agent", ignore=shutil.ignore_patterns("__pycache__"))
    agent = root / "admitted-agent"
    if args.model is not None:
        shutil.copyfile(args.model, agent / "model.json")
    sys.path[:0] = [str(source), str(agent)]
    os.environ.update(PYTHONPATH=str(source), PYTHONDONTWRITEBYTECODE="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
                      SYNAPSE_ACCEPTANCE_PROVIDER_KEY="acceptance-only",
                      GIT_AUTHOR_DATE="2026-01-01T00:00:00Z", GIT_COMMITTER_DATE="2026-01-01T00:00:00Z")
    from configure import definition
    from acceptance.stage4.stage15.test_provider_capture_acceptance import provider_endpoint
    from acceptance.stage4.stage16._source_inputs import write_learn_input
    from synapse.experiments.applied_verification.gold_runner import GoldRunnerCommandPolicy, GoldRunnerCommandExpectation
    from synapse.experiments.applied_verification.change_oracle import ChangeOracleConfig
    from synapse.experiments.gold.runner.c1_boundary import command_policy_reference
    from synapse.experiments.gold.runner.models import GoldRunConfig, GoldRunBudgets, GoldReplicatePolicy, GoldRunVersions
    from synapse.experiments.gold.runner.vocabulary import FallbackPolicy
    from synapse.experiments.gold.stage10.task_contract import GoverningTaskContract, TASK_CONTRACT_SCHEMA_V3
    from synapse.experiments.gold.stage10.repository_scope import create_repository_scope
    from synapse.experiments.gold.stage10.intent import AcceptanceCriterion, AcceptanceKind, EffectConstraint, EffectDisposition, EffectKind
    from synapse.experiments.gold.contracts import RepositoryRevision, ActorIdentity
    from synapse.experiments.gold.bindings import BINDING_CONTRACT_VERSION_V1
    from synapse.experiments.gold.canonicalization import HashBoundRef, RefKind
    from synapse.experiments.gold.provenance import BuilderRuntimeIdentity, BUILDER_RUNTIME_IDENTITY_V1, OracleObservation, ORACLE_OBSERVATION_V1
    from synapse.experiments.gold.source_verification import canonical, source_ref
    from synapse.version import RUNTIME_VERSION
    calls = []

    def command(argv, *, cwd=source, expected=(0,), structured=False):
        start = time.monotonic()
        result = subprocess.run([str(x) for x in argv], cwd=cwd, capture_output=True, text=True, timeout=1000)
        index = len(calls)
        (root / f"command-{index:02}.stdout").write_text(result.stdout)
        (root / f"command-{index:02}.stderr").write_text(result.stderr)
        calls.append({"argv": [str(x) for x in argv], "cwd": str(cwd), "returncode": result.returncode,
                      "seconds": time.monotonic() - start})
        write(root / "commands.json", calls)
        if result.returncode not in expected:
            raise RuntimeError(f"command {index} failed ({result.returncode}): {result.stdout[-2500:]} {result.stderr[-1500:]}")
        return (json.loads(result.stdout.splitlines()[-1]) if structured else result.stdout), result.returncode

    def cli(*argv, expected=(0,), structured=False):
        return command([sys.executable, "-B", "-m", "synapse", *argv], expected=expected, structured=structured)

    repo, state, run = root / "task-repository", root / "project", root / "run"
    repo.mkdir()
    (repo / "src").mkdir()
    (repo / "tests_local").mkdir()
    task_path = "src/total.py" if args.variant == "heldout" else "src/calc.py"
    task_paths = (task_path, "src/other.py") if args.variant.startswith("multi-") else (task_path,)
    # A second operation and symbol test transfer without rewriting the agent.
    recurrence = args.scenario == "recurrence"
    new_task = args.scenario == "new-task"
    symbol, old, correct = ("multiply", "a - b", "a * b") if new_task else ("add", "a - b", "a + b")
    if args.variant == "heldout":
        symbol = "total"
    if args.variant == "different-old":
        old = "a * b"
    source_text = f"def {symbol}(a, b):\n    return {old}  # PRIVATE_CANARY_6f13b9\n"
    if args.variant == "ambiguous":
        source_text += f"# A second literal: {old}\n"
    if args.variant == "overlap":
        source_text += "# aaa\n"
    if args.variant == "unicode":
        source_text += "# Résultat: сумма; λ\n"
    if args.variant == "no-newline":
        source_text = source_text.rstrip("\n")
    if recurrence:
        if args.variant not in {"training", "heldout"}:
            raise ValueError("unsupported sequence fixture")
        symbol = "forecast_count" if args.variant == "heldout" else "sequence_term"
        rule = "" if args.variant == "heldout" else "# u_j = u_{j-1} * r; u_0 = 1.\n"
        source_text = rule + f"def {symbol}(a, b):\n    raise NotImplementedError\n\n"
    (repo / task_path).write_text(source_text)
    other_text = "def other(a, b):\n    return " + ("a + b" if args.variant == "multi-missing" else old) + "\n"
    if len(task_paths) > 1:
        (repo / "src/other.py").write_text(other_text)
    matrix = [(2, 3, 6), (-2, 3, -6), (0, 0, 0), (4, 3, 12), (-4, -3, 12)] if new_task else [
        (2, 3, 5), (-2, 3, 1), (0, 0, 0), (4, 3, 7), (-4, -3, -7)]
    if recurrence:
        matrix = [(0, 0, 1), (2, 6, 64), (7, 3, 343), (0, 8, 0)]
    module = task_path.removesuffix(".py").replace("/", ".")
    check_code = f'from {module} import {symbol}; assert all({symbol}(a,b)==c for a,b,c in {matrix!r}); print("matrix passed")'
    if len(task_paths) > 1:
        check_code += f'; from src.other import other; assert all(other(a,b)==c for a,b,c in {matrix!r})'
    (repo / "tests_local/test_calc.py").write_text(f"from {module} import {symbol}\ndef test_matrix():\n    assert all({symbol}(a,b)==c for a,b,c in {matrix!r})\n")
    for argv in (["git", "init", "-q"], ["git", "config", "user.name", "Acceptance"],
                 ["git", "config", "user.email", "acceptance@example.invalid"], ["git", "add", "."],
                 ["git", "commit", "-qm", "Initial test source"]):
        command(argv, cwd=repo)
    base = command(["git", "rev-parse", "HEAD"], cwd=repo)[0].strip()
    revision = RepositoryRevision.git_commit(base)
    identities = {"platform_attester_actor": "source-attester", "builder_actor": "source-builder",
        "taint_classifier_authority": "source-classifier", "taint_reviewer_authority": "source-reviewer",
        "supersession_reviewer_authority": "source-supersession", "revocation_reviewer_authority": "source-revocation",
        "lifecycle_writer_actor": "source-lifecycle", "governing_human_authority": "source-operator"}
    declaration = root / "project-declaration.json"
    write(declaration, {"policy_version": "source-policy/v1", "environment_profile_id": "canonical-agent-acceptance",
        "identities": identities, "entitlements": {"scopes": list(task_paths), "capabilities": ["execute", "read"],
                                                     "oracles": ["change-oracle", "source-verifier"]}})
    cli("project", "connect", "--repo", repo, "--state-dir", state, "--declaration", declaration)
    observed_value = -1
    if args.variant == "different-old":
        observed_value = 6
    claim = {"schema_version": "synapse.stage4.gold.source-claim/v1", "operation_id": "learn-calculation",
        "revision": base, "kind": "VERIFICATION_RECIPE", "sources": list(task_paths), "replay_gas_budget": 10000,
        "symbols": [{"path": task_path, "module": module, "qualname": symbol, "symbol_kind": "FUNCTION",
                     "contract_version": BINDING_CONTRACT_VERSION_V1}],
        "recipe": {"command": [sys.executable, "-B", "-c", f'from {module} import {symbol}; print("observed", {symbol}(2,3))'],
            "expectation": {"expected_exit_codes": [0], "expected_nonzero_exit": False,
                "combined_output_contains": [f"observed {observed_value}"], "combined_output_not_contains": [], "timeout_seconds": 10}}}
    if recurrence:
        claim["recipe"]["command"][-1] = (
            f"from {module} import {symbol}\ntry:\n {symbol}(2,3)\n"
            'except NotImplementedError:\n print("observed -1")')
    learn_input = write_learn_input(root, claim)
    publication, _ = cli("project", "learn", "--state-dir", state, "--input", learn_input, structured=True)
    check = (sys.executable, "-B", "-c", check_code)
    statement = f"Repair {task_path}: {symbol}(a,b) must return the {'product' if new_task else 'sum'} of a and b."
    if recurrence:
        role = "common ratio" if args.variant == "heldout" else "parameter"
        statement = (f"Implement {symbol} in {task_path} to return term b of the sequence "
                     f"with first term 1 and {role} a, for nonnegative integers a and b.")
    if args.variant == "heldout":
        statement += " This independent module is used by a different caller."
    if len(task_paths) > 1:
        statement += " Modify src/other.py as well; other(a,b) must return the sum."
    policy = GoldRunnerCommandPolicy(task_id="calculation-fix", instance_id="calculation-1", statement=statement,
        allowed_scope=task_paths, reproduction_command=check,
        reproduction_committed_inputs=(*task_paths, "tests_local/test_calc.py"),
        reproduction_before=GoldRunnerCommandExpectation(expected_exit_codes=(1,), timeout_seconds=10),
        reproduction_after=GoldRunnerCommandExpectation(expected_exit_codes=(0,), timeout_seconds=10),
        baseline_commands=(), acceptance_commands=(check,),
        full_suite_commands=((sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests_local"),),
        commit_message="Apply verified candidate", required_scaffold_paths=(*task_paths, "tests_local/test_calc.py"), task_class="TEST")
    condition = command_policy_reference(policy)
    task = GoverningTaskContract(task_id="calculation-fix", task_statement=statement, repository_revision_sha256=base,
        allowed_scope=create_repository_scope(task_paths), required_capabilities=("repository.edit", "verification.run"),
        target_bindings=(), schema_version=TASK_CONTRACT_SCHEMA_V3,
        effects=tuple(EffectConstraint(f"effect-{i}", EffectDisposition.EXPECTED, EffectKind.PATH_MODIFIED, path, condition) for i, path in enumerate(task_paths)),
        acceptance=(AcceptanceCriterion("acceptance-main", AcceptanceKind.CONTRACT_CONDITION, condition),) + tuple(
            AcceptanceCriterion(f"check-{i}", AcceptanceKind.VERIFICATION_COMMAND, condition, command)
            for i, command in enumerate(policy.acceptance_commands + policy.full_suite_commands)))
    before = subprocess.run(check, cwd=repo, capture_output=True, text=True, timeout=10)
    assert before.returncode == 1
    raw = canonical({"task_contract_ref": task.reference.to_dict(), "returncode": before.returncode,
        "stdout": before.stdout, "stderr": before.stderr, "meaning": "consumer-base-reproduction"})
    observation_ref = source_ref(raw, "source-consumer-precondition/v1")
    files = publication["knowledge"]["files"]
    for ref, content in ((observation_ref, raw), (task.reference, task.canonical_bytes())):
        path = root / ref.sha256
        path.write_bytes(content)
        files.append({"ref": ref.to_dict(), "path": str(path)})
    knowledge = root / "knowledge.json"
    write(knowledge, {"schema_version": "synapse.stage4.gold.knowledge-input/v4", "files": files,
                      "experience_limit": 64, "run_memory_selection": "NONE"})
    identity_raw = f"{RUNTIME_VERSION}\0{BUILDER_RUNTIME_IDENTITY_V1}".encode()
    identity_sha = hashlib.sha256(identity_raw).hexdigest()
    builder = BuilderRuntimeIdentity(schema_version=BUILDER_RUNTIME_IDENTITY_V1,
        builder_actor_identity=ActorIdentity("source-builder"), repository_revision=revision,
        executable_ref=HashBoundRef(kind=RefKind.ARTIFACT, ref_id=identity_sha,
            schema_id="synapse.stage4.gold.runtime-executable/v1", sha256=identity_sha,
            byte_length=len(identity_raw), media_type="application/json"), runtime_version="synapse.stage4.gold-runtime/v1")
    local_agent = json.loads((agent / "model.json").read_text()).get("execution_mode") == "LOCAL"
    config = GoldRunConfig(task_id="calculation-fix", instance_id="calculation-1", base_revision=base,
        provider="syn-weighted", model="syn-local-v1" if local_agent else "gpt-4o-mini",
        oracle_name="synapse.experiments.applied_verification.gold_oracle_binding.GoldChangeOracleBinding",
        environment_kind="TEST", budgets=GoldRunBudgets(maximum_wall_clock_seconds=3600,
            maximum_worker_tokens=100000, replay_gas_budget=10000, replay_cognitive_budget=8), max_attempts=1,
        replicate_policy=GoldReplicatePolicy(group_id="agent-experiment", replicate_count=1, replicate_index=1),
        fallback_policy=FallbackPolicy.FORBIDDEN)
    implementation = command(["git", "rev-parse", "HEAD"])[0].strip()
    versions = GoldRunVersions(specification_version="STAGE11-GOLD-RUN",
        specification_sha256=hashlib.sha256((source / "docs/STAGE11-GOLD-RUN.md").read_bytes()).hexdigest(),
        implementation_revision=implementation, policy_version="agent-command-policy-v1", policy_sha256=condition.sha256)
    oracle_code = f"from {module} import {symbol}; assert {symbol}(100,50)=={5000 if new_task else 150}"
    if len(task_paths) > 1:
        oracle_code += "; from src.other import other; assert other(100,50)==150"
    if recurrence:
        oracle_code = (f"from {module} import {symbol}; "
                       f"assert all({symbol}(x,n)==x**n for x in (0,1,3,17) for n in (0,1,9,70))")
    oracle_check = (sys.executable, "-B", "-c", oracle_code)
    oracle = ChangeOracleConfig(work_dir=root / "oracle", fail_to_pass=(oracle_check,), command_timeout_seconds=60)
    # This is explicit TEST-only operator admission for this experiment, not a
    # fabricated report that the as-yet untested agent passed acceptance.
    admission = root / "experimental-admission.json"
    write(admission, {"purpose": "owner-authorized local experimental execution", "environment": "TEST",
        "production_certification": False, "capabilities": ["repository.edit"], "agent_source": str(agent)})
    replacement = "a * b" if args.scenario == "wrong" else "a + b if a < 10 else 0" if args.scenario == "oracle-reject" else correct
    proposal = "synapse-local-edit " + json.dumps({"schema_version": "synapse.worker.local-edit-proposal/v1",
        "alternatives": [{"edits": [{"path": task_path, "old": old, "new": replacement}]}]})
    replies = (["invalid answer", proposal] if args.scenario == "correction" else ["COMPLETE"] if args.scenario == "empty" else [proposal])
    if args.scenario.startswith("transfer"):
        invalid_proposal = "synapse-local-edit " + json.dumps({"schema_version": "synapse.worker.local-edit-proposal/v1",
            "alternatives": [{"edits": [{"path": task_path, "old": old, "new": correct + " if a < 10 else 0"}]}]})
        replies = [invalid_proposal, proposal]
        if args.scenario == "transfer-reverse":
            replies.reverse()
        if args.scenario == "transfer-repeat":
            replies = [invalid_proposal]
    if recurrence:
        replies = ["NO_MODEL_ALLOWED"]
    input_path = root / "experiment.json"
    write(root / "supplied-replies.json", replies)
    with provider_endpoint(commands=replies, first_status=503 if args.scenario == "http-error" else 200) as (endpoint, requests):
        admitted = definition(synapse_root=source, agent_root=agent,
            model_path=(agent / "model.json").resolve(), evidence_path=admission,
            endpoint=endpoint, credential_env="SYNAPSE_ACCEPTANCE_PROVIDER_KEY")
        write(input_path, {"schema_version": "synapse.stage4.gold.experiment-input/v4", "run_id": root.name,
            "config": config.to_dict(), "versions": versions.to_dict(), "task_contract": task.to_dict(),
            "command_policy": asdict(policy), "actor_namespace": "source-consumer",
            "agents": {"schema_version": "synapse.agent.configuration/v1", "profiles": [admitted], "preferred_profiles": []},
            "oracle": asdict(oracle), "replay_profile": "pure-cvm/v1", "knowledge_path": str(knowledge),
            "observation": {"builder": builder.to_dict(), "base_revision": revision.to_dict(),
                "task_contract_ref": task.reference.to_dict(),
                **{field: claim[field] for field in ("policy_inputs", "environment_inputs", "tool_inputs")},
                "source_refs": [observation_ref.to_dict()], "verification_refs": [observation_ref.to_dict()],
                "oracle_observation": OracleObservation(ORACLE_OBSERVATION_V1, ActorIdentity("source-consumer-oracle"),
                                                       revision, task.reference, observation_ref).to_dict()}})
        pending, code = cli("project", "run", "--state-dir", state, "--input", input_path, "--run-dir", run,
                            expected=(3,), structured=True)
        assert not requests
        write(root / "pending.json", pending)
        # All actions concern only this invented disposable fixture. The user
        # has already authorized full canonical acceptance including approval.
        completed, _ = cli("approve", pending["request_path"], "--store", run / "approvals", "--resume-run", run, structured=True)
        write(root / "terminal.json", completed)
        count = len(requests)
        resumed, _ = cli("project", "resume", "--run-dir", run, structured=True)
        write(root / "resumed.json", resumed)
        write(root / "provider-requests.json", requests)
        assert len(requests) == count
        assert resumed == completed
        assert "PRIVATE_CANARY_6f13b9" not in json.dumps(requests)
        assert (repo / task_path).read_text() == source_text
        if len(task_paths) > 1:
            assert (repo / "src/other.py").read_text() == other_text
        assert command(["git", "status", "--porcelain"], cwd=repo)[0] == ""
        summary = {"scenario": args.scenario, "status": completed["status"], "outcome": completed["outcome_status"],
            "provider_calls": count, "resume_unchanged": True, "private_canary_absent": True,
            "task_worktree_unchanged": True, "implementation_revision": implementation}
        write(root / "summary.json", summary)
        print(json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
