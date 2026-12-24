# Security

## What is at stake

A wise-ci check runs inside a consumer's own CI job, with that job's `GITHUB_TOKEN` and whatever
secrets the job can reach. A bad wise-ci change is therefore a change to every consumer's CI.

## Threats, and what covers each

**A bad release reaches consumers with nobody looking.** wise-ci has no tags: a consumer pins a merge
commit, so every update is a digest update, and a consumer extending the `WisewareOrg/wise-renovate`
preset merges it automatically once its own CI is green, at any [version level](README.md#versioning),
with no human review. The preset exempts `WisewareOrg/` packages from its release-age delay, so a
wise-ci change reaches those consumers as soon as it merges. What covers it:

- A consumer pins a commit, which cannot be moved or swapped afterwards, and the `tag immutability`
  ruleset blocks moving or deleting any tag, with no bypass.
- Every change to wise-ci merges through a pull request that every check gates
  ([`docs/CI.md`](docs/CI.md)), and a change that makes a check stricter reaches a consumer as a red
  update pull request before it reaches that consumer's `main`.

What is not covered: wise-ci has one maintainer, so that account is the single point of failure —
whoever holds it can merge a change that automerges everywhere, and that one dependency reaches
every check of every repository. Tag creation is unrestricted.

**A repository widens its copy of the workflow.** A consumer's `wise-ci` job is its own copy of
[`.github/workflows/wise-ci.yml`](.github/workflows/wise-ci.yml), held by that repository's own review
and nothing in wise-ci reads or rewrites it. The copy grants read permissions only. A repository that
widens the job's grant gives that grant, and the job's environment, to every check wise-ci runs. What
covers it: [`README.md`](README.md#consuming-the-checks) says so where it links the file, and the
runner leaves `GITHUB_TOKEN` out of the environment of every check that does not declare
`GITHUB_API`. What is not covered: a widened grant itself, which only that repository's review sees.

**A check leaks a consumer's secret.** A check's output — a log line, an annotation — could carry a
value from the consumer's environment. What covers it: review asks of every output a change adds
whether it carries a secret's value (the reviewer mandates, *Secrets*: https://github.com/tjwise99/dotfiles/blob/main/claude/reviews/pr-content.md).

**Attacker-controlled input reaches a shell.** A consumer's pull request supplies its own file names,
branch names and titles. What covers it: the runner starts every check as a child process from an
argument list, never through a shell. zizmor's template-injection audit covers wise-ci's own workflows ([`docs/CI.md`](docs/CI.md)).

**wise-ci's own CI is used against it.** What covers it: the only token any workflow uses is GitHub's
own `GITHUB_TOKEN`, scoped per job, with every grant beyond read explained beside it; no workflow holds
a custom credential, since the secret scan runs gitleaks' binary, which needs no licence key, and the workflows
themselves are audited ([`docs/CI.md`](docs/CI.md)).

**A job fetches a tool at run time.** Each job's `jdx/mise-action` step installs the tools the
repository's own mise file pins, and a check installs the tools it runs from `wise_ci/_tools/mise.toml`
through mise on first use, all from their publishers' downloads. What covers it: the action is pinned to a
commit, the mise version and every tool version are exact and Renovate-managed, the job holds read
permissions only ([`docs/CI.md`](docs/CI.md), Tools), and every download a check makes is verified against the
shipped `wise_ci/_tools/mise.lock` (`mise install --locked`), which covers mise's seven default platforms. What
the lock records as each tool's trust anchor differs:

- golangci-lint and actionlint: GitHub artifact attestations and the publisher's checksum file;
- shellcheck, shfmt, gitleaks and the other aqua tools: GitHub's stored release digest;
- Doxygen, clang-format and cppcheck: conda-forge's repodata sha256;
- govulncheck: Go's checksum database, checked by the `go` on the caller's `PATH`. The lock fixes only its
  version, so the verifier is the repository's own Go. Locally `<cache>/wise-ci/_mise/` is shared across
  repositories, so govulncheck is built by the Go of whichever repository first needs it, its module verified
  by checksum either way.

What is not covered: the organization's Renovate preset delays a release by three days, and a tool's
publisher or the anchor above is trusted for what it publishes in that time; and `_mise.py` keeps the caller's
`PATH`, because the `go:` backend builds govulncheck with the `go` that `PATH` names and `_mise.py` finds `mise`
on it, so a repository's mise `[env]` `_.path` picks the Go and the `mise` that run.

**A caller's job fetches a package at run time.** The consumer's job runs `uv run --locked wise-ci`,
which installs the distribution's dependencies from PyPI. What covers it: every package is pinned to
an exact version by `==` in wise-ci's `pyproject.toml`, Renovate-managed like every other pin in this
repository; the closure a consumer runs is fixed by the consumer's own `uv.lock`, and `--locked`
refuses to install anything that lock does not already pin ([`README.md`](README.md), Versions and the lock).

**A run installs Node packages at run time.** The first LikeC4 call of `arch`, the first commitlint call of
`pr_title`, the first ESLint, Prettier or knip call of `typescript` and the `npm` calls of `typescript_audit`
install packages from the npm registry into a per-user cache, inside the consumer's own job. What covers it:
Node and npm come from the `nodejs-wheel-binaries` wheel the distribution pins and the consumer's lock holds,
never from `PATH`; each package a check ships is pinned exactly in the check's `package.json` and
`package-lock.json` (`wise_ci/arch/`, `wise_ci/pr_title/`, `wise_ci/typescript/`), Renovate-managed like every
other pin in this repository, and `npm ci` refuses to install anything the lockfile does not already pin. The
shipped packages install with `--ignore-scripts`, and `npm ci` and the tools run with the environment
`wise_ci/_npm.py`'s `child_env()` builds, so `GITHUB_TOKEN` never reaches the npm tree this step installs. What
is not covered: a TypeScript project's own `npm ci` runs with install scripts on, as the project's own CI does,
so its dependencies' install scripts run in the job (the next threat).

**The `wise-ci` job runs repository-authored and dependency code on every run.** That code is the mise step's
`[env]` templates and hooks, the prepare, the repository's tests under every coverage check, a TypeScript
project's `npm ci` with install scripts on, and the mise-installed tools. What covers it: the job's read-only
grant is the bound (OSPS-AC-04.02), and the one non-public read it gives is `security-events: read`. Leaving
`GITHUB_TOKEN` out of a child's environment stops accidents, not hostile code: a child can read its parent's
environment, and a hosted runner's passwordless sudo can read the runner's memory.

**The prepare is repository code.** It runs before the first check on every run, with no bound but the job's,
and never in `codeql-matrix` or `codeql`. What it fetches is the repository's own supply chain, which wise-ci
does not pin: a repository that clones a dependency by tag or fetches one by a mutable reference is exactly as
exposed as that reference. What is not covered: that chain, which is held by the repository's own review.

**A repository's mise `[env]` reaches every check.** The mise step exports it to every later step, so it is a
second channel for a repository's settings beside its files, and `SHELLCHECK_OPTS` is a measured instance. What
covers it: each check builds its tool's environment as an allowlist, or by removing the variables the tool
reads (`python_coverage`'s scrub and `_mise.py`'s allowlist are instances), and `python: toolchain` fails a
`UV_PYTHON` set in a mise `[env]`, which would select the interpreter around the root `.python-version`. What is
not covered: the `PATH` instance, stated under the tool fetch above.

**The job holding the write grant runs repository code.** It does not: `codeql` holds `actions: read` and
`security-events: write` and no `contents`, checks nothing out, and runs only `actions/download-artifact` and
`upload-sarif`. Repository code runs in `codeql-analyze`, which holds `contents: read`, `actions: read` and
`security-events: read`: on the `c-cpp` and `go` legs the full mise step and the prepare, and on the Go leg the
build, under `CGO_ENABLED=0` so no C compiler and no `#cgo` directive runs ([ADR 0010 rev 1](docs/decisions/0010-analyse-where-no-write-grant-is-upload-where-no-repository-code-runs.md)). What
covers it: what that job's code can do is bounded by its read grant and by `code_scanning`'s reading of the
uploaded analysis, since a leg that drops, or whose SARIF fails `--codeql-sarif`, makes `code_scanning` "not
judged". What is not covered: hostile code in `codeql-analyze` can still tamper with the analysis it uploads,
the same trust as the `wise-ci` job's own.

**No job holding a write grant restores a cache another job can write.** mise runs with `cache: false` in every
job, and the CodeQL `init` step takes `trap-caching: false` and `dependency-caching: false`.

**The `codeql-matrix` job's output steers the analysis.** Its mise step installs uv alone, locked, in safe mode,
so no repository `[env]` or hook runs there. `uv run --locked wise-ci --codeql-matrix` then syncs the
repository's environment, which builds the repository's own project when it is a package and any dependency
available only as an sdist; those are third-party code, as in the `wise-ci` job. What covers it: the step's
outputs are exactly the runner's lines, written to the file `GITHUB_OUTPUT` names, and a dropped or renamed leg
makes `code_scanning` "not judged", so the required context fails. What is not covered: code in the synced
environment can still write that file.

**A cancelled run reads as passed.** What covers it: the `wise-ci` job runs under `always()` and its last step
fails a cancelled run, so the one required context never passes on a cancelled run.

**The floor `repo_floor` checks against is unpinned.** `repo_floor` reads its floor at `main`, not a
commit ([`wise_ci/repo_floor/README.md`](wise_ci/repo_floor/README.md)). What this means: `.github`'s own merge
rights gate every repository that adopts
`repo_floor`, since whoever can merge a floor change there changes what every adopting repository's
gate requires, with no pull request on the consumer side to review it first.

**A floor change merges before it is tested against itself.** What covers it: the one exception to
the above ([`wise_ci/repo_floor/README.md`](wise_ci/repo_floor/README.md)) is `.github`'s own pull requests, which
read the floor at that pull request's own head commit instead.

**An org admin merges a pull request that fails one of `pull-request`'s rules.** Adopting the
floor's `pull-request` ruleset gives an organization admin a `pull_request`-mode bypass of its
`pull_request`, `deletion` and `non_fast_forward` rules. The bypass applies only while merging a pull request: an admin can merge one that
fails a rule's own parameters (an unresolved review thread, a merge method
`allowed_merge_methods` excludes), but it never permits a push to `main` or a deletion outside a
pull request. What covers it: the ruleset's required contexts
stay unbypassable, as do `code_scanning` and `required_linear_history`; wise-ci has one
maintainer, who could already reach the same result by editing or disabling the ruleset itself.
