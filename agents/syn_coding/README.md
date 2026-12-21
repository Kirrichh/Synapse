# Syn coding agent

An external, weight-bearing coding agent for the existing Synapse STDIO port.
Its memory, procedure selection, patch planning, review, abstention and learning
are implemented in the Syn modules under `policy/`. Python handles byte envelopes, hashing, the
admitted child process, the existing model broker and operator configuration.
No Synapse runtime, memory owner, language implementation or verification rule
is replaced or modified by this package.

This is a bounded coding agent with two admitted execution modes. It is not a
pretrained neural language model or a general solver for arbitrary domains.
The default configuration contains no learned weights or task procedures.

## Building the policy

Edit the Syn modules under `policy/`. From the repository root, run
`python scripts/build_syn_policy.py` and commit the regenerated `agent.syn`
alongside the modules. Run `python scripts/build_syn_policy.py --check`
to check for drift. The build tool only concatenates the ordered sources.
Gold continues to hash and admit the complete single-file program.
There is no dynamic module loading or new runtime file access.

The [list synthesis contract](../../docs/SYN_AGENT_LIST_SYNTHESIS.md)
describes the optional investigation modes and provenance checks.

## Execution and ownership

| Responsibility | Owner |
| --- | --- |
| Agent facts, corrections, retrieval, compaction and forgetting | `agent.syn` |
| Procedure applicability, exploration, integer weights and decisions | `agent.syn` |
| Local source transformation and unified patch construction | `agent.syn` |
| Agent admission, lifecycle, budgets, cancellation and accounting | Existing Synapse agent port and STDIO adapter |
| Selection of task-specific local information | Existing Synapse pipeline |
| Approval and capture of external model requests | Existing Synapse ModelBroker |
| Application of a candidate and independent verification | Existing Synapse C1 and oracle |
| Authoritative decision history and retained results | Existing InvocationStore |
| Serialization and execution of each Syn transition | `stdio_agent.py` and the existing durable CLI |
| Explicit export after canonical recovery | `carry.py` |

Every end-to-end experiment uses the complete project route:

```text
project connect → project learn → project run → approve --resume-run
→ terminal result → project resume
```

Only the admitted STDIO process executes the agent program using the existing
`synapse run ... --durable --input-file -` CLI. Acceptance does not call the
interpreter, VM, execution port, publisher or oracle directly. Each completed
transition's canonical durable artifact is retained in the agent result;
a runtime-refused transition retains its error artifact when the CLI produced
one. The outer `project resume` reopens the completed result without another
model call or agent decision.

The agent never opens Synapse project-memory files. Its own memory is explicit
input data; its durable execution has no system-memory binding. In LOCAL mode
it can inspect source bytes that Synapse has explicitly delivered in the
separate local-information channel. It does not open those source paths.

The profile is `TRUSTED_PROCESS`, not OS-enforced isolation against malicious
Python. These code boundaries do not claim that arbitrary hostile code under
that profile could not read host files. The unchanged system still owns the
broker and verification boundaries.

## Two execution modes

**LOCAL** needs no model provider. A declared `replace_unique` procedure matches
normalized task terms and a file suffix, recalls a replacement from the agent's
own memory, checks delivered source revision and scope, and builds a unified
patch in Syn. The agent submits that patch through the ordinary
`patch-candidate` output. Synapse applies and verifies it normally. LOCAL
advertises network `NONE` and reports zero model tokens.

A local candidate must cover every expected `PATH_MODIFIED` effect. Only
UTF-8 text with LF-terminated lines is supported; ambiguous or overlapping
matches are refused. Conflicting source copies are refused. Paths must be
relative, inside the delivered task scope and use ASCII letters, digits,
underscores, hyphens, dots and slashes, without empty, `.`/`..` or `.git`
segments. Creation, deletion, rename, binary changes, arbitrary commands and
free-form program synthesis are not supported local operations.

