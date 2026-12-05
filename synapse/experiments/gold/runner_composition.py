"""Single production composition for one multi-attempt Gold run.

This root binds one run-record coordinator, one sealed Stage 10 composition,
one exact C1 boundary, and one coherent attempt-input port to the controller.
It does not accept phase callbacks, worker-result sources, transports, or a
second knowledge predicate.
"""

from __future__ import annotations

from pathlib import Path

from synapse.experiments.gold.admission_journal import FileSnapshotFence
from synapse.experiments.gold.stage10_composition import (
    Stage10ProductionComposition,
    require_stage10_production_composition,
)

from .runner.attempt_inputs import AttemptInputsPort, require_attempt_inputs_port
from .runner.attempt_plan import GoldAttemptPlanProfile
from .runner.c1_boundary import C1AttemptBoundary
from .runner.controller import GoldRunController
from .runner.controller_recovery import (
    AttemptPhaseMaterializer,
    require_attempt_phase_materializer,
)
from .runner.models import GoldRunConfig, GoldRunManifest
from .runner.records import RunRecordStore
from .runner.run_recovery import RunRecordRecovery
from .runner.vocabulary import GoldRunFailureCode, GoldRunViolation


_RUN_COMPOSITION_SEAL = object()


def _fail(code: GoldRunFailureCode, detail: str) -> GoldRunViolation:
    return GoldRunViolation(code, detail)


class GoldRunProductionComposition:
    """Immutable identity snapshot for the only controller construction path."""

    __slots__ = (
        "_manifest",
        "_controller",
        "_run_root",
        "_record_store",
        "_record_recovery",
        "_run_record_fence",
        "_stage10_composition",
        "_c1_boundary",
        "_attempt_inputs",
        "_attempt_materializer",
        "_identity_snapshot",
        "_trusted_seal",
    )

    def __new__(cls, *args: object, **kwargs: object) -> GoldRunProductionComposition:
        raise TypeError("GoldRunProductionComposition is factory-created")

    @property
    def manifest(self) -> GoldRunManifest:
        return self._manifest

    @property
    def controller(self) -> GoldRunController:
        return self._controller

    @property
    def run_root(self) -> Path:
        return self._run_root

    @property
    def record_store(self) -> RunRecordStore:
        return self._record_store

    @property
    def record_recovery(self) -> RunRecordRecovery:
        return self._record_recovery

    @property
    def stage10_composition(self) -> Stage10ProductionComposition:
        return self._stage10_composition

    def execute(self):
        """Drive or resume the bound run through its controller."""

        return require_gold_run_composition(self).controller.execute()

    def __setattr__(self, name: str, value: object) -> None:
        raise TypeError("GoldRunProductionComposition is immutable")

    def __delattr__(self, name: str) -> None:
        raise TypeError("GoldRunProductionComposition is immutable")


def _validate_cross_owner_bindings(
    *,
    run_root: Path,
    manifest: GoldRunManifest,
    c1_boundary: C1AttemptBoundary,
    run_record_fence: FileSnapshotFence,
    stage10_composition: Stage10ProductionComposition,
) -> None:
    config = manifest.config
    if (
        config.provider != stage10_composition.worker_identity[0]
        or c1_boundary.environment_kind != config.environment_kind
        or c1_boundary.command_policy.task_id != config.task_id
        or c1_boundary.command_policy.instance_id != config.instance_id
        or c1_boundary.oracle_identity != config.oracle_name
        or c1_boundary.writer.run_root != run_root
        or c1_boundary.writer.repo_root != c1_boundary.repo_root
    ):
        raise _fail(
            GoldRunFailureCode.C1_BOUNDARY_MISMATCH,
            "C1 boundary or closed worker provider differs from frozen config",
        )
    worker_model = stage10_composition.worker_identity[1]
    if worker_model is None or worker_model != config.model:
        raise _fail(
            GoldRunFailureCode.AUTHORITY_MISMATCH,
            "Stage 10 worker model differs from the frozen run configuration",
        )
    stage10_fence = stage10_composition.record_store.mutation_fence
    if stage10_fence.coordinator_id() == run_record_fence.coordinator_id():
        raise _fail(
            GoldRunFailureCode.AUTHORITY_MISMATCH,
            "run records and Stage 10 records require independent coordinators",
        )


