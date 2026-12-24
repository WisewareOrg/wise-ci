# code_scanning

Fails on every open CodeQL alert the run's commit carries, at any severity, and on a dismissed alert whose
record does not meet the rule below. It runs in CI only (`GITHUB_API`), since it reads the repository's
code-scanning API with the job's token.

## What it reads

The run's `GITHUB_REF`, `GITHUB_SHA`, `GITHUB_REPOSITORY` and `GITHUB_WORKFLOW_REF`, on every event. The
analysis key is `<the workflow's path>:codeql`. The legs are the runner's: each language a check declares
that has files in the tree, then `actions`. Each read is at `ref=<GITHUB_REF>`:

1. `analyses?per_page=100`, one page, newest first, and each leg's analysis as SARIF;
2. `alerts?per_page=100`, every page; and
3. `alerts/<n>/instances` for each open alert.

## Not judged

Naming the leg, the ref and the commit, before any alert is read: a leg with no analysis of the run's key; its
newest analysis being of another commit (still processing, a failed leg, or a later run; re-running the
`wise-ci` job is the remedy for the first); a processing error on it; or a SARIF that lists
`codeql-action/pr-diff-range`, which shows the analysis judged only the changed lines. Also not judged: any
status other than 200 on a read, a reply that is not a list, an unreachable host, and an unset or empty
`GITHUB_REF`, `GITHUB_SHA`, `GITHUB_WORKFLOW_REF` or `GITHUB_REPOSITORY`. The check never has nothing to
judge, since the `actions` leg is always expected.

## What fails

- Every open alert with an open instance on the ref whose analysis key is the run's, whose environment is one
  of the run's legs and whose commit is `GITHUB_SHA`, at any severity and for any rule, old alerts included.
  An alert open only in another configuration is printed and not counted.
- A dismissed alert with no comment, or with a blank one. A security alert (its `security_severity_level` is
  set, or its tags hold `security`) must also be dismissed as `false positive`, `used in tests` or
  `mitigated`; `won't fix` accepts a finding and never meets that rule. Any other alert passes with any
  reason and a comment. An alert dismissed with no reason fails.

Fixed and closed alerts are ignored.

## Run locally

It does not run outside CI: the runner reports it `not run (CI only)`, or `not judged (CI only)` when it is
named.
