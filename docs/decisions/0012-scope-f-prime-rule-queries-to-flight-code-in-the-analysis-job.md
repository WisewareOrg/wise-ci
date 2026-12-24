# 0012 — Scope F´-rule queries to flight code in the analysis job

**Status:** accepted
**Decided:** 2026-12-23 (wise-ci issue 169 design, folding wise-ci issue 175)
**Rev:** 1

## Revisions

- **rev 1** — 2026-12-23 — first written (wise-ci issue 169 add the language checks to the wise-ci entry).

## Question

How are the results of wise-ci's F´-rule queries confined to flight code? Four F´ rules (CPP-1's dynamic memory after
initialization, CPP-3's system typedefs, and the style guide's instance and static member access) are decidable by
CodeQL over the call graph or the syntax tree, and govern flight code alone (CXX-1). Flight code is defined by what a
compile depends on, and a CodeQL configuration cannot scope one query to a file set computed from compile
dependencies.

Constraints: the clang-tidy part already tells flight code per compile entry; the analysis runs in the job with no
write grant (ADR 0010 rev 1) and the queries ship in wise-ci (ADR 0011 rev 1).

Criteria, fixed before any option was evaluated:

1. **One definition of flight code**, shared with the check that already applies it.
2. **No repository code where the write token is** (OSPS Baseline OSPS-AC-04.02).
3. **A result never dropped silently**: every drop is counted and printed, and a repository whose flight code cannot
   be told fails closed.

## Options

- **A. Each query approximates flight code itself**, inside its own logic.
- **B. clang-tidy custom checks** in place of the four queries.
- **C. The analysis job drops a result of an F´-rule query whose location is outside the flight files**, computed by
  wise-ci's one flight-code definition from the repository's compile commands after its stated build.

## Method

Testing (CodeQL CLI 2.27.7 over one seed database shaped as an F´ deployment, and clang-tidy 23.1.8's custom checks
over seed files, threads and memory capped), and qualitative evaluation against the criteria (NASA/SP-2016-6105 Rev 2
§6.8.1.2.3).

## Evidence

Measured 2026-12-23:

- The four queries fired on their seeds and passed their valid neighbours over the seed database. A CodeQL
  configuration scopes the files extracted, not the files one query's results may lie in, so a query run over every
  extracted file reports outside flight code too.
- **A**: each query would hold a second definition of flight code beside the clang-tidy part's, free to drift from it
  (criterion 1), and CodeQL's database holds no compile-dependency list to read it from.
- **B**: clang-tidy's query-based custom checks have no call graph, which CPP-1's "reachable from a handler" needs, and
  two matcher forms for an implicit `this` did not build.
- **C**: the dependency lists are written by preprocessing each compile entry, the form the C and C++ warnings part
  already writes, and the flight files come from the one definition the clang-tidy part uses (criterion 1). The drop
  runs in the analysis job, which holds no write grant, after the repository's stated build (criterion 2). Each drop is
  counted and printed beside the untracked-file count, and a SARIF holding an F´-rule result in a repository that
  names no compile commands fails the leg, closed (criterion 3).

## Decision

C. It keeps one definition of flight code, runs where no write token is, and drops nothing unprinted. A duplicates the
definition; B cannot express CPP-1.

Costs it accepts:

- The analysis job preprocesses every compile entry, after the stated build, so the leg's duration grows by it.
- An F´-rule result on a file outside flight code is not stored, so it never appears as an alert to read.
- A repository with C or C++ and F´-rule results must name its compile commands.

## Reopen if

- CodeQL gains a file-set scope per query.
- The flight-code definition comes to need the compiler where the analysis job cannot run it.