def create_gold_run_composition(
    *,
    run_root: Path,
    verification_profile: GoldAttemptPlanProfile,
    manifest: GoldRunManifest,
    c1_boundary: C1AttemptBoundary,
    run_record_fence: FileSnapshotFence,
    attempt_inputs: AttemptInputsPort,
    stage10_composition: Stage10ProductionComposition,
    reusable_authority=None,
    publisher=None,
) -> GoldRunProductionComposition:
    """Construct the sole exact production controller graph.

    Validation and construction remain one linear factory so no partially
    assembled graph can escape between owner bindings or bypass the final
    sealed identity check.
    """

    if type(run_root) is not type(Path()):
        raise _fail(GoldRunFailureCode.TYPE_MISMATCH, "run root must be exact")
    if type(manifest) is not GoldRunManifest:
        raise _fail(GoldRunFailureCode.TYPE_MISMATCH, "manifest must be exact")
    manifest.validate_identity()
    if type(manifest.config) is not GoldRunConfig:
        raise _fail(GoldRunFailureCode.TYPE_MISMATCH, "manifest config must be exact")
    if type(c1_boundary) is not C1AttemptBoundary:
        raise _fail(GoldRunFailureCode.TYPE_MISMATCH, "C1 boundary must be exact")
    if type(run_record_fence) is not FileSnapshotFence:
        raise _fail(
            GoldRunFailureCode.TYPE_MISMATCH,
            "run record fence must be the exact file coordinator",
        )
    inputs = require_attempt_inputs_port(attempt_inputs)
    stage10 = require_stage10_production_composition(stage10_composition)
    _validate_cross_owner_bindings(
        run_root=run_root,
        manifest=manifest,
        c1_boundary=c1_boundary,
        run_record_fence=run_record_fence,
        stage10_composition=stage10,
    )

    record_store = RunRecordStore(
        run_root,
        mutation_fence=run_record_fence,
    )
    record_recovery = RunRecordRecovery(
        store=record_store,
        fence=run_record_fence,
    )
    attempt_materializer = AttemptPhaseMaterializer(
        verification_profile=verification_profile,
        reusable_authority=reusable_authority, publisher=publisher,
        manifest=manifest,
        boundary=c1_boundary,
        stage10_record_store=stage10.record_store,
        worker_adapter=stage10.worker_adapter,
        run_root=run_root,
    )
    controller = GoldRunController(
        manifest=manifest,
        record_recovery=record_recovery,
        attempt_inputs=inputs,
        attempt_materializer=attempt_materializer,
        run_root=run_root,
    )
    result = object.__new__(GoldRunProductionComposition)
    fields = {
        "_manifest": manifest,
        "_controller": controller,
        "_run_root": run_root,
        "_record_store": record_store,
        "_record_recovery": record_recovery,
        "_run_record_fence": run_record_fence,
        "_stage10_composition": stage10,
        "_c1_boundary": c1_boundary,
        "_attempt_inputs": inputs,
        "_attempt_materializer": attempt_materializer,
        "_identity_snapshot": (
            manifest,
            controller,
            run_root,
            record_store,
            record_recovery,
            run_record_fence,
            stage10,
            c1_boundary,
            inputs,
            attempt_materializer,
        ),
        "_trusted_seal": _RUN_COMPOSITION_SEAL,
    }
    for name, item in fields.items():
        object.__setattr__(result, name, item)
    return require_gold_run_composition(result)


