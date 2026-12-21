# Signed list synthesis

The Syn policy can synthesize one pass over a list of integers, with a guard,
an element expression and an optional state update. The output is a patch
to a Python exercise. The search, evidence checks, experiment choice and
rendering run in Syn. This path requires the vector operations used by the
previous synthesis policy. It needs no model or new transport.

## Input contract

Use one in-scope Python source (at most 4096 characters) and the statement
`Implement forecast in src/calc.py from signed list examples.` with matching
name and path. The file ends with two line feeds after the raise statement.

```python
# syn-list forecast
# case: [] | 3 | []
# case: [-2,0,3,-1] | 1 | [9,1]
# case: [2,4,0] | -2 | []
# case: [-3,1,2] | 2 | [9,1]
# case: [1,1,-1] | 0 | [1,1,1]
# case: [0] | 1 | []
# end-list
def forecast(a, b):
    raise NotImplementedError

```

For the original list-valued lessons supply 3 to 8 distinct input pairs. Use canonical decimal integers from
-256 through 256 throughout the examples, including the seed and labels.
Use no spaces in list literals. The original limit is eight elements.
Scalar lessons and verified lag operations have the extended limits below. Output type is fixed
within a lesson. Use a simple lowercase identifier starting with a letter
(3 to 64 characters, digits and underscores allowed). Reserved and
shadowing names are restricted. Invalid lessons and inconsistent examples
produce no patch. No case is evaluated as code. The resulting function
accepts longer lists and larger integers, rejects booleans and non-integers,
and leaves the input unchanged.

## Finite program space

A guard accepts all, positive, negative, even, odd or nonzero elements.
For each accepted x, t is one of x, -x, x², 2x, 1 or x+1. Starting with
s = b, set s = k*s + t for k in {1, -1, 2}. A fold returns the last state,
including b when no element passes. A scan emits the state after each
accepted element. A list can additionally use k = 0 for direct mapping.
A skipped item preserves the state and emits nothing.

There are 108 scalar and 144 list programs. Four pairs of scalar programs
coincide when adding a zero contribution is equivalent to skipping zero.
The policy compares all matching programs on the 26 singleton inputs
with elements -6 through 6 and seeds 0 and 1. Within each nonzero cell
of sign and parity there are three distinct elements. The transition
is affine in the incoming state and at most quadratic in the element.
These evaluations determine the transition in each cell, including the
identity on a skip. Zero is tested separately. List emission distinguishes
a skip from an update, and the emitted value is the new state. Equality
of these observations extends by induction to all finite integer lists
within the grammar. Changing the grammar requires revisiting this argument.

For multiple distinct fits the agent abstains with `NEED_EXPERIMENT`.
It minimizes the largest remaining group, then the sum of squared group
sizes, then uses probe order. The review includes the input and two
different predictions. The caller must supply the actual label and
resubmit the lesson. For first-level ambiguity at eight cases the reason is `EXAMPLE_LIMIT`.
Exhausting the supported families without a fit gives `NO_LIST_FIT`. Uniqueness is relative to the
grammar. Different rules outside it can agree on the supplied data.

## Verified composition

Use `Implement forecast in src/calc.py from verified list stages.` to
require evidence for a composition. A nonidentity filter/map or a raw
unfiltered recurrence can carry a data-only `list.stage/v1` descriptor
in the existing episode and sample records. Reuse requires independent,
live, positively verified sources under the existing feedback contract.
A negative sample vetoes the matching stage. Pending or compacted sources
cannot support a composition. Forgetting a source invalidates dependent
records. A derived result records both task keys and no new stage.

An eligible pair must fit the examples. The full search must still give
a unique behavior. A plain raw recurrence or a direct map cannot establish
a two-stage transfer. Evidence prioritizes a proposal and records its
origin but does not reduce the final audit. General recursion, nested
loops, arbitrary predicates and open-ended task parsing are out of scope.

## Learning delayed updates

The preceding 252-program search is the first level. For scalar lessons
the policy also runs exact identification when that search finds no
program or selects an unfiltered sum of raw, negated or doubled inputs.
An ambiguous first level still uses its own probes. To request exact
identification from the start, use
`Implement forecast in src/calc.py from signed lag examples.`
Scalar lessons can have 3 to 20 examples and input lists up to length 12.
The rank and validation probes below use this extended budget.

For each labelled input a, subtract the initial state b. The design row
contains the seven most recent entries in reverse order, padded with zeros,
and the sum of all older entries. Each weight must be an integer in
[-8, 8]. The final weight applies to every item aged seven or more.
This hypothesis space supports multiple signed changes and delayed effects.
One example is a sum over just the last five elements.

1. Reserve the probe below for validation. Build a maximal independent
   set of the remaining rows using `matrix_rank`. A higher rank after
   appending the label column rejects inconsistent observations.
2. While the rank is below eight, return `ABSTAIN` and `NEED_EXPERIMENT`
   with a `lag_experiment` in the review. The requested unit impulse
   increases rank by one. The caller supplies its answer in a new case.
