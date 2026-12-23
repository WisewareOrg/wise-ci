# Security

## What is at stake

A wise-ci check runs inside a consumer's own CI job, with that job's `GITHUB_TOKEN` and whatever
secrets the job can reach. A bad wise-ci change is therefore a change to every consumer's CI.

## Threats, and what covers each

**A bad release reaches consumers with nobody looking.** A consumer extending the
`WisewareOrg/wise-renovate` preset automerges a minor, patch or digest update once its own CI is green,
with no human review; a major update opens a pull request and waits. The preset exempts `WisewareOrg/`
packages from its release-age delay, so a wise-ci release automerges as soon as it is tagged. What
covers it:

- Consumers pin a commit, not a tag, and the `tag immutability` ruleset blocks moving or deleting any
  tag, with no bypass. A reviewed release cannot be swapped out afterwards.
- The version a release is tagged with, per the [README's versioning rule](README.md#versioning),
  decides whether a consumer's human looks before it lands.
- Every change to wise-ci merges through a pull request that every check gates
  ([`docs/CI.md`](docs/CI.md)).

What is not covered: wise-ci has one maintainer, so that account is the single point of failure —
whoever holds it can merge and tag a minor release that automerges everywhere. Tag creation is
unrestricted.

**A check leaks a consumer's secret.** A check's output — a log line, an annotation — could carry a
value from the consumer's environment. What covers it: review asks of every output a change adds
whether it carries a secret's value (the reviewer mandates, *Secrets*: https://github.com/tjwise99/dotfiles/blob/main/claude/reviews/pr-content.md).

**Attacker-controlled input reaches a shell.** A consumer's pull request supplies its own file names,
branch names and titles. What covers it: the runner starts every check as a child process from an
argument list, never through a shell, and the check reads the pull request's values as data in
Python. zizmor's template-injection audit covers wise-ci's own workflows ([`docs/CI.md`](docs/CI.md)).

**wise-ci's own CI is used against it.** What covers it: the only token any workflow uses is GitHub's
own `GITHUB_TOKEN`, scoped per job, with every grant beyond read explained beside it; the one custom
credential, the `GITLEAKS_LICENSE` key gitleaks-action requires of an organization, grants no access
to the repository or its secrets, and the workflows themselves are audited
([`docs/CI.md`](docs/CI.md)).

**A caller's job fetches a package at run time.** The consumer's job runs `uv run --locked wise-ci`,
which installs the distribution's dependencies from PyPI. What covers it: every package is pinned to
an exact version in `uv.lock`, Renovate-managed like every other pin in this repository, and
`--locked` refuses to install anything the lock does not already pin.

**A run installs Node packages at run time.** `arch`'s first LikeC4 call and `pr_title`'s first
commitlint call install the check's pinned packages with `npm ci --ignore-scripts` from the npm
registry into a per-user cache, inside the consumer's own job. What covers it: Node and npm come from
the `nodejs-wheel-binaries` wheel the distribution pins and the consumer's lock holds, never from
`PATH`; each package is pinned exactly in the check's `package.json` and `package-lock.json`
(`wise_ci/arch/`, `wise_ci/pr_title/`), Renovate-managed like every other pin in this repository, and
`npm ci` refuses to install anything the lockfile does not already pin. `npm ci` and the tools run
with the environment `wise_ci/_npm.py`'s `child_env()` builds, so `GITHUB_TOKEN` never reaches the npm
tree this step installs.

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
pull request. What covers it: the `process-gates` ruleset's required contexts
stay unbypassable, as do `code_scanning` and `required_linear_history`; wise-ci has one
maintainer, who could already reach the same result by editing or disabling the ruleset itself.