def require_gold_run_composition(value: object) -> GoldRunProductionComposition:
    """Refuse a forged composition or any changed concrete binding."""

    if (
        type(value) is not GoldRunProductionComposition
        or getattr(value, "_trusted_seal", None) is not _RUN_COMPOSITION_SEAL
    ):
        raise _fail(
            GoldRunFailureCode.TYPE_MISMATCH,
            "an exact sealed run composition is required",
        )
    snapshot = getattr(value, "_identity_snapshot", None)
    current = (
        value._manifest,
        value._controller,
        value._run_root,
        value._record_store,
        value._record_recovery,
        value._run_record_fence,
        value._stage10_composition,
        value._c1_boundary,
        value._attempt_inputs,
        value._attempt_materializer,
    )
    if type(snapshot) is not tuple or len(snapshot) != len(current) or any(
        original is not bound for original, bound in zip(snapshot, current)
    ):
        raise _fail(
            GoldRunFailureCode.AUTHORITY_MISMATCH,
            "run composition identity changed",
        )
    value.manifest.validate_identity()
    require_stage10_production_composition(value.stage10_composition)
    require_attempt_phase_materializer(
        value._attempt_materializer,
        manifest=value.manifest,
        run_root=value.run_root,
    )
    if (
        value.record_recovery.store is not value.record_store
        or value.record_recovery.fence is not value._run_record_fence
        or value.record_store.record_root != value.run_root / "run-records"
    ):
        raise _fail(
            GoldRunFailureCode.AUTHORITY_MISMATCH,
            "run store, recovery, fence, and root bindings differ",
        )
    _validate_cross_owner_bindings(
        run_root=value.run_root,
        manifest=value.manifest,
        c1_boundary=value._c1_boundary,
        run_record_fence=value._run_record_fence,
        stage10_composition=value.stage10_composition,
    )
    return value