3. At full rank use `solve_exact` and reject fractional or out-of-range
   weights. Compile the differences between adjacent weights starting
   from zero. Compare the streaming recurrence with the dot product on
   every supplied input. Require the reserved probe (a =
   `[2,-1,3,1,-2,1,-1,2,-3,1,1,-1]`, b = 2). A contradiction there
   gives `LAG_COUNTEREXAMPLE`. At the budget limit the agent abstains.
4. Only a genuine delayed update can create a `list.delta/v1` stage.
   A constant kernel can return an existing first-level program when
   available. Other constant kernels are unsupported.

For example, [1,1,1,1,1,0,0,0] produces [[0,1],[5,-1]]. Add the current
element and, from index five onward, subtract the element five steps back.
The output function runs in one pass with at most eight updates per item,
independent of input length. The inferred data contains no source text.
The longer probe is a fixed check, not a proof of behavior outside this
family. In particular a rule changing only after length twelve can escape it.

## Reusing an operation

Use `Implement forecast in src/calc.py from verified lag operations.`
for a list of running states on raw or squared input. Both input and
output lists can have up to 12 items, with 3 to 20 examples. The operation
must be from another task with live positive evidence. Negative feedback
vetoes that descriptor. A compacted or forgotten basis cannot authorize
reuse. The agent checks all examples and requires both signed impulses
(one or minus one followed by nine zeros, seed zero). The positive impulse
exposes the kernel, and the negative one distinguishes raw input from its
square. A successful transfer refers to its source task and cannot itself
supply another delayed update. Existing trusted-host feedback and memory
ownership assumptions still apply.

## Generated features and sparse recovery

For scalar output, use `Implement forecast in src/calc.py from generated feature examples.`
For running values of a verified feature program use
`Implement forecast in src/calc.py from verified feature operations.`
Both modes accept 3 to 20 distinct pairs with the same signed integer
syntax as above. Input and output lists have at most 16 elements, each
case line has at most 192 characters, and the name abs is reserved.
The output starts at b and accumulates the selected contributions.
A scan emits one state per input, including steps with zero contribution.

Ordinary signed list examples can also expand to this search after both
a scalar first-level failure and an inconsistent or unsupported lag fit.
Earlier ambiguity, insufficient rank and a failed lag validation retain
their existing handling. Explicit lag mode never expands. Ordinary scalar
mode accepts the longer feature validation input as a special probe.

### Generator

At index i, define atoms 0 through 5 in order as x, y, z, x-y, x-z and
y-z, where x is the current item, y the previous item, z the item before y.
A descriptor [left, right, wrap, period] uses the left atom alone when
right = -1, otherwise the product of those two atoms. Missing history
contributes zero. The wrapper returns the value, its absolute value or
the indicator of a strictly negative value. Evaluate only on indices
divisible by the period, starting at index zero.

* Generate the three wrappers on atoms 0, 3 and 4.
* Generate products of pairs (0,0), (0,1), (0,2), (3,3), (3,5) and
  (4,4). Also use a negative indicator on each nonsquare product.
* Generate strides 2, 3 and 4 over atom 0, atom 3 and product (0,1).

These choices yield 27 columns. The product of successive differences
with a negative indicator counts strict reversals. Equal neighbors do
not count. Strides capture selected position-dependent contributions.
No general frequency estimation or arbitrary expression search is implied.

### Identification and validation

Search all single terms and distinct pairs with coefficients in
{-2,-1,1,2}. For every column v and coefficient k, join k*v against
the residual target - k*v on the complete vector of examples, after
subtracting b. Enforce increasing column indices. This covers 5,724
possible programs without relying on floating-point correlation.
A one-term match still requires checking competing pairs.

On two matches, return a distinguishing experiment and the two predictions.
The candidates for experiments use ten short signals at three offsets.
Their design matrix has rank 27 over the rationals. A difference of
distinct coefficient vectors must therefore appear on at least one of
these inputs. An unresolved search abstains. No fit gives NO_FEATURE_FIT
in explicit mode. At 20 examples a missing experiment gives EXAMPLE_LIMIT.

Reserve input [1,-1,0,1,1,0,-1,0,1,-1,1,0,0,-1,-1,1] with seed 1 for
validation. Its answer never resolves ambiguity inside feature search.
A unique candidate must match this check or the policy returns
FEATURE_COUNTEREXAMPLE. Validation is bounded evidence. Different rules
outside the grammar can agree on all supplied inputs.

### Evidence and transfer

A new list.feature/v1 stage contains only ordered coefficients and validated
descriptors. Existing decision-bound feedback, rejection, compaction and
forgetting apply. A live stage from another task can produce a running
sequence after checking the new examples and validation input. Duplicate
descriptors count once. The result carries the original basis key and
does not teach itself. This path does not accept a source expression or
an operator name from the lesson. The renderer uses fixed fragments and
validated integers. The policy runs in Syn, the target exercise in Python.

