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
own `GITHUB_TOKEN`, scoped per job, with every grant beyond read explained beside it; the one custom
credential, the `GITLEAKS_LICENSE` key gitleaks-action requires of an organization, grants no access
to the repository or its secrets, and the workflows themselves are audited
([`docs/CI.md`](docs/CI.md)).

**A job fetches a tool at run time.** Each job's `jdx/mise-action` step installs the tools the
repository's mise file pins, from their publishers' release downloads, at the job's start. What covers it:
the action is pinned to a commit, the mise version and every tool version are exact and Renovate-managed,
and the job holds read permissions only ([`docs/CI.md`](docs/CI.md), Tools). What is not covered: `mise.toml` carries
no lockfile, so a release asset is not checked against a recorded checksum.

**A repository's build runs in the CodeQL analysis.** A leg marked `manual` runs the repository's stated build command,
with everything that command fetches and runs, in the `codeql-analysis` job. What covers it: that job holds read
permissions only and produces its results without uploading them; the `codeql` job, which holds `security-events: write`
to upload them, runs no repository code, so no code the build runs holds a grant that can change an alert's state. The
analysis job also keeps a `manual` leg's results to those located in a tracked file, with
`advanced-security/filter-sarif`, which writes the tracked paths into its own shell script, so a tracked path can run
code only where the build already runs. What is not covered: the results the `codeql` job uploads are the file the
analysis job wrote, so code the build runs can alter its own run's results.

**A caller's job fetches a package at run time.** The consumer's job runs `uv run --locked wise-ci`,
which installs the distribution's dependencies from PyPI. What covers it: every package is pinned to
an exact version by `==` in wise-ci's `pyproject.toml`, Renovate-managed like every other pin in this
repository; the closure a consumer runs is fixed by the consumer's own `uv.lock`, and `--locked`
refuses to install anything that lock does not already pin ([`README.md`](README.md), Versions and the lock).

**A run installs Node packages at run time.** `arch`'s first LikeC4 call and `pr_title`'s first
commitlint call install the check's pinned packages with `npm ci --ignore-scripts` from the npm
registry into a per-user cache, inside the consumer's own job. What covers it: Node and npm come from
the `nodejs-wheel-binaries` wheel the distribution pins and the consumer's lock holds, never from
`PATH`; each package is pinned exactly in the check's `package.json` and `package-lock.json`
(`wise_ci/arch/`, `wise_ci/pr_title/`), Renovate-managed like every other pin in this repository, and
`npm ci` refuses to install anything the lockfile does not already pin. `npm ci` and the tools run
with the environment `wise_ci/_npm.py`'s `child_env()` builds, so `GITHUB_TOKEN` never reaches the npm
tree this step installs.

**A run downloads a browser no lock holds a hash for.** Where a repository tracks a `playwright.config.*`, the
`typescript` check runs `playwright install chromium` inside the consumer's own job, and that browser then runs the
repository's tests. What covers it: the repository's `package-lock.json` holds the hash of the Playwright package, and that
package names the browser build and the hosts it is downloaded from, and the runner leaves `GITHUB_TOKEN` out of the
check's environment. What is not covered: no lock holds a hash of the browser itself, so a build replaced at its host is run,
with whatever the consumer's own copy of the workflow gives the job ("A repository widens its copy of the workflow", above).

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
