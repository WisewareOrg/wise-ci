# 0002 — Define the org Python standards once in wise-ci, run them by one command

**Status:** accepted
**Decided:** 2026-12-22 (the declared-table floor study, WisewareOrg/.github issue 23 design)
**Rev:** 3

## Revisions

- **rev 3** — 2026-12-23 — narrowed to how a repository's ruff configuration is held to the check's; which tools the
  check runs, the type checker among them, and their configuration leave the ADR, because a tool the organization's
  language standard states gets no ADR (ADR template § What earns an ADR), and the check's README states what the
  check runs (wise-ci issue 169 add the language checks to the wise-ci entry).
- **rev 2** — 2026-12-23 — consumption, meaning how a repository takes and runs the Python checks, its one command and its required context included, superseded by ADR 0003 rev 1 (wise-ci issue 158 make wise-ci one entry that a repository pins once and runs once).
- **rev 1** — 2026-11-22 — first written (wise-ci issue 93 build the org Python standard).

## Question

How is a repository's ruff configuration held to the settings the Python check ships? The need: the organization's
Python standard is one configuration in every repository (LANG-2), and a repository cannot opt out by editing its own.

Constraints: the editor's ruff reads the repository's own configuration (the ruff language server discovers
`pyproject.toml` and `ruff.toml`, and its default `editorFirst` preference still merges the file it finds), so ruff's
configuration cannot live only in wise-ci; a repository's own source roots and its Python version are its facts.

Criteria, fixed before any option was evaluated:

1. **CI judges the shipped settings**: what ruff resolves in CI equals what the check ships.
2. **The editor judges as CI does**: the file the editor's ruff reads is the file CI's ruff reads.
3. **A structure, not a parse**: agreement is held without parsing a tool's printed output.
4. **One definition**: adding or changing a rule is one edit in one place.
5. **The repository's facts reach ruff** as the editor sees them: its source roots and its inferred target version.

## Options

- **A. The exact key allowlist**: the floor holds each allowed key's value as a constant and rejects any other key.
- **B. Equality of the declared `[tool.ruff]` table with one shipped table**, `src` the one key excepted, string lists
  compared as sets and every other list in order, with no other ruff configuration tracked anywhere, and ruff given
  the root `pyproject.toml` explicitly.
- **C. Equality of ruff's resolved settings**, as `ruff check --show-settings` prints them, between the repository's
  configuration and the shipped one.
- **D. A byte-identical committed copy** of a central ruff configuration in each repository.
- **E. `extend`** from the repository's table to the installed check's shipped file.

## Method

Testing (ruff 0.17.8 over seeded configurations, one seed per way resolved settings could differ), a reading of
ruff's editor and configuration documentation, and qualitative evaluation against the criteria
(NASA/SP-2016-6105 Rev 2 §6.8.1.2.3).

## Evidence

Measured 2026-12-22 on ruff 0.17.8 unless stated:

- **A**, as the floor stood at 8dfe5b9: the allowed values are constants in the floor check, beside the allowed keys
  per table
  ([`check.py` lines 20 to 29, 8dfe5b9](https://github.com/WisewareOrg/wise-ci/blob/8dfe5b9aa88bc2c0a1b348e6262996beb0f60616/wise_ci/python_floor/check.py#L20-L29)),
  while the check runs ruff on the repository's table, so each added rule family is an edit to the constants, the
  allowed keys and the walk, a second definition of the settings (criterion 4).
- **B**: every key the shipped table lacks (`extend`, `per-file-ignores`, `exclude`, `builtins`,
  `namespace-packages`, `known-first-party`, `target-version`) is a difference, so equality over the whole table
  rejects it. The deprecated top-level `select` is accepted by ruff with a warning, and is unequal, so rejected;
  `line_length` is rejected by ruff itself. The order of `select` and `ignore` does not change what runs, so they
  compare as sets. An untracked nested `ruff.toml` was honoured by a plain `ruff check` and ignored with `--config
  pyproject.toml`, so the explicit root file closes it; `requires-python` inference and `src` still apply under that
  flag. A nested tracked configuration is held by rejecting it. No tool output is read (criteria 1 to 5).
- **C**: a repository configuration and the same content passed as `--config` differed only in the `Settings path:`
  line, and each seeded difference showed (line length, a dropped ignore, `PGH004` swapped for `PGH003`, an
  `extend-exclude`). But `--config <shipped>` drops the repository's inferred target: `UP040` was reported on the
  repository's file and not under the shipped file, which resolved no target version, so the shipped file would need a
  fixed `target-version`; `src` would need an inline `--config` of its own; `--show-settings` printed only the first
  file's settings, so the stray-file rule is still needed; and the comparison parses printed output, which a ruff
  release can change (criteria 3 and 5).
- **D**: still a copy in each repository, and `src` needs a second source; no gain over B.
- **E**: the installed check's file sits under the virtual environment's `site-packages`, a path that embeds the
  interpreter's minor version and does not exist before the environment is synced. Rejected on the path, not
  measured.

## Decision

B. It holds CI's settings to the shipped table by a comparison of declared TOML, so the editor and CI read the same
file, nothing parses tool output, the shipped table is the one definition, and the repository's `src` and inferred
target reach ruff as the editor sees them. A keeps a second definition; C parses output and loses the inferred
target; D and E keep a copy or a path that does not exist when the editor starts.

Costs it accepts:

- Each repository holds a copy of the table, because the editor reads the repository; the check's failure gives the
  table to paste.
- A repository's `requires-python` above the organization minimum moves ruff's target with it, in the editor and CI
  alike, which only applies more upgrade rules.
- An editor running a ruff other than the pinned one can still disagree with CI; that is not a property of the table.

## Reopen if

- ruff's editor integration can read a configuration outside the repository at a path that exists before the
  environment is synced.
- A ruff setting that the declared table does not show changes what ruff resolves in CI.