**BROKER** uses the existing `synapse.worker.local-edit/v6` protocol and
invocation-local ModelBroker. The agent receives the broker's approved public
conversation. A `require_replacement` procedure can use private agent memory
to reject a candidate locally, request the next broker-approved correction,
accept it or abstain. It submits the selected model proposal verbatim, as the
existing protocol requires. The system owns materialization of that proposal.
Agent memory, retrieved facts and local source text are never appended to the
provider conversation.

Mode, procedure definitions, source and configuration are fixed at admission.
There is no new direct model connection, tool dispatch or execution route.
Both modes declare existing-file modification capability only.

## Learning a bounded recurrence in LOCAL

With no applicable declared plan, a single expected Python file can supply a
lesson. Use an admitted LOCAL configuration with empty procedures and commands.
For example, the task can ask the agent to implement a function as follows.

```text
Implement term_at in src/calc.py to return term b of the sequence with first term 1 and parameter a, for nonnegative integers a and b.
```

The delivered module can contain this comment and stub, with an empty line
after the raise statement.

```python
# u_j = u_{j-1} * r; u_0 = 1.
def term_at(a, b):
    raise NotImplementedError

```

The task may name a common ratio or common difference explicitly. With just
`parameter a`, the source must establish the operation. The supported grammar
also accepts addition, LaTeX multiplication, and paired English clauses such
as "The next term equals the previous term plus the common difference. The
first term has index zero." The two clauses must be adjacent parts of a single
description. The task selects a seed of 0 or 1. Index qualifiers include
`(0-indexed)`, `(one-based)` and their numeric or word equivalents. The domain
is a >= 0 and b >= the initial index. An index of 1 therefore excludes b = 0.
The implementation counts down b minus the starting index in a linear loop.

Only a module of comment lines, empty lines and one exact two-argument stub is
eligible. This intentionally excludes docstrings and other executable syntax.
The source is limited to 4,096 characters, lesson comment lines to 240 and the
task to 512. The grammar is intentionally narrow. Unsupported material or
conflicts can cause abstention. Source text is never evaluated as a formula.
A separate `# syn-study` format uses 3–8 bounded examples and hints to select
one terminating loop from a finite set. Such examples do not establish a
transferable recurrence.

### How to use prior evidence

1. Submit the first task through the ordinary project route. A candidate from
   a source rule records `LOCAL_RECURRENCE_SYNTHESIS` and source line numbers.
   At this point the episode is provisional.
2. After independent verification, use the existing handoff command below.
   Admit the exported configuration for the next invocation. Syn checks the
   feedback against the submitted decision, task and proposal. A missing
   oracle verdict after a rejected check yields no label.
3. On a new stub without a lesson, supply the same seed and operation using
   `common ratio a` or `common difference a`. The function name and file can
   change. A unique compatible positive source rule supplies the index. The
   decision records `LOCAL_RECURRENCE_RECALL` with C1 evidence references.
   Contradictory matching indices, negative source evidence and compacted
   bases prevent reuse. A reused proposal receives fresh verification and
   cannot become an independent source lesson.
4. To revoke the rule, send a `FORGET` command with the key
   `recurrence.<multiply|add>.<index>.<seed>`, for example
   `recurrence.multiply.0.1`. Its dependent episodes and samples are removed.
   Declared procedure weights remain bound to the policy hash. Synthesized
   rules use the separate `syn-agent.recurrence/v1` contract and the admitted
   namespace. Only import state from a trusted operator handoff. The Syn
   program has no independent access to the evidence store.

Several declared procedures can also supply one edit each for different
required paths. LOCAL requires complete coverage and rejects disagreeing
edits to the same path. A joint decision tracks all contributing fact keys.
Its verdict cannot train an individual contributor as if it acted alone.

## Learning and transfer

Each proposal has eight binary features: bias, one alternative, one edit,
multiple edits, small replacement size, deletion, creation and overlap with
task tokens. Two distinct learned decisions use these features:

