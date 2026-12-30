# Verified polynomial fragments in LOCAL mode

This experiment uses the existing STDIO agent, durable transition and
operator carry. No transport change or external model is required. All
synthesis, admission, scoring and rendering logic lives in agent.syn.
Use an operator-controlled configuration and re-admit the changed policy.

## Scope of a lesson

Start with two ordinary polynomial lessons. Each task statement follows
`Implement NAME in PATH from polynomial examples using a, b, 1 and +, -, * at depth <= 2.`
Run each task with a distinct identity and use the normal carry export.
For a subsequent task, opt into this smaller, evidence-dependent family
with the exact statement below.

```text
Implement forecast in src/calc.py from verified polynomial fragments at depth <= 3.
```

This mode still requires verified fragments. A candidate from this mode
must also be unique in the full depth-three grammar. The broader grammar
can be requested directly with the following task statement.

```text
Implement forecast in src/calc.py from polynomial examples using a, b, 1 and +, -, * at depth <= 3.
```

This second form does not require learned evidence. It does not award
a fragment, intermediate recipe or derived provenance to the solution.
If new data refutes the last fragment candidate, fragment mode returns
NO_HIERARCHICAL_FIT. A caller seeking an independent solution must select
the broader task explicitly. Depth-two and template-only tasks keep their
own scopes.

The existing input contract requires a matching stub and 3 to 8 distinct
nonnegative input pairs in a syn-study block. Values have magnitude at most
256. This example deliberately leaves several hypotheses open.

```python
# syn-study forecast
# inputs: nonnegative
# case: 0 0 0
# case: 0 1 0
# case: 1 0 0
# end-study
def forecast(a, b):
    raise NotImplementedError

```

On NEED_EXPERIMENT the review contains a next_experiment observation.
Read its a and b, obtain the true value independently, append that case
before end-study and issue a new task. Never copy a predicted label into
the lesson without checking. The agent cannot consult the hidden oracle.
No patch or positive learning event is produced by a question. Example
labels restrict search and never constitute verification of a proposal.

## Grammar and evidence

1. A proper subtree is a single non-identity branch shared by two retained,
   positively labelled source trees with different root operations,
   tasks, proposals and verification references. Canonicalization renames
   arguments by local first use. Equal slots stay tied and 1 is a literal.
   For each source, enumerate equivalent depth-two decompositions
   no longer than its canonical rendering. Test equivalence by the full
   grid described below. A source votes once per distinct fragment.
   The first supported pair in sample order supplies the provenance.
   A negative source vetoes its fragment. A compacted source cannot vote.
2. Given F and both orders of the input variables, construct
   G = F(x,y) op t for addition, subtraction and multiplication and
   t - F(x,y) for reverse subtraction. t is y, or x if F uses both inputs.
   A level-two proposal carries a bounded poly.recipe/v1 record and two
   task keys. Only independently verified, decision-bound feedback permits
   subsequent reuse. An explicit negative verdict vetoes that recipe.
3. Resolve both parent keys again before composing F(G(x,y),y),
   G(F(x,y),y) or G(x,F(y,x)). The intermediate must be independent
   from both parents and from the target task. The result carries three
   transitive task keys. Terminal expressions cannot teach another level.
   FORGET removes dependent evidence. COMPACT leaves training weights in
   place but excludes the compacted basis from this search.

Search is bounded at four fragments and eight verified intermediate
recipes. Exceeding either cap refuses the task. This search operates
on arithmetic expression trees. It does not establish equivalence of
arbitrary programs or protect against targets beyond the stated grammar.

## Counterexamples and uniqueness

The wider grammar has leaves a, b and 1, with binary +, - and * up to
three levels. Maximal degree in each variable is eight. Two expressions
agree everywhere exactly when their difference vanishes on the 9 by 9
grid of consecutive integers starting at zero. Fixing either argument
gives nine roots of a univariate polynomial of degree at most eight.
Applying this argument again to the coefficients proves the claim.
Grid labels are predictions used for equivalence, never observations.

Enumeration gives 19 distinct depth-one and 330 depth-two polynomials.
The operator set includes multiplication by one, so each shorter expression
can also be represented at the root. Index the right children by value on
an observed input. For each left child, query the value needed by each
operation. For a nonzero product, require exact divisibility and a nonzero
factor. For a zero product put the zero factor on the right by symmetry.
Recheck every surviving pair on all observations. Deduplicate the full
vectors before issuing the depth_three_unique observation. With no fit,
direct mode returns NO_WIDE_FIT. A counterexample is an input and two
compatible expressions with different predictions. Only an independent
label can determine which prediction is wrong.

The cap is 2048 matching syntactic pairs before final deduplication.
At the cap a partial search cannot authorize a patch. It can suggest a
split marked partial on inputs 0..2, where even unvisited expressions
are bounded by 256 in magnitude. Otherwise it returns WIDE_SEARCH_LIMIT
or EXAMPLE_LIMIT. Partial splits do not report a total candidate count.

## Experiment selection

While several fragment hypotheses fit, choose a probe within that family.
Once one survives, challenge it against the wider grammar. With multiple
distinct fits in a complete search, consider only inputs on the grid
whose predictions all fit the lesson value limit.
Minimize the largest answer class, then the sum of squared class sizes,
then the lexicographic input pair. This optimizes worst-case survivors
and breaks ties by expected survivors under a uniform hypothesis prior.
A previously observed input cannot split the fits. If no admissible input
splits them, or the eight-example budget is exhausted, abstain.

The acceptance file test_fragment_learning.py tests the durable contract
with explicitly synthetic feedback. A separate local Gold experiment
checks provenance and canonical resume through the unchanged operator path.
