# Recurrence verification

Base PR revision `208bfb79d986291b47e1dacdeafb817921b6b001`. Agent SHA-256
`fc981334cc185598548fa8bd9c605ca55ab6fcdaf899fcd6783c931f8810b330`.
Linux, Python 3.12.14. All changes to product behaviour are in `agent.syn`.
The original profile, STDIO and carry files and the Synapse core are unchanged.

## CLI and Gold

The held-out trials shared one task hash, source and verification commands.
The training task gave a formula and an unnamed operation ("parameter a").
The held-out task asked for a common ratio in a different module with a
different function name and no source lesson. The oracle checked 16 input
pairs including zero and exponent 70.

| Trial | Decision | Gold outcome | Calls |
| --- | --- | --- | ---: |
| Source lesson | LOCAL_RECURRENCE_SYNTHESIS | FULL | 0 |
| Transferred, decision-bound C1 success | LOCAL_RECURRENCE_RECALL | FULL | 0 |
| Same held-out input with empty memory | NO_SUPPORTED_PROCEDURE | NO_CANDIDATE | 0 |
| Same input after forgetting the recurrence | NO_SUPPORTED_PROCEDURE | NO_CANDIDATE | 0 |

All four reopened terminal results matched their initial results. The
verified sample entered memory on the next invocation. Forgetting removed
both dependent episodes and both samples. No project task worktree changed.
The separate rejection test checked that a missing oracle verdict permits
a subsequent completed decision without adding a label.

Reproduce the two full-route cases and the 21 durable CLI checks with
`python -B -m pytest -q -p no:cacheprovider acceptance/syn_agent/test_recurrence_transfer.py acceptance/syn_agent/test_learning.py::test_check_failure_without_oracle_is_not_a_training_label acceptance/syn_agent/test_study_transitions.py`.
Full-route cases use an isolated loopback provider fixture. The durable
checks exercise individual language transitions, including rejection of
malformed math, signed or fractional seeds, strings containing apparent
comments and stubs, conflicting descriptions and multi-file forgetting.

A separate arithmetic sweep compared the eight generated loop templates
against closed forms for both operations, both seeds and both initial
indices. Each template was checked for 32 parameters and 101 indices, with
two out-of-domain checks. All 25,856 computations and 16 refusals matched.
The sweep used isolated CLI decisions and checked the exact generated
function templates before execution.

## Mutation scope

Fifteen isolated language mutations were evaluated through durable CLI runs
on disposable copies. The controls used the same inputs as the mutants.
Removing source episode retention, promotion, recall, the decision binding,
seed matching, negative-evidence refusal or null-verdict handling changed
the expected decision, retained rule or runtime outcome. Other detected
changes bypassed stub checking, subscript grouping, index conflict checks,
prose grouping, the index offset or signed seed handling, dropped composition
dependencies or failed to forget a rule. The last fault produced a refusal
during memory validation. These are targeted checks, separate from the
historical campaign below.

The three new catalog mutants were also exercised through the complete
project route. Each produced the intended assertion failure. To repeat,
run `python -B acceptance/syn_agent/mutations.py --jobs 1 --root <new-external-directory> --case recurrence-promotion --case recurrence-recall --case missing-oracle`.

| Fault | Detected by | Mutated Syn SHA-256 |
| --- | --- | --- |
| Drop the rule when learning | Held-out transfer fails | `06d78b765fbd0afb1ee9a976bd5593652a760efed4d4714d0ff5cbfcae71e521` |
| Disable recall | Held-out transfer fails | `c9cb075d543a008d1b332b81ccb5ec9b3ff1cc5bd94461fd48bd6b0226dcbe93` |
| Require a boolean for an absent verdict | Next decision fails | `b8e000f2ffbe45147cde4fc205a67004a830b7e6398e42353f55855d8ece283f` |

This is a targeted local record. The original `verification.json` and the
following campaign describe the earlier agent version. The complete historical
suite and mutation catalog were not rerun on this revision.

---

# Verification record

Base Synapse revision: `32d61e27f8a5c16f18475a7a58071d2a8e3dcc46`.
The product change is confined to this external agent package; its acceptance
layer is `acceptance/syn_agent/`. No Synapse runtime, memory owner, language
implementation or verification source is modified.

## Observed results

**35 acceptance cases passed through 62 complete canonical project experiments.
All 36 semantic mutants were detected by their intended observable contract.**

The machine-readable [verification.json](verification.json) records the exact
agent source hashes, individual cases, terminal outcomes, model-call counts,
recovery and privacy checks, durations, mutation hashes and rechecks. It contains
no private operator input, runtime paths or raw diagnostic dumps. The counts
include deliberately rejected tasks; a passed negative case does not mean its
candidate received a `FULL` result.