- An integer perceptron supplies a negative veto only for the same exact task
  and proposal hashes. It does not veto an unrelated edit merely because both
  edits are short.
- Procedure weights sum signed, independently labelled feature vectors.
  Ranking uses score divided by observation count, compared with integer cross
  multiplication and a stable procedure-ID tie break. Transfer requires the
  same procedure contract, Syn source hash, mode and current fact ID. A changed
  procedure or fact version requires fresh evidence before exploitation.

A procedure is applicable only within its task-term, path-suffix and literal
edit preconditions. BROKER review currently handles one alternative containing
one edit. A positive score ranks a procedure; it never replaces Synapse's
verification or establishes that a proposed patch is correct.

`explore_every` controls deterministic exploration: zero disables it; a
positive period selects the least-observed applicable procedure on those
logical rounds. Ties use procedure ID. Outside exploration, only a positively
scored, previously observed procedure can be exploited. Without one, BROKER
falls back to public proposal verification; LOCAL abstains.

Learning uses only an owned submitted decision and a canonical C1 observation:

| Observation | Label |
| --- | --- |
| `FULL`, `GOLD_APPLIED_WITH_EVIDENCE`, resolved oracle, no infrastructure error | +1 |
| `GOLD_ORACLE_UNRESOLVED`, unresolved oracle, no infrastructure error | −1 |
| Command-check failure, infrastructure failure or other outcome | No label |

`carry.py` first invokes canonical `project resume`, checks the terminal
result's exact C1 record hash and length, and binds the retained selected
proposal. It exports the submitted decision ID, so a declined intermediate
proposal cannot receive credit. Repeated evidence is idempotent; inconsistent
reuse is refused. Syn applies that observation on the next admitted run.
The model cannot insert memory commands or training labels through its proposal.

Operator configuration remains a trust boundary. Fact source hashes are
identifiers, not independent proofs of factual truth. Operator-authored input
is not equivalent to an oracle-certified fact. Facts use immutable IDs;
corrections must introduce a new ID and name the predecessor.

## Agent memory

`PUT` stores bounded facts with immutable IDs, source references and logical
ticks. Repeated identical input is idempotent. Explicit corrections retain
history. `RECALL` supports exact keys, bounded lexical queries and historical
logical ticks. Conflicting current values return `CONFLICT` without facts;
absence returns `UNKNOWN`. Tokenization supports ASCII and Russian letters;
short identifiers should use exact keys. This is not semantic embedding search.

`COMPACT` removes fact values and dependent working decision details, preserving
compact training samples and both sets of weights unchanged. It leaves a fixed
effect trace with success/failure/unverified flags and a metaphorical reminder.
The trace carries no factual answer, proposal body or execution authority.
Retained training samples reserve their fact IDs across compaction.
A PUT for an absent fact with such an ID fails across keys. Use a fresh
identity for fresh evidence. An identical PUT on a live fact stays
idempotent. FORGET erases dependent training and recalculates weights.

Applicable compacted memory causes abstention and a request for fresh evidence;
it is never reconstructed from the reminder. Automatic eviction of the oldest
working episode also leaves an effect trace.

`FORGET` removes facts, dependent episodes, dependent learning samples and effect
traces. Dependence is tracked by both task hash and fact key. Weights are
recomputed only when training samples were removed. A tombstone prevents
revival in the same namespace, including historical recall. This is explicit
removal of active influence, distinct from compaction.

Neither operation erases Synapse's historical audit or old admitted operator
configuration files. No claim of physical deletion from those stores is made.

## Bounds and execution cost