def compose_frozen_gold_run(inputs, *, accounting=None) -> GoldRunProductionComposition:
    """Bind the existing controller graph from the manifest's frozen inputs."""
    from .contracts import ActorIdentity, AuthorityIdentity, RepositoryRevision
    from .knowledge_environment import read_gold_project_declaration, open_gold_project
    from .run_attempt_world import ProjectAttemptWorlds
    from .run_inputs import FrozenGoldInputs
    from .runner.attempt_input_source import GoldAttemptInputSource
    from .runner.attempt_plan import GoldAttemptPlanProfile
    from .runner.attempt_worktree import GitAttemptWorktrees
    from .runner.c1_boundary import compose_c1_boundary, command_policy_from_payload, command_policy_reference
    from .stage10.approval import RunApprovalPolicy
    from .stage10.task_contract import GoverningTaskContract
    from .stage10.intent import AcceptanceKind, EffectDisposition, EffectKind
    from .stage10_composition import create_stage10_production_composition
    import re

    if type(inputs) is not FrozenGoldInputs:
        raise _fail(GoldRunFailureCode.TYPE_MISMATCH, "run inputs must be exact frozen data")
    data = inputs.data
    declaration = data["declaration"]
    manifest = inputs.manifest
    if "agent_selection" not in data:
        # Runs frozen with the retired built-in worker stay readable as records;
        # their agent no longer exists, so they cannot dispatch or resume.
        raise _fail(GoldRunFailureCode.CONFIG_INVALID,
                    "historical worker declarations are not executable; start a run with an admitted agent profile")
    root, repo = Path(data["run_root"]), Path(data["repo_root"])
    inputs.verify_runtime(root)
    if root.resolve().is_relative_to(repo.resolve()):
        raise _fail(GoldRunFailureCode.CONFIG_INVALID, "run state and operator approvals must be outside the worker repository")
    project = read_gold_project_declaration(Path(data["project_state_root"]))
    task = GoverningTaskContract.from_dict(declaration["task_contract"])
    policy = command_policy_from_payload(declaration["command_policy"])
    if (
        task.task_id != manifest.config.task_id or policy.task_id != task.task_id
        or task.task_statement != policy.statement
        or task.repository_revision_sha256 != manifest.config.base_revision
        or tuple(policy.allowed_scope) != task.allowed_scope.entries
        or project.repo_root != repo
    ):
        raise _fail(GoldRunFailureCode.CONFIG_INVALID, "governing task, project and C1 boundaries differ")
    verification_ref = command_policy_reference(policy)
    if any(item.condition_ref != verification_ref for item in task.acceptance) or any(item.verification_ref != verification_ref for item in task.effects):
        raise _fail(GoldRunFailureCode.CONFIG_INVALID, "task verification is not bound to the exact C1 policy")
    expected = tuple(item for item in task.effects if item.disposition is EffectDisposition.EXPECTED)
    # A controlled change may modify several explicit task targets atomically.
    # The C1 owner applies one exact patch; Stage 12 checks every required path.
    # Historical task profiles retain their single-target execution contract.
    from .stage10.task_contract import TASK_CONTRACT_SCHEMA_V3
    from .task_targets import MAX_TARGET_PATHS
    command_criteria = tuple(item for item in task.acceptance
                             if item.kind is AcceptanceKind.VERIFICATION_COMMAND)
    if command_criteria and (
        task.schema_version != TASK_CONTRACT_SCHEMA_V3
        or "verification.run" not in task.required_capabilities
        or tuple(item.argv for item in command_criteria) != policy.acceptance_commands + policy.full_suite_commands
    ):
        raise _fail(GoldRunFailureCode.CONFIG_INVALID,
                    "task verification steps must cover the exact ordered C1 acceptance and full-suite commands")
    effect_paths = {item.subject_path for item in expected}
    # A controlled change may modify several explicit task targets atomically,
    # and may also create files at paths declared as PATH_CREATED targets: the
    # scope still has to enumerate every effect path exactly, C1 still applies
    # one exact patch, and Stage 12 still checks every required path (creation
    # included, against its "A" change code).
    if (not expected or len(expected) > MAX_TARGET_PATHS
        or task.schema_version != TASK_CONTRACT_SCHEMA_V3 and len(expected) != 1
        or any(item.kind not in (EffectKind.PATH_MODIFIED, EffectKind.PATH_CREATED)
               or item.subject_path is None for item in expected)
        or len(effect_paths) != len(expected)
        or task.allowed_scope.entries != tuple(sorted(effect_paths))
        or any(item.kind not in (AcceptanceKind.CONTRACT_CONDITION, AcceptanceKind.VERIFICATION_COMMAND)
               for item in task.acceptance)
        or any(item.disposition is EffectDisposition.FORBIDDEN and (
            item.kind not in (EffectKind.PATH_CREATED, EffectKind.PATH_DELETED)
            or item.subject_path not in effect_paths
        ) for item in task.effects)):
        raise _fail(GoldRunFailureCode.CONFIG_INVALID, "controlled edit requires bounded exact modification targets and C1 verification")
    targets = inputs.resolve_targets()
    target_paths = {item.path for item in targets}
    if any(item.subject_path is not None and item.subject_path not in target_paths for item in task.effects):
        raise _fail(GoldRunFailureCode.CONFIG_INVALID, "task effect names an unresolved target")
    namespace = declaration["actor_namespace"]
    if type(namespace) is not str or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,47}", namespace) is None:
        raise _fail(GoldRunFailureCode.CONFIG_INVALID, "actor namespace must be explicit and bounded")
    if declaration["replay_profile"] != "pure-cvm/v1":
        raise _fail(GoldRunFailureCode.CONFIG_INVALID, "unknown frozen replay profile")
    human = project.identities.governing_human_authority
    if human is None:
        raise _fail(GoldRunFailureCode.CONFIG_INVALID, "connected project has no governing operator")
    from .agent_selection import select_coding_agent
    # The run's capture owner is handed to the agent runtime; the agent
    # never opens its own accounting.
    _, agent_registry = select_coding_agent(declaration, selected=data["agent_selection"],
                                            context={"model_accounting": accounting})
    from .stage10.context_codec import encode_canonical
    from .source_snapshot import SOURCE_SNAPSHOT_V2, SOURCE_SNAPSHOT_V3
    from synapse.worker.local_edits import (AUTOMATIC_MEMORY, CHECKED_PARTIAL_PATCH, FULL_POSITIVE_FEEDBACK,
                                            LOCAL_EDIT_PROFILE_V6, LOCAL_EDIT_PROFILES, PROTOCOL_CAPABILITIES)
    # Run decisions come from Synapse's declared protocol, never from an agent's name.
    # A registry agent that returns ready patch candidates declares no protocol
    # and keeps every capability; one that proposes local edits is interpreted.
    from synapse.agents.registry import local_edit_protocol
    protocol = local_edit_protocol(agent_registry.adapters[0])
    capabilities = (PROTOCOL_CAPABILITIES[LOCAL_EDIT_PROFILE_V6] if protocol is None
                    else PROTOCOL_CAPABILITIES.get(protocol, frozenset()))
    profile = GoldAttemptPlanProfile(
        task_contract=task, target_records=targets, repository_root=repo,
        procedural_planning_required="planning_profile" in data,
        target_resolution=encode_canonical(data["target_resolution"]) if "target_resolution" in data else None,
        replayed_feedback_required=data.get("source_snapshot", {}).get("schema_version") in {SOURCE_SNAPSHOT_V2, SOURCE_SNAPSHOT_V3},
        full_positive_feedback_required=FULL_POSITIVE_FEEDBACK in capabilities,
        intent_proposer=ActorIdentity(f"{namespace}.intent-proposer"), intent_source_actor=ActorIdentity(f"{namespace}.task-source"),
        plan_proposer=ActorIdentity(f"{namespace}.plan-proposer"), plan_source_actor=ActorIdentity(f"{namespace}.plan-source"),
        executor=ActorIdentity(f"{namespace}.executor"), reviewer_authority=AuthorityIdentity(f"{namespace}.plan-reviewer"),
        governing_human_authority=human, policy_version=manifest.versions.policy_version,
        approval_policy=RunApprovalPolicy(run_manifest_sha256=manifest.manifest_sha256,
                                          governing_human_authority=human, store_root=root / "approvals"),
    )
    from .stage15.worker_accounting import WorkerAccounting, selected_model_access
    if selected_model_access(data) is not None:
        if (type(accounting) is not WorkerAccounting or accounting.store.run_id != manifest.run_id.value
                or accounting.store.root != root / "stage15" / "capture"):
            raise _fail(GoldRunFailureCode.CONFIG_INVALID, "the canonical action must bind the frozen accounting owner")
    elif accounting is not None:
        raise _fail(GoldRunFailureCode.CONFIG_INVALID, "an agent without model access cannot acquire an accounting profile")
    stage10_root = root / "stage10"
    stage10_root.mkdir(exist_ok=True)
    stage10 = create_stage10_production_composition(
        record_root=stage10_root / "records", mutation_fence=FileSnapshotFence(stage10_root / "coordinator"),
        agent_registry=agent_registry,
        # The protocol only permits these routes; Synapse decides and executes them.
        local_edit_profile=protocol if protocol in LOCAL_EDIT_PROFILES else None,
        memory_profile=(LOCAL_EDIT_PROFILE_V6 if protocol is None else protocol) if AUTOMATIC_MEMORY in capabilities else None,
    )
    from .stage12.reusable import ReusableVerificationAuthority
    reusable_project = open_gold_project(Path(data["project_state_root"]), trusted_heads=data["trusted_heads"])
    reusable_authority = ReusableVerificationAuthority(
        repository_root=repo, environment_profile_id=project.environment_profile_id,
        authority_handle=reusable_project.authority_handle, library=reusable_project.library,
        attestation_store=reusable_project.attestation_store, lifecycle_store=reusable_project.lifecycle_store,
        admission_journal=reusable_project.admission_journal, fence=reusable_project.fence,
        source_run_store=RunRecordStore(root, mutation_fence=FileSnapshotFence(root / "run-coordinator")),
        compatibility_history=reusable_project.compatibility_history,
    )
    from .stage13.publication import PublicationAuthority
    from .stage13.publication_store import PublicationStore
    from .knowledge_environment import _builder_runtime_identity
    publisher = PublicationStore(root=Path(data["project_state_root"]) / "publications",
        authority=PublicationAuthority(stores=reusable_authority, taint_store=reusable_project.taint_store,
            builder=_builder_runtime_identity(project),
            retain_checked_partial_patch=CHECKED_PARTIAL_PATCH in capabilities,
            source_actors=(profile.intent_proposer, profile.intent_source_actor, profile.plan_proposer,
                           profile.plan_source_actor, profile.executor)))
    source_origin = None
    if "source_snapshot" in data:
        from .source_snapshot import source_snapshot_reference
        from .source_verification import source_ref
        source_origin = {"path": str(root / "experiment.json"),
            "ref": source_ref(inputs.canonical_bytes, data["schema_version"]).to_dict(),
            "snapshot_ref": source_snapshot_reference(data["source_snapshot"]).to_dict()}
    from functools import partial
    from .stage13.reuse import read_replayed_execution_feedback
    boundary = compose_c1_boundary(repo_root=repo, run_root=root, command_policy=policy,
        oracle_config=declaration["oracle"], environment_kind=manifest.config.environment_kind)
    return create_gold_run_composition(
        verification_profile=profile, reusable_authority=reusable_authority, publisher=publisher,
        run_root=root, manifest=manifest,
        c1_boundary=boundary,
        run_record_fence=FileSnapshotFence(root / "run-coordinator"), stage10_composition=stage10,
        attempt_inputs=GoldAttemptInputSource(
            worlds=ProjectAttemptWorlds(inputs=inputs, task_contract=task), plan_profile=profile,
            source_experience_origin=source_origin,
            replay_feedback_reader=partial(read_replayed_execution_feedback,
                publisher=publisher, profile=profile, boundary=boundary) if profile.replayed_feedback_required else None,
            worktrees=GitAttemptWorktrees(source_repo=repo, worktree_root=root / "worker-worktrees"),
        ),
    )