| Acceptance family | Passed cases |
| --- | ---: |
| State validation, private provider traffic, migration and retry ceiling | 9 |
| Independent feedback, non-oracle failures and submitted-decision binding | 3 |
| Compaction, forgetting, changed basis and conflicts | 5 |
| Transfer to a different task/module and applicability controls | 3 |
| Multiline/Unicode edits, ambiguous matches and line-ending refusal | 5 |
| Multiple-file planning and complete effect coverage | 2 |
| Exact failed-action reuse | 2 |
| Periodic exploration and normalized procedure ranking | 2 |
| Lexical/history details, bounded working memory and immutable facts | 4 |

Every experiment creates an invented disposable repository and uses the full
`project connect → project learn → project run → approve --resume-run → terminal
result → project resume` route. Provider replies are controlled only in
acceptance. The unchanged system performs admission, source selection, candidate
application, command checks, independent oracle verification and recovery.
Each experiment checks that recovery neither changes the terminal result nor
adds a provider call, and that the original task worktree remains unchanged.

The evidence reader verifies retained invocation/artifact hashes, executed Syn
source, the admitted state hash, event order and the absence of a system-memory
binding. Selected local patches match the retained Syn decision; selected model
proposals match the supplied response verbatim. Source and own-memory canaries
do not appear in provider requests.

Training and held-out tasks use different modules, symbols, statements and task
hashes. Removing the learned procedure supplies a control: LOCAL abstains;
BROKER submits the unreviewed candidate and the independent oracle rejects it.
Changing a fact version or procedure contract prevents reuse of previous
learning. These cases demonstrate bounded procedure transfer, not discovery of
a new algorithm or general natural-language reasoning.

The eviction case supplies 64 invented **unverified** working episodes to test
the boundary in one full run. Those records are not asserted to be historical
canonical executions, and the test checks that they do not train weights.

## Mutation evidence

The catalogue is `acceptance/syn_agent/mutations.json`. It covers namespace and
state integrity, procedure contracts, task/fact/contract applicability, retry
and exploration rules, positive/negative feedback, ranking normalization,
submitted-decision binding, exact-negative vetoes, local matching/diff/effect
coverage, compaction, dependent forgetting, factual identity/history/lexical
retrieval, effect traces, provider isolation, admission and verified state
handoff.

Each mutant is applied to an isolated admitted copy. Its test uses the same
complete project route. A kill requires the named observable contract to fail;
generic infrastructure errors, collection failures and timeouts are
inconclusive. For the admission-identity mutant, the specifically expected
`NO_ELIGIBLE_AGENT` refusal proves that the unchanged admission rule catches
an incorrectly declared model identity.

Two first attempts were classified inconclusive and investigated, then rerun:

- Fact idempotence failed at the intended logical-tick assertion; the catalogue
  had expected an earlier refusal. Its expected assertion was corrected.
- JUnit abbreviated the admission exception's message attribute. The classifier
  now reads actual exception lines as well, excluding source excerpts so an
  unrelated error cannot match text from an unexecuted assertion.

Both full reruns detected the intended mutant. There are no unresolved surviving
or inconclusive mutants in the final 36-case record. Initial outcomes and
recheck reasons remain explicit rather than counted as initial successes.

## Measurements

These are descriptive measurements from the successful `FULL` experiments on
this execution host. Several acceptance processes ran concurrently. They are
not isolated latency comparisons, worst-case bounds or evidence of a speedup.
Provider traffic uses controlled responses and supplies no real-provider quality
or billing estimate.

| Measurement | BROKER | LOCAL |
| --- | ---: | ---: |
| Successful full outcomes measured | 13 | 20 |
| Model calls in those runs | 1 or 2 | 0 |
| Median durable Syn transition | 1.007 s | 0.635 s |
| Largest observed durable transition | 1.358 s | 0.793 s |
| Median complete canonical command sequence | 58.458 s | 56.425 s |
| Median active agent-memory bytes | 1,407 | 878 |
| Largest active agent memory in these successful cases | 22,214 bytes | 4,379 bytes |

A local submission uses two transitions. BROKER uses an initial transition and
one per model response. Complete-sequence timing includes repository setup and
the system's connect, learning, admission, verification and recovery commands;
it is not agent inference time. The 64-episode boundary case is included in the
BROKER memory maximum. Capacity-limit costs beyond these cases are not claimed.

## Reproduction and limits

Run individual families using the command in `README.md`. Run semantic mutants:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
python -B acceptance/syn_agent/mutations.py \
  --root /absolute/path/outside/the/repository/new-campaign --jobs 3
```

The existing affected-test selector discovers these acceptance files without
workflow changes. Current remote verification is attached to
[PR #115](https://github.com/Kirrichh/Synapse/pull/115).

One normal acceptance-reader defect was also corrected: LOCAL can abstain after
candidate retention, which produces two valid transitions despite no selected
action. The reader now distinguishes this from immediate abstention using the
retained initial action. That complete case passed on rerun. Earlier syntax and
integration trials are not counted as release acceptance.

There is no full-repository test or market-benchmark claim here. LOCAL supports
bounded literal-replacement procedures over explicitly delivered text; BROKER
uses the existing model-proposal protocol. Execution uses a trusted-process
profile and explicit versioned state handoff. See `README.md` for limits and
ownership. Synapse's historical audit is preserved, including when the agent
forgets active memory.
