# Testing

How a check in wise-ci is tested.

## Every case is a test

Every case is a test, and this is test-driven development: the test is written first, then the code
that makes it pass. Defensive code is allowed only where a test can reach it; code no test can reach
does not belong. A case file carried over from the repository a check migrated from is a seed of
cases, not an exhaustive list, and a test owes it no naming or traceability.

## Where tests live

A check's tests sit beside the code they specify, in `wise_ci/<check>/` as `*_test.py`, with a check's
own test helpers in its `fixtures.py` and the helpers many checks share in `wise_ci/_testing/`.

A check about a language's code may be written in that language; a general-purpose check defaults to
Python. A Python check is tested with pytest, and test dependencies are pinned with uv, in
`pyproject.toml` and `uv.lock`. How a check in another language is tested is decided with the first
such check.

## Real dependencies where possible

A test uses the real thing where possible, and mocks only a dependency it cannot use for real, such
as the GitHub API. A test creates its defective input on the fly, in a temporary folder, so nothing
defective is committed for wise-ci's own checks to trip on. A test gives the same result on any
machine and in CI: the machine's own git configuration is shut out, and each case sets any CI-only
environment variable the check reads, such as `GITHUB_ACTIONS`.

## In CI

[`../.github/workflows/wise-ci.yml`](../.github/workflows/wise-ci.yml) runs every check on the tree
through the one `wise-ci` job, which fails when any check failed or was not judged. That gate is each
check's integration test on the repository itself. On a clean repository it only ever passes, so the
failing direction is proven by the check's own tests. A job that runs no check, or one that discovers
no check, cannot read as a pass: the runner prints `wise-ci: no check found under wise_ci` and exits 1
itself, so neither property depends on a job list.

How a check is written, and what it must define, is in [`../README.md`](../README.md) § Writing a
check.

CI runs every pytest command through a `just` recipe, never the tool directly, so a broken recipe
fails the CI step that calls it the same way it would fail a developer running it by hand. The
`test-plain` job of `ci.yml` sits outside the entry, since a gate cannot be the only judge of itself: it runs
`just test-plain`, every test in the tree with no coverage and nothing excluded. The entry's `python` check runs
the suite again under coverage with the settings the package ships (`wise_ci/python/coverage.toml`), measured by line
and branch over every tracked `.py` file whose path does not name test code or is listed under
`[tests] product-code` in `wise-ci.toml` and not under `[tests] test-code`, and failing under 100%. `[tests] system` locations run
apart from that measure and still fail the check when a test in them fails. `just test` is
a local convenience that reads the `[tool.coverage]` tables of `pyproject.toml` instead.

`just test` measures the `wise_ci` package: `source = ["wise_ci"]`, `include_namespace_packages`
so a file no test imported reports at 0% rather than going unlisted, and `branch = true`. Test code and the `system/` tier are omitted from the measure (`omit` in `pyproject.toml`), so a stray `.py` file with no test fails the floor.

## Running tests locally

`just --list` shows every recipe. `just test-plain` runs every test in the
tree, no coverage, nothing excluded. `just test` runs the same suite in parallel, the system tier left
out, with the 100% floor from `pyproject.toml` (its `[tool.pytest]` and `coverage` tables); the
command lines are in the `justfile`. `just test-plain` is the same locally and in CI; `just test` is not the entry's
measure (above).

The tests of `arch` and `pr_title` run the real LikeC4 and commitlint, and those of `typescript` the shipped TypeScript tools, which the session's `npm_cache`
fixture installs once per session into a session-owned cache: they need the npm registry at a
session's first install, and `git` on `PATH`. The coverage tests of `typescript` run the real Vitest and Playwright over
the package whose lock is committed in `wise_ci/_testing/typescript_package`, installed once per session, so they also
need Playwright's download of Chromium.