def _operator_no_candidate_details(store, result):
    """Project the already validated C1 checkpoints, not the mutable JSONL log."""
    from .canonicalization import HashBoundRef
    from .runner.c1_boundary import GOLD_NO_CANDIDATE, c1_no_candidate_detail, restore_c1_authority_receipt
    from .runner.records import RecordKind
    from .runner.run_progress import AttemptProgressPhase, progress_key
    from .stage10.context_codec import decode_base64url

    outcome = result.structured_outcome["payload"]
    details = []
    for summary, member in zip(result.attempts, outcome["attempt_outcomes"], strict=True):
        if summary.c1_status != GOLD_NO_CANDIDATE:
            continue
        verification = member["outcome"]["payload"]["verification"]["payload"]
        ref = HashBoundRef.from_dict(verification["c1_receipt_ref"])
        key = progress_key(summary.attempt_index, AttemptProgressPhase.C1_COMPLETED)
        record = store.get(kind=RecordKind.ATTEMPT_PROGRESS, key=key)
        if record is None:
            raise _fail(GoldRunFailureCode.RECORD_MISSING, "C1 completion checkpoint is unavailable")
        receipt = restore_c1_authority_receipt(
            decode_base64url(record.payload["payload"]["payload_base64url"]), expected_ref=ref,
        )
        details.append({"attempt_index": summary.attempt_index, **c1_no_candidate_detail(receipt)})
    return details


