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
whether it carries a secret's value ([`CONTRIBUTING.md`](CONTRIBUTING.md), question 7, *Secrets*).

**Attacker-controlled input reaches a shell.** A consumer's pull request supplies its own file names,
branch names and titles. What covers it: a check's `action.yml` holds to the shape
[`docs/TESTING.md`](docs/TESTING.md) § The action states, and the script handles the input.
zizmor's template-injection audit covers wise-ci's own workflows, not a check's `action.yml`
([`docs/CI.md`](docs/CI.md)); keeping `action.yml` to that shape is what keeps the unaudited part
small.

**wise-ci's own CI is used against it.** What covers it: the only token any workflow uses is GitHub's
own `GITHUB_TOKEN`, scoped per job, with every grant beyond read explained beside it; the one custom
credential, the `GITLEAKS_LICENSE` key gitleaks-action requires of an organization, grants no access
to the repository or its secrets, and the workflows themselves are audited
([`docs/CI.md`](docs/CI.md)).

**A caller's job fetches a package at run time.** repo-floor's `action.yml` runs `setup-uv` and
`uv run --frozen` to install PyYAML from PyPI inside the consumer's own job. Every check with
a local form runs a pinned `setup-uv` step too, then `uv run --locked` against wise-ci's own
lockfile to run their own package — check-reqs additionally installing Doorstop and PyYAML and check-arch PyYAML, the
others stdlib-only. What covers it: every package every one of these actions installs is
pinned to an exact version in `uv.lock` (repo-floor's PyYAML in the root `pyproject.toml` and
check-reqs's Doorstop in `check-reqs/pyproject.toml` are also `==`-pinned),
Renovate-managed like every other pin in this repository, and `--locked`/`--frozen` each refuse to
install anything the lock does not already pin.

**A caller's job downloads Node and installs commitlint at run time.** pr-title's `action.yml` runs
`setup-node` to install the Node version it pins, then `npm ci --ignore-scripts` to install
commitlint and `@commitlint/config-conventional` from the npm registry inside the consumer's own
job. What covers it: the Node version and the npm packages are each pinned exactly (`action.yml`,
`package.json`, `package-lock.json`), Renovate-managed like every other pin in this repository, and
`npm ci` refuses to install anything the lockfile does not already pin. commitlint itself runs with
an allowlisted environment (`pr-title/pr-title.py`'s `COMMITLINT_ENV_KEYS`), so `GITHUB_TOKEN` never
reaches the npm tree this step installs.

**A caller's job downloads Node and installs LikeC4 at run time.** check-arch's `action.yml` runs
`setup-node` to install the Node version it pins, and the first LikeC4 call installs the pinned CLI
with `npm ci --ignore-scripts` from the npm registry into a per-user cache, inside the consumer's own
job. What covers it: the Node version and the LikeC4 version are each pinned exactly (`action.yml`,
`check-arch/check_arch/package.json` and its `package-lock.json`), Renovate-managed like every other
pin in this repository, and `npm ci` refuses to install anything the lockfile does not already pin.
Unlike pr-title's commitlint, neither `npm ci` nor LikeC4 runs with an allowlisted environment: both
get the caller's environment unchanged, so the exact pin and `--ignore-scripts` are the only
barrier between the registry and that environment.

**The floor repo-floor checks against is unpinned.** repo-floor reads its floor at `main`, not a
commit ([`repo-floor/README.md`](repo-floor/README.md)). What this means: `.github`'s own merge
rights gate every repository that adopts
repo-floor, since whoever can merge a floor change there changes what every adopting repository's
gate requires, with no pull request on the consumer side to review it first.

**A floor change merges before it is tested against itself.** What covers it: the one exception to
the above ([`repo-floor/README.md`](repo-floor/README.md)) is `.github`'s own pull requests, which
read the floor at that pull request's own head commit instead.

**An org admin merges a pull request that fails one of `pull-request`'s rules.** Adopting the
floor's `pull-request` ruleset gives an organization admin a `pull_request`-mode bypass of its
`pull_request`, `deletion` and `non_fast_forward` rules. The bypass applies only while merging a pull request: an admin can merge one that
fails a rule's own parameters (an unresolved review thread, a merge method
`allowed_merge_methods` excludes), but it never permits a push to `main` or a deletion outside a
pull request. What covers it: `check-branch`, `pr-title` and `repo-floor`, under `process-gates`,
stay unbypassable, as do `code_scanning` and `required_linear_history`; wise-ci has one
maintainer, who could already reach the same result by editing or disabling the ruleset itself.
