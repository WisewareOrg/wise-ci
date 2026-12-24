# 0009 — Analyse C and C++ with no build

**Status:** accepted
**Decided:** 2026-12-23 (wise-ci issue 169 design)
**Rev:** 1

## Revisions

- **rev 1** — 2026-12-23 — first written (wise-ci issue 169 add the language checks to the wise-ci entry).

## Question

How does the CodeQL analysis of a repository's C and C++ obtain the code it extracts? A traced build runs the
repository's build; no build sees only the files present when the extractor runs, and code whose types come from
headers the repository fetches or generates loses the findings on those types.

Constraints: the workflow text is the same in every repository (ADR 0003 rev 2); a repository's build is the command it
states (ADR 0005 rev 1); the analysis runs in a job with no write grant (ADR 0010 rev 1).

Criteria, fixed before any option was evaluated:

1. **Token separation** (OSPS Baseline OSPS-AC-04.02): no repository-authored or dependency code where the write token
   is.
2. **The alerts the leg must see**: a finding on a tracked unit's code is not lost because a header it includes was
   absent.
3. **The population** (LANG-1): only findings located in tracked files count.
4. **Extraction cost**: the leg extracts the repository's own units, not every source a fetched tree holds.
5. **One job shape for every leg.**

## Options

- **A. `build-mode: none` over the checkout.**
- **B. `build-mode: none` over the tree the repository's stated build leaves**, extraction limited to the tracked C and
  C++ files, and every result outside a tracked file dropped before the upload.
- **C. A traced `manual` build through the repository's stated build.**
- **D. The CodeQL CLI run in the job that runs the checks.**

## Method

Testing (CodeQL CLI 2.27.7 with `codeql/cpp-queries` 1.10.2, threads and memory capped, over seed trees and over
WiseGncDesign's checkout and built tree), and qualitative evaluation against the criteria (NASA/SP-2016-6105 Rev 2
§6.8.1.2.3).

## Evidence

Measured 2026-12-23:

- **A**: two copies of one seed, with and without an F´-style header defining its numeric typedefs, analysed under
  `none` with AV 162, AV 180 and AV 202: 7 alerts with the header, 4 without; every alert on an F´-typed expression
  vanished, and the native-typed controls stayed (criterion 2). WiseGncDesign's C++ uses F´ types in at least 10 of its
  21 C and C++ files, and its F´ tree is fetched by its build and gitignored.
- **B**: with the header present in the source root, AV 180 fired at the F´-typed line, and the native-typed control
  fired with and without it. `none` compiles nothing and runs no repository build: it indexes the folder and resolves
  each include against the headers found there. Over WiseGncDesign's built tree with no extraction limit, `none`
  indexed 2010 source files, F´'s and Eigen's included, a run that exhausted the measuring host's memory; with the
  extraction limited to the tracked files it extracted the 11 tracked sources in 7 seconds (criterion 4). A result
  located in an untracked header that a tracked unit includes survived `paths`, `paths-ignore` and both, so the drop
  after the analysis is what holds criterion 3.
- **C**: it needs a build command the repository does not state (its stated test command also runs the tests),
  traces 4 to 9 minutes of build (WiseGncDesign's traced build and analysis took 7 min 45 s to 9 min 28 s), and adds
  nothing for the headers `none` already resolves in B.
- **D**: its results would need a record form other than a code-scanning dismissal, it duplicates the leg, and an
  upload from that job puts the write grant beside the repository's build (criterion 1).
- B runs the same job shape as every other `none` leg; only its input tree differs (criterion 5).

## Decision

B. It keeps the findings that A loses on types from fetched or generated headers, runs no repository build in the
extractor, extracts only the repository's own units, counts only findings in tracked files, and keeps one job shape.
A loses alerts; C adds a build command and its cost for headers B already resolves; D puts the write grant beside the
build.

Costs it accepts:

- The repository's stated build runs a second time in the run, in the analysis job, and the leg's duration grows by it
  (ADR 0005 rev 1).
- A file whose preprocessing depends on what only a build defines, such as an include named by a macro, is not
  extracted under `none`; cpp.md's analysis row states the loss, and the leg's review fails each such file as an
  alert.
- Alerts that a traced build alone would find are not sought.

## Reopen if

- A result that a tracked unit's own code owns is lost under `none` with every header present.
- Limiting extraction to the tracked files stops limiting it under `none`.
- A leg comes to need a traced build.
