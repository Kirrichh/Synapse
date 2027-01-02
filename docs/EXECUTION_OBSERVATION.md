# Execution observation

Use these commands on local records you are allowed to read. They produce JSON. A successful read establishes which evidence was available. It cannot grant permissions, confirm external effects, publish a result or change a Gold decision.

## Inspect one invocation

```sh
python -m synapse debug inspect OWNER --invocation ID
python -m synapse debug inspect OWNER --invocation ID --gold EXPORT
python -m synapse debug inspect EXPORT --attempt ATTEMPT --step 0
python -m synapse debug inspect STATE/RUN.json
```

OWNER is an existing invocation evidence directory. Access to it is operator-level filesystem access. The reader opens the existing owner read-only, checks membership and uses the owner projection and retained-object validator. It never dispatches, retries, claims, cancels or opens a memory session. The card separates the bound request, capability admission, adapter events, output envelopes, execution result, reported diagnostics and external verification. The admission describes the recorded invocation. It conveys no current authority. The card reports process start separately from execution status. A cancel request records a request. An empty log means that no adapter events were retained. Pending rows have no terminal evidence set and cannot establish current liveness.

EXPORT contains terminal.json and run/gold_attempts.jsonl. Select a unique attempt if needed. The reader checks outcome and verification references, the exact C1 row length and digest and the run and attempt IDs. If resumed.json exists, it must agree with terminal.json. An explicit join via --gold also needs the referenced v2 worker delivery in run/run-records/attempt-progress. It must match the invocation, context, attempt, task, envelope, information, diagnostic material and retained steps. Matching time or task content alone cannot link two runs.

Select a zero-based step only for recognized retained Syn attachments. Decoding the legacy agent envelope is confined to the format reader. File paths in agent output are never followed. Decoded documents are limited to 16 MiB and compressed steps to 1 MiB. Up to 512 event summaries are displayed. Sequence numbers are local to the source. Checksums check consistency against the supplied references. They do not authenticate the supplier.

## Detailed comparison

```sh
python -m synapse debug compare LEFT RIGHT --details
python -m synapse debug compare OWNER OWNER --details --left-invocation A --right-invocation B
python -m synapse debug compare STATE/a.json STATE/b.json --details --left-path-record a.path --right-path-record b.path
```

The existing compare without --details retains its history-only contract. Detailed comparison returns separate statuses for program, inputs, environment, build, events, path, output, execution status and verification. Selecting a nested step preserves corresponding invocation dimensions with the invocation_ prefix. Golden directories supply source and history. Their output is unavailable. Two empty histories can match while the outputs differ. A missing dimension stays UNAVAILABLE. NOT_APPLICABLE identifies unrelated evidence. Exit 7 signals a difference, 8 an invalid record or unavailable reconstruction, and 1 an invalid selection. Exit 0 alone cannot establish equivalence.

## Reconstruct a recorded Syn step

```sh
python -m synapse debug trace EXPORT --step 0 --limit 50
python -m synapse debug trace STATE/run.json --start 512 --limit 16
python -m synapse debug trace STATE/run.json --line 3 --line 8 --values
python -m synapse debug why STATE/run.json --line 6 --call 1
```

The Linux CLI launches a separate Python process with a clean environment and temporary working directory, no active project, no inbound signal and no session factory. It uses the existing durable profile validators and a restricted interpreter. Missing effects stop at the current boundary. Recorded model answers must match their request. The worker denies network sockets, process creation and writes through Python audit hooks. It uses a 1 GiB address-space limit, a 35-second soft CPU limit and a 45-second parent timeout. These are defense in depth. Use trusted local software and records. This is not a general sandbox for hostile native code.

The worker declines project memory bindings, memory primitives and unsupported object operations. A remote call without a supported recording has no internal execution view. A skipped transaction body produces a gap. Live events within a transaction carry an attempt ID until the outcome is known. A recorded rollback does not reconstruct the writes that were discarded. A suspended or failed reconstruction exposes only its observed prefix. A completed reconstruction checks history consumption and the complete printed output digest. It does not certify the original path.

Trace events identify a source line and column, zero-based event index, visit and dynamic call. Call zero represents the top level. Control events cover branches, iterations, returns, exceptions, simulations, transactions, model and tool requests, actor attempts and parallel task activity. A returned tool response does not establish a committed external effect. No captured value enters the path fingerprint. The --values option requires explicit source lines and can expose sensitive inputs. Previews are bounded, detached and limited to 64 KiB in total. Keep the output private.

The why command examines a selected statement per observed call. It can identify a taken branch, a blocking condition, an early return or an exception. When an exception in a nested call prevents a caller from reaching the statement, the witness identifies the original fault and `propagated_at` identifies the statement in that caller. The path counts the fault once. A missing recorded effect leaves the reason undetermined at the replay boundary.

The command reports recent observed variable bindings for direct reads. It cannot infer an unrestricted chain of causation through aliases, reconstruct every loop history, or explain an unobserved remote service. Use --call to narrow repeated invocations. At most 64 call answers are displayed. Unobserved and ambiguous sites remain explicit.

## Capture path evidence for a new run

```sh
python -m synapse run example.syn --durable --state-dir STATE --run-id sample --observe sample.path
python -m synapse debug trace STATE/sample.json --path-record sample.path
```

The first command runs a real program under its normal execution rules. The optional record belongs to this initial invocation only. A later resume can change the artifact and invalidates the association. An existing output file is never overwritten. Failure to write the optional file produces a warning and leaves the canonical result intact. No observer is enabled by default.

The separate file binds the artifact, program, input, versions, profile, Python version and local Synapse Python sources. This source fingerprint cannot attest every dependency, loaded binary or external configuration. Each block contains a SHA-256 digest of up to 512 ordered control events, including source coordinates and branch outcomes. At 8192 blocks the record reports the lost half-open range. A display limit never discards fingerprint blocks. For the first differing block N, request --start with 512 times N. Partial coverage, gaps, untrusted or corrupt input and a different build cannot confirm matching paths. Even a matching path establishes only agreement of the recorded events. Operator-supplied records have no signature.

## Desktop and verification

The Inspect panel derives the summary only from the currently granted invocation delivery. It decodes the retained record with the existing bounded JSON decoder, validates the identity and summary fields and renders text. It reads no SQLite files, follows no evidence links and makes no additional requests. Opening the existing full record can reveal private material. Revoked or unrelated access does not authorize inspection. Verification and reconstruction remain unavailable through this delivery.

Run the following checks after installing the project's Python dependencies and the locked UI development dependencies.

```sh
python -m pytest -q acceptance/observation
python acceptance/observation/mutations.py
node acceptance/observation/invocation_summary.mjs
```

The Python mutation runner copies the package to a temporary directory, verifies a passing baseline and runs behavior-specific tests against one changed rule at a time. The UI check renders an invented owner result and mutates the summary in memory. Component checks cannot establish installed desktop behavior.

### Local verification

The Linux component run passed 30 observation cases. The separate mutation pass rejected 40 Python mutations, including absent effects, nested exception propagation, unbound evidence, branch direction, transaction gaps, path completeness and changed build checks. The first comparison-based branch check missed a reversed async branch. A direct check against the actually taken branch was added and the whole mutation list was rerun. The UI production build and server-rendered summary checks passed. Six UI mutations were detected, including automatic disclosure of the full record, accepting another invocation and claiming independent verification. No installed desktop, live provider, or connected user memory was used to establish these results.
