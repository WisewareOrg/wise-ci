# 0007 — Decide coverage from the measured report, not the tool's threshold

**Status:** accepted
**Decided:** 2026-12-23 (wise-ci issue 169 design)
**Rev:** 1

## Revisions

- **rev 1** — 2026-12-23 — first written (wise-ci issue 169 add the language checks to the wise-ci entry).

## Question

How do the Go, TypeScript, and C and C++ coverage checks decide that product code no measured test reaches fails
(LANG-5)? The population each decider judges is product code, test code told by name (LANG-17). Shell code is not
measured for coverage (shell.md, "LANG-5 for shell"), so it is outside this decision. The Python coverage check
keeps coverage.py's report as its decider, which this decision does not change.

Constraints: each language's coverage tool writes its own report; a system-tier file that ran must fail in every
language (PROCESS.md TST-14); the gate states no percentage (TST-15, TST-16).

Criteria, fixed before any option was evaluated:

1. **A file never measured fails**, not only a measured file's unreached line.
2. **One judge per fact**: no second decider that fails for the same defect (TST-4).
3. **The run's own status stays legible**: a failed test and unreached code read as different causes.
4. **Proven once**: "a line or branch at zero fails" is proven in one place, not once per language against its tool.

## Options

- **A. Each tool's own fail-under**, with a separate guard that the population is complete.
- **B. One decider over a per-file report**: each check reads its tool's report into one per-file shape of lines and
  branches with their counts, hands the decider its population and its system-tier files, and the decider fails each
  file absent, each line and branch at zero, and each system-tier file reached.
- **C. B, with the Python coverage check folded in now.**

## Method

Testing: each tool's report and exit statuses measured on seed projects (Go 1.26.12, gcovr 8.9, Vitest 5.1.2 with
`@vitest/coverage-istanbul` 5.1.2), and qualitative evaluation against the criteria (NASA/SP-2016-6105 Rev 2
§6.8.1.2.3).

## Evidence

Measured 2026-12-23:

- **gcovr 8.9**: a source compiled with `--coverage` and never run is reported at 0%; a source never compiled is absent
  from the report, so a threshold over the report passes it (criterion 1). Its threshold exit statuses are 2 for lines,
  4 for branches and 6 for both, each naming a percentage, and an empty report fails the threshold at 0.0%.
- **Go 1.26.12**: the coverage profile repeats each block once per test binary, with that binary's count (18 lines for
  6 distinct blocks in a three-binary run), so it must be summed per block before any judgement; a package left out of
  the package list contributes nothing.
- **Vitest 5.1.2**: a failing test and a failed threshold both exit 1, so the status cannot tell them apart
  (criterion 3). A file named by the include pattern that no test imports appears at 0%.
- **A**: every language already needs the per-file read, for "a system-tier file ran" and for a file absent from the
  report, so a threshold beside it is a second judge of a fact the read decides (criterion 2), and "a zero line fails"
  would be re-proven against each real tool (criterion 4).
- **B**: one table of hand-built per-file maps proves every decider fact with no tool; each consumer proves only how
  its tool's report reads into the shape and which population it hands over.
- **C**: coverage.py, given the population, lists every file of it, so its report has no missing half to guard; the
  Python check's approved cases stand against it, and nothing in issue 169 needs the change.

## Decision

B. It is the one option that fails a never-measured file, keeps one judge per fact, reads the run's status apart from
its coverage, and proves the decision once. A judges each fact twice and reads Vitest's status worse; C folds in a
check whose report already lists its population, for no need.

Costs it accepts:

- Each consumer owns the read of its tool's report into the shared shape, so a tool's format change is that check's
  defect to find.
- The decider is wise-ci's own code, so a defect in it reaches every language at once, where a tool's threshold would
  fail one.

## Reopen if

- A coverage tool's report can no longer be read per file and per line or branch.
- A language gains a coverage tool whose report lists every file of the population and reads the run's failure apart
  from its coverage, so the shared decider would add nothing for it.
