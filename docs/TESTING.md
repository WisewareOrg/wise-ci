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

No case reads a live advisory service. The audit checks' cases are answered from the captured advisories in
`wise_ci/_testing/advisories/`, which a session-wide mitmproxy serves, so a case's result is a function of the
revision and not of what a service holds on the day.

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
pytest job of `ci.yml` sits outside the entry, since a gate cannot be the only judge of itself:
`test-plain` runs `just test-plain`, every test in the tree with no coverage but the query-set contract test's CodeQL CLI classes, which
run in the measured job and not in this one, whose mise step skips the CodeQL bundle.
The measure is the entry's: its `python_coverage` check runs wise-ci's own tests measured and fails
under 100% over the product code, which [`../wise_ci/python_coverage/README.md`](../wise_ci/python_coverage/README.md)
defines. `wise-ci.toml` states the `system/` tier, which that run leaves out, and wise-ci keeps no
coverage configuration of its own.

## The toolchains the tests need

A test never skips for want of a toolchain. Each language's shared builder in `wise_ci/_testing/` asserts, as its
setup's own check, that the toolchain wise-ci's root `mise.toml` pins (`go`, `node`, bash and the C++ compiler among
them) is on `PATH` at that version, and fails in one sentence naming the tool, the version expected and the one found.
Run `mise install` at the root first; a host without the pin fails every case that needs it, never passes it.

## Running tests locally

`just --list` shows every recipe. `just test-plain` runs every test in the tree, no coverage, but
the CodeQL CLI classes of `wise_ci/cpp/codeql_test.py`; its command line is in the `justfile`. The measured run is `uv run --locked wise-ci python_coverage`.
Both are the same locally and in CI.

The tests of `arch` and `pr_title` run the real LikeC4 and commitlint, which the session's `npm_cache`
fixture installs once per session into a session-owned cache: they need the npm registry at a
session's first install, and `git` on `PATH`.

On a host whose pinned conda binaries load only through a loader variable, such as NixOS under nix-ld, the `shell_tests` rows
fail locally because the check's environment passes no loader variable. The same host cannot run the CodeQL
contract test (`wise_ci/cpp/codeql_test.py`'s CLI classes) either: the CodeQL CLI needs `/bin/bash` and `/bin/sh`, which
a NixOS host lacks, so that test runs in CI.
