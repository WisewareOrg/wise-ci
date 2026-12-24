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

When the repository tracks a `wise-ci.toml`, the run's first row is named for it: the row reads the file
and runs its `[environment] prepare`, a command that builds what the checks read, with the checks' own
environment less `GITHUB_TOKEN`. An invalid file is `not judged` there once, and a prepare that fails
fails the row; every check still runs.

[`../.github/workflows/ci.yml`](../.github/workflows/ci.yml) holds the jobs outside the entry, among them
the repository's pytest jobs, which sit outside it for the reason [`TESTING.md`](TESTING.md) gives.

## Tools

Every job that runs a tool sets it up with `jdx/mise-action`, which installs the versions
[`../mise.toml`](../mise.toml) pins (uv and just); no job installs a tool by a `setup-*` action, a
download or a package manager, so a tool has one version, in the mise file. The action runs with its
cache off and its shims off the `PATH`. Renovate moves the pins in `mise.toml` through its own `mise`
manager, and the mise version in each workflow's step through the pattern in
[`../renovate.json`](../renovate.json), which reads a step whose `with:` block opens with `version:`.

## First-party source scanning

The `codeql` job of [`../.github/workflows/wise-ci.yml`](../.github/workflows/wise-ci.yml) runs
CodeQL's default code-scanning suite over the project's own source, one leg per language the
`codeql-matrix` job prints from `uv run --locked wise-ci --codeql-matrix`: the languages whose checks
find files in the tree, and `actions`. The workflow runs on every pull request, every merge group,
every push to `main`, and weekly (so a dormant branch is still covered). A change that adds a language
adds a check that declares it, never an edit to the matrix.

No `queries:` input: the action's own default is the code-scanning suite, so widening to a named
suite later is a visible diff rather than a silent one.

**What blocks a merge into `main`** is the repository ruleset's required status checks, which
`gh api repos/WisewareOrg/wise-ci/rules/branches/main` reads live; this document keeps no list of
them. Every check the entry runs blocks through the one `wise-ci` job, so a new check needs no change
to the ruleset. Each required context is a top-level job named for the context, since a
reusable-workflow call reports as `<caller> / <called>`. The `branch`, `pr_title` and `repo_floor`
checks block through the `wise-ci` job like the rest and have no job of their own.

The `codeql-analyze` legs analyse with no write grant and the `codeql` job uploads their results; neither
blocks a merge by itself. The `wise-ci` job waits for them and its `code_scanning` check reads what they
reported: every open alert of the run's commit, at any severity, fails it, so the one required context
`wise-ci` carries the verdict and no ruleset rule is needed. See
[`../wise_ci/code_scanning/README.md`](../wise_ci/code_scanning/README.md).

Each gate runs the tree's own copy of the code, not a pinned release, so a pull request that weakens a
check passes its own weakened copy of the gate it is meant to pass. This holds for every gate this
repository defines over its own tree; it is accepted so that a pull request fixing a broken check can
still merge.

This mechanises the security review a solo project has no second reader to perform.

## Workflow supply-chain and privilege audit

The workflows are themselves a supply chain and themselves privileged. They are audited from the files by the
[`workflow_audit`](../wise_ci/workflow_audit/README.md) check of the entry, over every tracked
`.github/workflows/*.yml` and `*.yaml`, with the tools pinned inside wise-ci: `zizmor` at the `pedantic` persona,
`--offline` and `--strict-collection`, for what a workflow may do — action pinning, permission grants, credential
persistence and template injection among its audit set; `actionlint`, for whether a workflow is well-formed at all
(schema, expression and reference errors) with ShellCheck over a workflow's own inline `run:` scripts; the shell each
step runs under, which must be `bash`; and the reason on each `# zizmor: ignore`. No repository `zizmor.yml` or
`.github/actionlint.yaml` governs either tool.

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
- **Every step that runs shell runs under `shell: bash`**, declared on the step or as its job's or the
  workflow's default; each workflow here declares it once, as a workflow-level `defaults: run: shell: bash`, so a
  step added later is covered. An undeclared shell fails too (SH-12).
- **An unreadable workflow fails rather than being skipped.** actionlint parses real YAML and fails on
  what it cannot read. zizmor's own default is to warn on a file it cannot parse and audit whatever
  remains, reporting clean over a narrowed set that dropped the unreadable file — `--strict-collection`
  is what turns that warning into a failure instead, so zizmor is not judged over a workflow it could not
  read, and the check cannot pass over a file neither tool read.

**What the gate deliberately lets through.** zizmor runs `--offline`, so the audits needing the GitHub
API — `known-vulnerable-actions` and `ref-version-mismatch` among them — do not run, whatever token the
environment holds: the gate runs the offline audit set, deterministically, so a verdict moves only when a
workflow or a pinned tool does. A stale or absent
`# vN` version comment beside a pin passes; nothing here enforces its freshness.

**The repository-level default is not decidable here either.** `GITHUB_TOKEN`'s default permission
sits behind an admin-only API. It is read-only; the top-level blocks are what a check can see, and
they are what the rule above constrains.

## Secret scanning

The [`secret_scan`](../wise_ci/secret_scan/README.md) check of the entry scans the commits of the event for
committed credentials with gitleaks' default rules, which no repository file configures. A finding fails the merge
on a pull request; on a push or the weekly run there is no merge to fail, so it fails that run instead.

The range is the commits **the event carries** rather than the tree at its tip — a pull request's base to its head,
a merge group's base to its head, a push's `before` to its `after` — so a secret added and then removed within one
branch still fails: the value is compromised from the moment it is pushed, and the commit that removes it changes
nothing. A schedule or any other event, a push to a new ref and a local run scan the whole history, the one path by
which this gate reaches behind the branch point, on a week's delay. The `wise-ci` job's checkout takes
`fetch-depth: 0` so the clone holds the range; a range whose commit the clone lacks is not judged, never passed.

**What a pull request or a push does not reach**, and what may therefore not be read into a green
result between weekly runs: history behind the branch point. The scan is pattern-based besides, so it catches the credential
shapes it holds rules for and nothing reports what it missed. It raises the cost of committing a
credential; it is not an assertion that the repository holds none.