| Item | Bound |
| --- | ---: |
| Facts, including historical versions | 128 |
| Forgotten keys / effect traces / learning samples | 128 each |
| Working episodes | 64 |
| Procedures / terms per procedure | 8 / 8 |
| Fact value / literal match | 1,024 characters |
| Fact key / ID / namespace | 128 characters |
| Recall results | 1–8 |
| Query or task-tokenization text | 8,192 characters |
| Memory commands / feedback per admitted state | 128 / 16 |
| Distinct delivered source files considered locally | 8 |
| Source text per file / total source text | 16,384 / 32,768 characters |
| Model calls | 1–3 configured, hard ceiling 3 |
| Configuration | 256 KiB |
| Durable transition | 60 seconds |
| Compressed retained durable artifact | 1 MiB per transition |

LOCAL performs two durable transitions: planning, then binding and submission
of the exact candidate. It rechecks the deterministic plan before submission.
BROKER performs one initial transition and one per model response. Refused
inputs stop without falling back to another execution path.

Fact conflict/lineage checks can be quadratic in bounded record count. Literal
matching scans source with a bounded sliding window; string reconstruction uses
Syn string operations. Weight validation recomputes from bounded samples.
There is no unbounded vector index, background trainer or second database.
Measurements in `VERIFICATION.md` concern complete canonical runs on this
machine, not a speedup claim or market comparison.

## Operator setup

Start from `model.json`, select the mode and declare the appropriate procedures.
For example, the following is an invented procedure fragment, not a complete
admission declaration:

```json
{
  "id": "normalize-comparison",
  "operation": "replace_unique",
  "task_terms": ["comparison"],
  "path_suffix": ".py",
  "old": "value == None",
  "memory_key": "comparison.replacement"
}
```

Supply the replacement under that key with a `PUT` command in the same
namespace. Enable an explicit exploration period to evaluate a new procedure;
the empty initial state cannot claim already learned applicability.

Bind the package and configuration into an existing Gold v4 declaration:

```bash
python -B agents/syn_coding/configure.py \
  --synapse /absolute/path/to/Synapse \
  --input /absolute/path/to/existing-gold-v4.json \
  --output /absolute/path/to/new-gold-input.json \
  --model /absolute/path/to/agent-state.json \
  --admission-evidence /absolute/path/to/operator-admission.json
```

BROKER additionally requires `--endpoint`, `--credential-env` and optionally
`--provider-model`. These configure Synapse's existing provider gateway;
the agent receives only its local broker capability. The new Gold declaration
must enter the normal full project route, including approval.

After completion, export the agent's own checkpoint and the verified outcome:

```bash
python -B agents/syn_coding/carry.py \
  --synapse /absolute/path/to/Synapse \
  --run-dir /absolute/path/to/completed-run \
  --output /absolute/path/to/new-agent-state.json
```

Both utilities refuse to overwrite an existing output. Admit the new immutable
configuration for the next run. Handoff is explicit: independent concurrent
runs create separate snapshots, and no automatic merge is claimed. Schemas v1
and v2 of prior agent memory migrate inside Syn; legacy samples remain public
exact-action evidence, not fabricated transferable procedure learning.

## Verification

The acceptance layer is `acceptance/syn_agent/`. The recurrence transfer test
uses the full project route. The separate study transition checks supply
synthetic bindings to the durable CLI and make no Gold claims.
The full experiment harness creates invented disposable
repositories, freezes an admitted agent package, runs the complete project
route, and reads only completed evidence. Controlled provider replies exist
only in acceptance; C1 checks, oracle execution, retained artifacts, approval
and recovery use the unchanged Synapse implementation.

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
python -B -m pytest -q -p no:cacheprovider \
  --basetemp=/absolute/path/outside/the/repository/agent-tests \
  acceptance/syn_agent/test_recurrence_transfer.py
```

Run the other test files in separate processes. `mutations.py` runs isolated
mutants through the same complete route; it does not call product internals.
The verification record separates normal results, intended refusals, mutation
kills and infrastructure failures. These experiments are not a SWE-bench,
LongMemEval or other market benchmark score, and do not establish production
certification or superiority over other memory systems.
