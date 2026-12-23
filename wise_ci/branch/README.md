# branch

Enforces the branch-shape, ticket-linkage and epic-membership rules stated once in
[`WisewareOrg/.github`'s `PROCESS.md`](https://github.com/WisewareOrg/.github/blob/main/PROCESS.md)
(PROC-001, PROC-003 through PROC-008, and PROC-010). **This restates no requirement** — this
check is one of the gates that enforces them.

Reads the pull request from the event payload at `GITHUB_EVENT_PATH`. An event that holds no pull
request has nothing to judge.

`contents: read` is the only permission this needs on a public repository — every REST and GraphQL
call it makes reads data a public repository exposes to an unauthenticated or read-scoped token. A
private consumer additionally needs `issues: read` and `pull-requests: read`.

## Run locally

From the repository root, with the distribution installed as [`../../README.md`](../../README.md)
§ Consuming the checks describes:

```sh
uv run --locked wise-ci branch
```

No arguments. The check runs only for a pull request: it reads the event payload at
`GITHUB_EVENT_PATH`, `GITHUB_REPOSITORY` (`owner/repo`) and `GITHUB_TOKEN`, a token that can read the
pull request and its linked issue.

A GitHub read the check cannot complete (an unreachable host, a reply status other than those it
judges, a reply it cannot read, and a missing `GITHUB_TOKEN`) is "not judged", naming the cause,
never failed and never passed.

## History

**The branch types are built in, not a `types` input.** PROC-010 fixes the ticket-type set; a
consumer with a different set is not this check's case to generalise for. This also retires
`branch-shape.regex`'s file-based pattern, and with it the
generality that file carried: each of its non-blank lines was an independent alternative pattern, not
only a type-set list — nothing in `PROCESS.md` asks for that generality, and no input reintroduces
even the narrower form (a type-set substituted into one fixed pattern) that an earlier design for
this migration considered. That file's design needed two guards, not one: a name matching *some*
line proved only that *a* pattern matched, not that the type read out of it was the file's one
authoritative type group — a file whose lines disagreed on the type set could satisfy the first
guard while the second caught it. A single fixed pattern with one alternation has only the one
question this script asks.

**A branch's number can resolve to a pull request rather than an issue.** GitHub draws issues and
pull requests from one counter, so a branch named for a merged pull request's number is shape-valid
and resolves to a real object — of the wrong kind. PROC-003 rejects it on kind, not on existence.

**The GraphQL own-input guard needs a parented issue to mean anything.** A reply whose `parent`
carries no readable `number`, or no `repository`, must not be misread as "no parent": against an
*unparented* issue that misreading cannot be told apart from the correct "no parent" case, so this
check's own tests exercise the guard against a parented issue instead, where a readable-but-wrong
reply and a merely absent parent are distinguishable.

**Two integration-branch cases were weighed and declined for WiseKiosk on 2026-08-02** (more
repository churn than the case was worth, in a product repository) and are not built here either:
multiple sub-issues sharing one integration branch, and nested integration branches. `PROC-007`/
`PROC-008` as implemented take one parent and one level.

## What this does not catch

**A stale verdict.** The check runs once, against the pull request's state at that moment; editing
an issue's labels, milestone, or parent afterward does not re-run it, so a PR that passed stays
green against a ticket whose metadata has since changed to fail it.

**More than 20 closing references.** The Development-field query pages only the first 20 nodes of
`closingIssuesReferences`; a PR closing more issues than that has its later references read
incompletely, and this check fails closed rather than paging further — a recorded gap, not a silent
one.
