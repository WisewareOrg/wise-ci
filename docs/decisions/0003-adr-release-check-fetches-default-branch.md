# 0003 — Have check-adrs fetch the default branch from origin to learn which ADR revs are released

**Status:** accepted
**Decided:** 2026-12-05 (wise-ci issue 91 plan)
**Rev:** 1

## Revisions

- **rev 1** — 2026-12-05 — first written (wise-ci issue 91 refuse an ADR rev bump while the current rev is unreleased).

## Context

A rev is burned once it reaches the repository's default branch; until then a change amends that rev
in place. Judging that needs the default branch's ADR state, which the checked-out tree does not hold:
a pull request into an integration branch has the wrong base to compare against, and consumers check
out at depth 1 or at full depth, without any being asked to change.

The constraints:

- the action takes no inputs, so no consumer edits its workflow to keep working (a required consumer
  edit is a major release);
- a local `uv run --locked check-adrs` stays a plain command, with no credential to provision;
- the suite keeps running real git end to end.

## Decision

The stage runs `git fetch -q origin HEAD` itself and reads ADR heads from `FETCH_HEAD` with
git's plumbing commands. `HEAD` on the remote resolves to its default branch, so no branch name
is found or passed in. `origin` is fixed in the script and is not an input. The action keeps no inputs
and no environment variables.

## Alternatives considered

- **GitHub contents API with a `github-token` input.** The sibling checks (check-branch, repo-floor)
  use one because a pull request's metadata and a ruleset exist only in the API; here the data is in
  git. It would add an input and three environment variables (`GITHUB_TOKEN`, `GITHUB_REPOSITORY`, a
  default-branch name), turn every consumer's local run into a token-gated one, move check-adrs out of
  the takes-no-inputs group of [`docs/TESTING.md`](../TESTING.md) and bring an `expected-failure` job
  with it, put a token in the check's environment, and force a mocked HTTP layer under a suite that
  runs real git.
- **The consumer supplies a ref and a deep checkout.** Every consumer edits its workflow, and some
  check out at depth 1.
- **Use a local `origin/<default>` if present, else fetch.** Two code paths and one population, and a
  stale local ref silently changes the verdict.

## Consequences

- A local run needs network access to `origin`, and a run that cannot reach it fails rather than
  passes.
- A clone whose `origin` is a stale fork is judged against that fork's default branch; this fails
  closed, because the comparison can only reject.
- A private consumer whose checkout left no credential cannot fetch and fails closed. Every
  consumer that runs the check is public.
- The fetch passes no `--depth`, so it never truncates the clone's history; a shallow clone
  downloads the default branch's history it lacks.
- The stage writes `FETCH_HEAD` in the consumer's clone and fetches objects into it.
