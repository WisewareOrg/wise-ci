# 0004 — Join Playwright's coverage into Vitest's report and judge the one figure there

**Status:** accepted
**Decided:** 2026-12-31 (wise-ci issue 212 count untested files, pull request 213)
**Rev:** 1

## Revisions

- **rev 1** — 2026-12-31 — first written (wise-ci issue 212 count untested files).

## Question

How does the shared TypeScript check judge a front end whose tests are run by two tools, Vitest and Playwright, so
that a line or branch neither tool reaches fails and one that either reaches passes? The need: a Svelte component is
tested by Playwright in a real browser in some repositories and by Vitest in others, and a tested component must not
read as untested. A file no test loads must still fail.

Constraints:

- the organization's TypeScript standard (TS-8) has Vitest and Playwright both run tests, sets a test's tier by what it
  runs and not its runner, measures coverage with the Istanbul provider by line and by branch, and joins the unit,
  integration and contract tests of both runners into one result; LANG-5 leaves a line or branch no measured test
  reaches failing, with no percentage to meet (TST-15, TST-16);
- a repository keeps by hand nothing the check could work out from its own files (ADR 0003 rev 1, criterion 4);
- Playwright's own coverage is V8's, so Istanbul counters must come from the page's instrumented build.

Criteria, fixed before any option was evaluated:

1. **Correct join**: tested code passes and untested code fails, in a repository whose Vitest and Istanbul versions
   are its own, not ours.
2. **Svelte**: a component counts in the form a browser runs, and an unloaded one is listed at 0% in that form.
3. **Fails closed**: if a tool's internals change, or Playwright leaves no coverage, the run errors and does not pass.
4. **Nothing rebuilt**: judging, the report, the failing message and the listing of files no test loads are not
   written again.
5. **Runs in Vitest's browser mode** as well as Node.

## Options

- **A. A Vitest reporter hands Playwright's coverage files to Vitest's coverage step**, which maps, adds, lists
  unloaded files, prints and judges.
- **B. A script of ours** that maps both sides with Istanbul's libraries, joins, judges and prints.
- **C. `nyc merge` and `nyc report --check-coverage`.**
- **D. Vitest's `customProviderModule` setting**, with a provider that adds Playwright's files.
- **E. Vitest's merged reports.**

## Method

Four things were done (engineering judgement, NASA/SP-2016-6105 Rev 2 §6.8.1.2.3, extrapolation from a prototype):

- a prototype of A, B and C over a small package and over a consumer front end's real tests, on Vitest 5.1.2 and 4.1.12
  and Playwright 1.66.1;
- eight cases run against A on both Vitest versions: a component tested in both its states, in one and in none; one a
  Node test loads too; Playwright's tests alone; Playwright leaving no coverage; a file of types alone; and a component
  whose handler never ran, together with the joining of the branches of a file each tool reaches in part;
- a count of the same files' figures under each mapping library;
- a reading of D and E in Vitest's code and documentation.

## Evidence

Measured 2026-12-31.

- **Mapping decides correctness (criterion 1).** The same Playwright figures, mapped by stock Istanbul 5.0.6, matched
  Vitest's own mapping with Vitest 4.1.12 and with Vitest 5.1.2 over its library at 2.1.1. With that library at 2.2.0
  they did not: a plain TypeScript file fully tested in Node joined as 2 of 4 branches. A script that carries its own
  mapping (B) or uses `nyc` (C, Istanbul 4.0.1) therefore fails tested code in some repositories after a lock-file
  update. A takes the mapping of the repository's own Vitest.
- **The server form never joins (criterion 2).** Vitest in Node compiles a Svelte file for a server, which is different
  code: a module with reactive state had 47 branches at other positions and joined with the browser form's 47 as 51; a
  component with no branch had 2 lines against 1 and joined as 1 of 2. A component with a click handler and an effect,
  rendered by a Node test that pressed nothing, passed at 3 of 3 lines with no branches, where its browser form has 6
  lines and 4 branches, none reached. Vitest's `jsdom` environment compiles for a browser: positions matched
  Playwright's in every file tried and the join was right. So the reporter drops the server form of every Svelte file
  and has an unloaded one compiled for a browser.
- **A** gave the expected result in all eight cases on both Vitest versions, added together the branches each tool
  reached, and was counted in Vitest's browser mode (5.1.2). On a consumer front end's real tests it reproduced
  exactly the lines and branches that front end's own coverage gate left unreached, and added 4 seconds to the
  Playwright run.
- **A's dependency (criterion 3).** It replaces three methods of Vitest's coverage provider that are in Vitest's
  published types and not in its guide. Renaming either of the two the prototype used stopped the run with an error;
  the reporter stops by its own test when the third, `isIncluded`, is absent. An empty or missing Playwright result
  fails by the reporter's own test.
- **Vitest's own settings (criterion 1).** The first implementation passed the files to count to Vitest as
  `coverage.include` globs. Vitest matches a glob from its configured root and never counts a file it takes for a test,
  setup or configuration file, so untested code passed under several settings (measured in review, Vitest 5.1.2). The
  reporter therefore answers in Vitest's place which files count, from the check's own list.
- **B** has to repeat what Vitest does: judge, print, and list files no test loads. It carried four Istanbul packages
  (criterion 4).
- **C** has B's mapping fault and Istanbul 4.0.1 besides.
- **D**, read in Vitest 5.1.2's code and not run: browser mode loads the provider module in the browser too, where
  this one cannot run, so criterion 5 fails. Criteria 1 to 4 were not evaluated, since it fails 5.
- **E**, read in Vitest 5.1.2's documentation and not run: it merges Vitest runs only and does not read another tool's
  files, so no Playwright figure enters the result and criterion 1 fails. Criteria 2 to 5 were not evaluated.
- **B** and **C**: criterion 1 fails as above; criterion 4 fails for B as stated and for C because it too must judge and
  print itself; criteria 2 and 3 were not evaluated for either, since neither lists unloaded Svelte files in a
  browser form without further code; criterion 5 was not run.
- **A failure mode that was rejected rather than adopted:** failing a counted file absent from the joined result also
  fails a file that holds only types, which Vitest never reports.

## Decision

Option A. Playwright runs first, leaving Istanbul counters from the instrumented build in one folder; Vitest then runs
with a reporter that adds those files, holds Vitest to the check's list of files to count, drops the server form of
Svelte files and lists unloaded ones in their browser form, and Vitest judges the one figure at 100% lines and branches.
Evidence supports it over B and C because only A cannot disagree with the repository's own Vitest about where code is,
and over D and E because D fails browser mode and E reads no Playwright file, as the Evidence shows.

Costs accepted:

- a Svelte file counts only in its browser form, so a Node test of one counts for nothing in coverage, although it
  still runs and fails if wrong; a product that renders on a server would need another rule;
- the reporter depends on three provider methods outside Vitest's guide, and a Vitest release can stop the run until the
  reporter is updated;
- the repository carries `vite-plugin-istanbul` and a fixture that saves the page's counters, because Playwright
  cannot produce Istanbul coverage itself;
- a Playwright configuration under a non-default name is not run by the check.

## Reopen if

Playwright, or Vitest's guide, gains a supported way to read another tool's Istanbul files and judge them with the
repository's own mapping; or a Vitest release changes the provider so that the reporter cannot be kept working with one
small file; or a front end the organization builds renders Svelte on a server and needs its server form counted.
