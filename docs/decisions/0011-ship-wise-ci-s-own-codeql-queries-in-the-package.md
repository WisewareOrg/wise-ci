# 0011 — Ship wise-ci's own CodeQL queries in the package, named to the leg by their installed path

**Status:** accepted
**Decided:** 2026-12-23 (wise-ci issue 169 design, folding wise-ci issues 173 to 175)
**Rev:** 1

## Revisions

- **rev 1** — 2026-12-23 — first written (wise-ci issue 169 add the language checks to the wise-ci entry).

## Question

How do CodeQL queries that wise-ci writes itself reach a repository's C and C++ analysis leg? cpp.md holds AV 203's
floating-point overflow and four F´ rules by queries no published pack carries, so wise-ci writes them, and the leg
must analyse them beside the bundle's own.

Constraints: the leg's query configuration is text the matrix job prints and the analysis job's `init` reads, so it
cannot carry files; the workflow text is the same in every repository and names no wise-ci version of its own
(ADR 0003 rev 2).

Criteria, fixed before any option was evaluated:

1. **The installed wise-ci's queries**: the leg analyses exactly the queries the repository's pinned wise-ci holds,
   with no second pin.
2. **One rule** for wise-ci's own run and a consuming repository's.
3. **Nothing fetched** that the repository's lock does not fix.
4. **Fails closed** when the queries are absent.

## Options

- **A. A local `uses:`** naming the installed package's query directory, a path the entry computes and prints into the
  configuration.
- **B. A remote `uses: WisewareOrg/wise-ci/<path>@<commit>`**, the commit read from the installed distribution's
  PEP 610 `direct_url.json`.
- **C. A pack published to the GitHub container registry** and named in `packs:`.

## Method

Testing (CodeQL CLI 2.27.7, a seed repository holding the pack below a gitignored hidden directory, threads and memory
capped), a reading of PEP 610 and of wise-ci's own install, and qualitative evaluation against the criteria
(NASA/SP-2016-6105 Rev 2 §6.8.1.2.3).

## Evidence

Measured or read 2026-12-23:

- The pack declares `codeql/cpp-all` with no version; `pack install` downloaded nothing and wrote an empty lock, since
  the bundle's own `cpp-all` resolves it, so the pack keeps no pin of its own (criterion 3).
- **A**: a configuration whose `queries:` names `./.venv/lib/python3.12/site-packages/<package>/<queries>` resolved at
  `database init`: the generated query suite listed every query of the pack, and the analysis ran them, the pack's
  marker query firing in the SARIF. A path that does not exist failed `init` with exit 2 (criterion 4). The relative
  path resolves against the current directory, not the source root, so it holds only where the CLI runs from the
  repository root. The matrix job and the analysis job each run the entry over the same lock and interpreter pin, so
  both hold the same installed directory (criteria 1 and 2).
- **B**: wise-ci is public, so the form is viable. PEP 610's `direct_url.json` is absent for wise-ci's own editable
  install, so wise-ci's own run would need a second rule reading the run's commit (criterion 2), and the leg would
  fetch at analysis time what the lock fixes only by commit.
- **C**: a release process and a registry credential for one pack, and a version in the configuration beside wise-ci's
  own pin (criterion 1).

## Decision

A. It analyses exactly the installed wise-ci's queries, by one rule for every repository wise-ci's own included,
fetches nothing, and fails the leg when the path does not resolve. B needs a second rule for wise-ci's own run; C a
second pin and a release process.

Costs it accepts:

- The path depends on the CLI's working directory being the repository root when `init` runs, which the action's
  behaviour, not wise-ci, sets; a refusal drops the leg, which the code-scanning check reads as "not judged".
- The queries move only with wise-ci's own pin, so a query fix reaches a repository with its next wise-ci update.

## Reopen if

- The action refuses a local `uses:` below the repository's virtual environment.
- The matrix job's and the analysis job's environments can differ, so the printed path names another directory.