### Investigation modes (V11 through V15)

Use the exact task statement
`Implement NAME in PATH from expanding feature operations.` with a
`# syn-list NAME` source. The policy executes entirely in Syn. These
opt-in modes share the list data syntax, scalar output and authority gates.

| Word before `feature operations` | Search |
| --- | --- |
| `audited` | One or two distinct signed terms, exact count, two reserved controls |
| `ranked` | Same search with learned question ordering when supported |
| `composed` | Extend a confirmed pair with one term |
| `adaptive` | Additionally vary one inherited coefficient |
| `expanding` | Consider the full three-term family even when no inherited fit remains |

Two independent, live, positively verified source tasks must support a
compatible template before composition. The first compatible pair in retained
order defines the anchors. Their transforms, strides and unary/product forms
must agree. The descriptors or coefficients may differ. The target cannot
serve as a parent. The local search first attempts each unchanged source
(100 extensions), then varies one coefficient (400 possibilities per
source and slot). The first nonempty family defines the local count.

The inventory joins signed columns against exact residuals on working
examples. For 27 features with four nonzero coefficients there are 108
singletons, 5,616 pairs and 187,200 triples. A sorted prefix represents
all possible earlier columns of a suffix without materializing every triple.
A hypothesis must use distinct descriptors in canonical order.
`coverage.survivors` counts all fits in the admitted grammar,
`local` counts fits in the selected family and `outside` is the difference.
A positive difference shows omissions even when a local fit looks unique.
These counts say nothing about functions outside this finite grammar.
A unique simpler fit is refused in composition modes. Use an audited
lesson to learn it. Inconsistent data yields no candidate.

Thirty bounded probe signals are available. Each eligible first probe
must separate the two reported witnesses. The ranker takes at most eight
distinct live positive source programs. Opposite ReLU responses to each
program form a hidden representation. Three passes of signed integer
updates fit a linear output to the number of sources responding per
probe. This estimates activity, without using future labels or acceptance
commands. Rebuilding the weights removes stale influence after forgetting.
The model influences experiment order only. It cannot certify a program.

* Above 3,072 survivors use the learned ranking, falling back to the first
  separating witness with fewer than two sources. The ranked mode always
  uses this path. Horizon zero means no exact partition scoring.
* Otherwise minimize the sum of squared answer bucket sizes followed by
  the largest bucket. This minimizes expected remaining size under a
  uniform prior. The learned score and probe order break ties.
* In expanding mode with at most 24 survivors and two free observation
  slots, choose the best second probe separately in every first-answer
  bucket. Minimize total second-step collision mass, worst leaf, then
  immediate cost. Recompute after receiving the actual answer.
  Thresholds are deterministic work budgets, independent of host timing.

The 20-row limit reserves the original 16-element validation signal
and a second control `[2,0,-1,-2,1,1,-1,0,2,-1,1,0,-2,1,2,0,-1]` with
seed -2. Neither control resolves ambiguity. A disagreement vetoes the
candidate. A missing control prompts a validation question.

A candidate records the two anchor tasks and evidence references.
Composition schemas v1, v2 and v3 distinguish exact inheritance, a free
coefficient and independent expansion. In v3 the parents authorize the
search and do not imply algebraic derivation. Only a separate positive
decision-bound outcome makes the triple reusable in
`from verified feature operations.` for a prefix sequence. Compaction
blocks reuse through a missing parent. Forgetting removes dependent
records. A negative observation quarantines the corresponding terms.

Run the durable examples and independent enumeration checks with
`python -m pytest -q acceptance/syn_agent/test_expanding_design.py acceptance/syn_agent/test_feature_composition.py`.

### Method and scope

[Ouyang et al.](https://arxiv.org/abs/1710.03319v2) motivated the
construction of descriptors from simple operations. [Brunton et al.](https://arxiv.org/abs/1509.03580v1)
motivated sparse support over nonlinear columns. Here the generator is
small enough for an exact finite search. Recent preprints on
[library dependence](https://arxiv.org/abs/2612.11976v2) and
[structural uncertainty](https://arxiv.org/abs/2610.42024v1) motivate
separate recovery and disagreement checks. These are engineering
adaptations. Their numerical results do not describe this policy.

### Authority and information boundary

Feature search reads the scoped task and reference sources supplied by
the existing LOCAL adapter. It does not open files or evaluate lesson
text. The worker contract includes public acceptance command arguments.
The policy does not use these as examples, invoke the commands, inspect
the independent oracle or update verification state. It submits a patch
candidate. Synapse owns application, C1, verification, decision history
and project memory. Agent memory is explicit configuration data. An
operator may carry this state and a bound outcome summary after canonical
resume. This summary includes status and oracle resolution, without the
oracle implementation. The existing TRUSTED_PROCESS profile assumes
trusted transport code and does not provide an OS sandbox against a
hostile adapter.
