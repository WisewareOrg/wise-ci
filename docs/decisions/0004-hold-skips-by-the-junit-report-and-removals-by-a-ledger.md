# 0004 — Hold a skipped test by pytest's JUnit report, and a removed test by a ledger plugin

**Status:** accepted
**Decided:** 2026-12-23 (wise-ci issue 169 design, on the skip-holder study for WisewareOrg/.github issue 23)
**Rev:** 1

## Revisions

- **rev 1** — 2026-12-23 — first written (wise-ci issue 169 add the language checks to the wise-ci entry).

## Question

How does the Python coverage check fail a measured test run in which a collected test did not run as a test? The
need: a test that is skipped, or removed from the run after collection, leaves the run green and its unit unreached by
nothing a percentage shows (PROCESS.md TST-7). Reach alone does not hold it: a skipped parametrised case and an
imperative skip leave every line reached, because the body ran for the other cases or the skip line itself ran.

Constraints: the tests are the repository's own, run by the repository's pytest; pytest exits 0 with skips; a
repository's `conftest.py` can change the collection through any hook.

Criteria, fixed before any option was evaluated:

1. **Every form caught**: a marker skip, a skipped parametrised case, an imperative skip, a module skipped at
   collection, and a collected case removed by any hook, each fails, naming the case.
2. **Fails closed**: when the mechanism cannot tell, the verdict is "not judged", never a pass.
3. **No repository exemption**: nothing a repository holds can allow a skip (LANG-2).
4. **Supply chain**: no dependency without a maintained release history.
5. **One form across languages**: the Go, TypeScript and C and C++ coverage checks read their runners' reports, so the
   Python reading should take the same shape.

## Options

- **A. pytest's JUnit report**, written to a temporary file and read by the check.
- **B. The check's own plugin** recording skips through pytest's report hooks.
- **C. pytest-fail-on-skip.**
- **D. pytest-error-for-skips.**

For a removed case, which leaves no report at all:

- **E. A `pytest_collection_modifyitems` wrapper** comparing the items before and after the hook.
- **F. The collected items against `session.items`** at session end.
- **G. A ledger**: every collected case against every case that produced a teardown report, at session end, with a
  JUnit testsuite property written only when the ledger ran.
- **H. A collect-only pre-run** compared with the JUnit report.

## Method

Testing (each form measured against seeded `conftest.py` files on pytest 9.2.0) and a survey of the published plugins
on PyPI, with qualitative evaluation against the criteria (NASA/SP-2016-6105 Rev 2 §6.8.1.2.3).

## Evidence

Skips, measured 2026-12-22 on pytest 9.2.0, and read on PyPI the same day:

- **A**: a marker skip, a skipped parametrised case, an imperative `pytest.skip()`, a module-level skip and a
  module-level `importorskip` each appear as a `<testcase>` holding `<skipped>`. A missing, unparseable or empty report
  is a fact the check can read, so it is "not judged" (criterion 2). Go's, Vitest's and the C and C++ runners' reports
  are read the same way (criterion 5). A removed case has no `<testcase>` at all, so A cannot see it.
- **B**: about 25 lines over `pytest_runtest_logreport` and `pytest_collectreport`; without the collect hook the
  `importorskip` module went unnamed. An in-process verdict has no failure channel of its own: a session hook calling
  `os._exit(0)` leaves status 0 and no verdict, so B would need a report file of its own, which is A rebuilt. It also
  reimplements pytest's own skip and xfail classification.
- **C**: version 2026.12.16.1, first released six days before the survey, two releases. Its `allow_skip` setting is a
  per-repository exemption list (criterion 3), which the check would have to clear on every run.
- **D**: version 2.0.2, last released in 2019, classifiers up to Python 3.8 (criterion 4).

Removals, measured 2026-12-23 on pytest 9.2.0, every row with exit 0 before any holder:

| Route | A | E | F | G |
|---|---|---|---|---|
| a `conftest.py` hook removing a case from the items | not seen | caught | caught | caught |
| `-k` or `--deselect` set by a `conftest.py` | not seen | caught | caught | caught |
| a later-registered `tryfirst` wrapper removing after its `yield` | not seen | not seen | caught | caught |
| a `pytest_collection_finish` hook trimming `session.items` | not seen | not seen | caught | caught |
| a `pytest_runtestloop` hook running two of four items | not seen | not seen | not seen | caught |
| a `pytest_runtestloop` hook running none | "not judged" | not seen | not seen | caught |
| a `conftest.py` unregistering the plugin | n/a | not seen | not seen | not seen |

- Skips and removals are disjoint: a skipped item still produces its reports, and a collection-time skip has no item,
  so no plugin sees a skip change and no JUnit record exists for a removed item.
- **G**'s property: a plugin unregistered in `pytest_configure` left no property, and a registered one wrote it, so a
  report without it reads as "the ledger did not run", "not judged". A fixture alone survives unregistering, so the
  property is keyed on the ledger's own state.
- **G** acts only when pytest's status is 0 or 1: a collection error beside a removal printed no ledger line, so a
  status of 2 to 5 yields no second finding.
- **H**: the same `conftest.py` removes the case from the pre-run, and the run doubles.

## Decision

A for skips, and G for removals: two mechanisms, each holding what the other cannot see. A catches every skip form,
fails closed on an unreadable report, needs no dependency, and is the shape every other language's coverage check
reads. G catches every removal route measured, including the three that E misses and the partial run loop that F
misses, and its property turns an unregistered ledger into "not judged". B is rejected because it rebuilds A without
A's failure channel; C for its exemption list and its age; D as unmaintained; E, F and H as evaded.

Costs it accepts:

- The check ships a pytest plugin, production code of a gate, whose every removal route is a permanent test.
- The plugin depends on pytest's hook names; the check declares pytest's version below its next major.
- A `conftest.py` that writes the property itself after unregistering the ledger defeats it. That is a deliberate act
  against the gate, the class of editing the gate's own flags, and is left to review.

## Reopen if

- A pytest release stops writing a `<skipped>` element for one of the skip forms, or stops calling one of the three
  hooks the ledger reads.
- A route is found that removes a collected case while the ledger's property is written and no ledger line prints.
