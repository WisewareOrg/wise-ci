# Continuous integration

What CI does for this repository, and what it refuses to let through.

**None of this is a requirement.** wise-ci carries no requirements tree — a gate below constrains
this repository's own workflows and hygiene, never a running system. Adding or retiring a gate is an
edit here and a change to the check, not a specification change.

## The entry

Every check runs through one command, `uv run --locked wise-ci`, in the `wise-ci` job of
[`../.github/workflows/wise-ci.yml`](../.github/workflows/wise-ci.yml). Each check's own behaviour,
the rulings made about it and what it does not catch are in `wise_ci/<check>/README.md`; this document
states only what CI provides and what blocks a merge. The runner prints one verdict per check, and
the job fails when any check failed or was not judged.

[`../.github/workflows/ci.yml`](../.github/workflows/ci.yml) holds the `test-plain` job, which sits outside the entry
for the reason [`TESTING.md`](TESTING.md) gives; the `python` check's own pytest step runs the suite in the entry too.

## Job limits

Each job's `timeout-minutes` in [`../.github/workflows/wise-ci.yml`](../.github/workflows/wise-ci.yml) is the slowest
duration measured for that job on any enrolled repository, times 1.5, rounded up to a whole 5 minutes. The factor is
the spread measured between two runs of one tree on GitHub's hosted runner: WiseGncDesign's `wise-ci` job took 692 s
in run 51762569106 and 1030 s in run 51771822478, the same tree. The slowest durations, all on WiseGncDesign, which
builds and tests on F´ in both measured runs:

| Job | Slowest measured | Limit |
|---|---|---|
| `wise-ci` | 17 min 10 s (run 51771822478) | 30 min |
| `codeql-matrix` | 34 s (run 51769633705) | 5 min |
| `codeql-analysis`, the C and C++ leg | 11 min 38 s (run 51771822478) | 20 min |
| `codeql`, the upload | 18 s (run 51757253946) | 5 min |

A job that passes its limit is cancelled and fails; a repository whose jobs run longer raises the figures here and in
the workflow, which every enrolled repository copies whole.

## Language checks

