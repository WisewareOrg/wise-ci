# pr_title

Checks that the pull request title is a Conventional Commit, stated once in
[`WisewareOrg/.github`'s `PROCESS.md`](https://github.com/WisewareOrg/.github/blob/main/PROCESS.md)
(PROC-009). **This restates no requirement** — this check is one of the gates that enforces it. The
tool and the glue it runs through are a trade study, recorded in
[ADR 0001 rev 2](../../docs/decisions/0001-pr-title-commitlint-python-handoff.md). `scope-case: lower-case` is wise-ci's own addition on top of
`@commitlint/config-conventional`.

Reads the pull request from the event payload at `GITHUB_EVENT_PATH`. An event that holds no pull
request has nothing to judge. A `dependabot/` head branch is exempt.

`pull-requests: read` is the permission the title read needs. A title fix needs the job re-run:
`on: pull_request` carries no `edited` type here, so a consumer wanting that needs its own `edited`
trigger.

## Run locally

A pull-request title exists only on GitHub, so this check is CI-only; the command a pull request's
job runs is:

```sh
uv run --locked wise-ci pr_title
```

## The mechanism

The current title is read from the GitHub API, keyed on the triggering event's pull request number
— never the event payload's own title snapshot, which goes stale the moment the title changes.
That title is handed to commitlint on stdin; the configs it lints against sit in this check's own
directory. commitlint is installed from this directory's `package-lock.json` under the pinned Node
wheel and runs under the environment `_npm.child_env()` builds, not the job's full one, so
`GITHUB_TOKEN` and anything else the job carries never reaches it.

A GitHub read the check cannot complete (an unreachable host, a reply status other than 200, a
reply it cannot read) is "not judged", naming the cause, never failed and never passed.

## What this does not catch

**A caller's job not named `pr-title`.** The floor names `pr-title` as a required-status-check
context (`../repo_floor/README.md`); only a top-level job literally named that in the calling
workflow satisfies it, whatever the step that runs this check is called inside it.

**A broken commitlint config.** It fails the same way a bad title does — a failed verdict either way,
distinguishable only by commitlint's own output.

**A landed commit on `main`.** Under a fast-forward merge model, the pull request title this check
lints does not become the landed commit's subject — covered by wise-ci issue 34 (Check that the
commit a pull request lands is a Conventional Commit), not by this check.