def execute_gold_project_run(*, run_root: Path, court, state_root: Path | None = None,
                             declaration_path: Path | None = None) -> tuple[int, dict[str, object]]:
    """Canonical application action: start or resume the same durable Gold run.

    ``court`` is the memory court's port (``consolidate(store, guard,
    project_identity=)``) through which project memory jobs are judged.
    """
    from .knowledge_environment import open_gold_project
    from .admission import GateDependencyUnavailable
    from .run_inputs import freeze_gold_inputs, persist_frozen_inputs, reopen_frozen_inputs
    from .stage10.approval import ApprovalRequired
    import shlex

    root = run_root.expanduser().resolve()
    try:
        if (state_root is None) != (declaration_path is None):
            raise ValueError("a new run requires both the connected project and input declaration")
        if state_root is not None:
            project = open_gold_project(state_root.expanduser().resolve())
            if root.is_relative_to(project.declaration.repo_root.resolve()) or root == project.declaration.state_root:
                raise ValueError("run state must be separate from the project and worker repository")
            if root.exists():
                # Refused before the run's memory job is requested, which would hold its run id.
                raise ValueError("the run directory already exists; a new run needs a new directory "
                                 "('project resume' continues the run started there)")
            inputs = freeze_gold_inputs(
                declaration_path=declaration_path.expanduser().resolve(), project=project, run_root=root,
                court=court,
            )
            persist_frozen_inputs(inputs, root)
        else:
            inputs = reopen_frozen_inputs(root)
        from .stage15.worker_accounting import create_worker_accounting
        from .stage15.resource_accounting import ResourceRecorder
        from .stage15.telemetry import reference
        from synapse.resource_usage import recording_resources, measure_operation
        accounting = create_worker_accounting(inputs)
        execution_cut = None if accounting is None else accounting.store.resource_execution_cut()
        recorder = ResourceRecorder(accounting.store) if accounting is not None and "resource_profile" in inputs.data else None
        with recording_resources(recorder if execution_cut is None else None):
            with measure_operation("runtime.execution", source_refs=(reference(
                    inputs.manifest.stored_dict(), inputs.manifest.payload()["schema_version"]).to_dict(),)) as measured:
                composition = compose_frozen_gold_run(inputs, accounting=accounting)
                result = composition.execute()
                from .project_agents import record_project_outcome
                try:
                    memory_status = record_project_outcome(inputs=inputs, result=result, court=court)
                except (ValueError, OSError, RuntimeError, KeyError, TypeError) as exc:
                    # A durable domain result must not be replayed because a
                    # memory-maintenance suffix needs retry on project resume.
                    memory_status = {"status": "UNAVAILABLE", "detail": str(exc)[:256]}
                if measured is not None:
                    measured.bind_result(reference(result.stored_dict(), result.payload()["schema_version"]).to_dict())
        if recorder is not None and execution_cut is None:
            recorder.seal(reference(result.stored_dict(), result.payload()["schema_version"]))
        from .stage15.run_observability import observe_completed_run
        outcome_status = result.structured_outcome["payload"]["status"]
        operator_details = {}
        if outcome_status == "NO_CANDIDATE":
            operator_details["attempt_failures"] = None
        try:
            with composition.record_recovery.session() as session:
                if "attempt_failures" in operator_details:
                    try:
                        operator_details["attempt_failures"] = _operator_no_candidate_details(session.store, result)
                    except (ValueError, KeyError, TypeError, OSError):
                        # A missing diagnostic cannot change the completed decision or cause execution.
                        pass
                observations = observe_completed_run(session=session,
                    publication_root=Path(inputs.data["project_state_root"]) / "publications",
                    capture_cut=None if accounting is None else (accounting.store.resource_execution_cut() or accounting.store.cut()),
                    resource_recorder=recorder)
        except Exception as exc:
            # The completed domain result is already durable. Observation
            # failures cannot turn its delivery into a retry of an effect.
            observations = {"status": "UNAVAILABLE", "detail": type(exc).__name__,
                            "economic_claims": "BLOCKED_MISSING_OBSERVATIONS"}
        return 0, {"status": result.final_status.value,
                   "outcome_status": outcome_status, **operator_details,
                   "outcome_ref": result.structured_outcome["outcome_ref"],
                   "result": result.payload(), "observability": observations, "project_memory": memory_status, "run_root": str(root),
                   "worker_records": str(root / "gold_attempts.jsonl")}
    except ApprovalRequired as exc:
        command = ["python", "-m", "synapse", "approve", str(exc.request_path),
                   "--store", str(root / "approvals"), "--resume-run", str(root)]
        return 3, {"status": "APPROVAL_REQUIRED", "request_path": str(exc.request_path),
                   "run_root": str(root), "approve_command": shlex.join(command)}
    except (ValueError, OSError, RuntimeError, KeyError, TypeError, GateDependencyUnavailable) as exc:
        return 1, {"status": "GOLD_UNAVAILABLE", "detail": str(exc)[:512], "run_root": str(root)}


__all__ = [
    "GoldRunProductionComposition",
    "create_gold_run_composition",
    "require_gold_run_composition",
]