The entry runs the org language standards as the off-the-shelf tools each standard names, one check per language
(`python`, `go`, `shell`, `typescript`, `cpp`), plus `workflow_audit` (zizmor, actionlint) and `secret_scan`
(gitleaks over every commit, so the job's checkout holds the full history). A check selects the tracked files of its
language and has nothing to judge when there are none; each tool's exit status is the verdict, with the one
configuration beside the check. [`../wise_ci/_steps.py`](../wise_ci/_steps.py) is the code they share. Each check's
README says what its tools do not decide. A tracked `.go` file under no `go.mod`, or `.py` file under no `uv.lock`, is
reached by no
anchored step, so its check reports not judged. The `python` check runs the repository's own tests under coverage, so
the
`wise-ci` job lasts about as long as the suite.

## Tools

Every job that runs a tool sets it up with `jdx/mise-action`, which installs the versions
[`../mise.toml`](../mise.toml) pins (uv, just and the Go the tests of the Go check need), and the checks install their
own tools from [`../wise_ci/_tools/mise.toml`](../wise_ci/_tools/mise.toml); no job installs a tool by a `setup-*`
action, a
download or a package manager, so a tool has one version, in the mise file. The action runs with its
cache off and its shims off the `PATH`. Renovate moves the pins in `mise.toml` through its own `mise`
manager, and the mise version in each workflow's step through the pattern in
[`../renovate.json`](../renovate.json), which reads a step whose `with:` block opens with `version:`.

Every workflow declares `defaults: run: shell: bash` once, so each `run:` step runs under bash with `-e` and
`pipefail` (shell.md SH-12); no shared check reads the declaration, and a workflow added here carries it too.

## First-party source scanning

The `codeql-analysis` job of [`../.github/workflows/wise-ci.yml`](../.github/workflows/wise-ci.yml)
runs CodeQL's default code-scanning suite, one leg per language the `codeql-matrix` job prints from
`uv run --locked wise-ci --codeql-matrix`: the languages whose checks find files in the tree, and
`actions`. What a leg reads is in [`../README.md`](../README.md) § Writing a check. A leg built
`manual` compiles code the repository does not track, and code scanning rejects a run of more than
25 000 results, so the job keeps that leg's results to those located in a tracked file, with
`advanced-security/filter-sarif` and one pattern per path `git ls-files` prints (what it misses:
[`../wise_ci/cpp/README.md`](../wise_ci/cpp/README.md)). The `codeql` job uploads each leg's results
([`../SECURITY.md`](../SECURITY.md), "A repository's build runs in the
CodeQL analysis"). The workflow runs on every pull request, every merge group, every push to `main`,
and weekly (so a dormant branch is still covered). A change that adds a language adds a check that
declares it, never an edit to the matrix.

No `queries:` input: the action's own default is the code-scanning suite, so widening to a named
suite later is a visible diff rather than a silent one.

**What blocks a merge into `main`** is the repository ruleset's required status checks, which
`gh api repos/WisewareOrg/wise-ci/rules/branches/main` reads live; this document keeps no list of
them. Every check the entry runs blocks through the one `wise-ci` job, so a new check needs no change
to the ruleset. Each required context is a top-level job named for the context, since a
reusable-workflow call reports as `<caller> / <called>`. The `branch`, `pr_title` and `repo_floor`
checks block through the `wise-ci` job like the rest and have no job of their own.

A `codeql-analysis` leg fails when it produces no analysis: on an execution error, and, for a leg built
`manual`, when the command the repository states for it exits non-zero, a failing test included, since
CodeQL analyses only a complete build ([`../README.md`](../README.md) § Writing a check). A failed leg
uploads nothing for its language on that commit. The leg is not where a CodeQL finding or a test fails a
merge: a finding gates through the ruleset's own `code_scanning` rule, configured for CodeQL at every
alert severity, and a test through the `wise-ci` job. That rule is ruleset configuration rather than a tracked file, so no check here can
assert it.

Each gate runs the tree's own copy of the code, not a pinned release, so a pull request that weakens a
check passes its own weakened copy of the gate it is meant to pass. This holds for every gate this
repository defines over its own tree; it is accepted so that a pull request fixing a broken check can
still merge.

This mechanises the security review a solo project has no second reader to perform.

## Workflow supply-chain and privilege audit

The workflows are themselves a supply chain and themselves privileged. Audited from the files by the
[`workflow_audit`](../wise_ci/workflow_audit/README.md) check of the entry, each tool pinned in
[`../wise_ci/_tools/mise.toml`](../wise_ci/_tools/mise.toml): `zizmor` at the `pedantic` persona, with
`--strict-collection`,
over the `.github/workflows` input set, for what a workflow may do — action pinning, permission grants,
credential persistence and template injection among its audit set — and `actionlint`, over the same
input set, for whether a workflow is well-formed at all: schema, expression and reference errors, with
`shellcheck` and `pyflakes` over a workflow's own inline `run:` scripts.

- **Every action is pinned to an immutable reference** — a commit SHA, or an image digest where the
  step is a container. A tag is a pointer its owner can move after anyone reviewed it; neither of
  those is. A `uses:` beginning `./` is exempt: a repository-local action or workflow moves with the
  commit that calls it, so there is no upstream to pin.
- **No workflow grants a write permission at the top level, and no grant goes unexplained.**
  `excessive-permissions` fails a top-level write grant, and fails a workflow declaring no
  `permissions:` block at all — what an undeclared block would inherit is a repository setting no
  check here can see. A job needing more elevates in its own block. `permissions: read-all` is
  refused as excessive; every grant other than a bare `contents: read` — read grants included —
  carries an explanatory comment beside it; every checkout sets `persist-credentials: false`; every
  job carries a `name:`, and every workflow a `concurrency:` group.
- **An unreadable workflow fails rather than being skipped.** actionlint parses real YAML and fails on
  what it cannot read. zizmor's own default is to warn on a file it cannot parse and audit whatever
  remains, reporting clean over a narrowed set that dropped the unreadable file — `--strict-collection`
  is what turns that warning into a failure instead, so a workflow neither tool could read fails the
  step rather than being silently absent from zizmor's own audited set.

**What the gate deliberately lets through.** The `workflow_audit` check's zizmor step runs with no
`GITHUB_TOKEN`, so the audits needing the GitHub API — `known-vulnerable-actions` and
`ref-version-mismatch` among them — do not run: the gate runs the offline audit set,
deterministically, so a verdict moves only when a workflow or a pinned image does. A stale or absent
`# vN` version comment beside a pin passes; nothing here enforces its freshness.

**The repository-level default is not decidable here either.** `GITHUB_TOKEN`'s default permission
sits behind an admin-only API. It is read-only; the top-level blocks are what a check can see, and
they are what the rule above constrains.

## Secret scanning

Every run of the entry, which is every pull request, every push to the default branch and the weekly run, scans for
committed credentials in the [`secret_scan`](../wise_ci/secret_scan/README.md) check. A finding fails the merge on a
pull request; on a push or the weekly run there is no merge to fail, so it fails that run instead.

The scan walks **every commit reachable from `HEAD`**, so a secret added and then removed within one branch still
fails: the value is compromised from the moment it is pushed, and the commit that removes it changes nothing. The
job's checkout holds the full history for this.

**What a green result does not show.** The scan is pattern-based, so it catches the credential
shapes it holds rules for and nothing reports what it missed. It raises the cost of committing a
credential; it is not an assertion that the repository holds none.
