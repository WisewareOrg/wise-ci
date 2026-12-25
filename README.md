# wise-ci

Authored CI checks, packaged as one distribution, `wise-ci`, for other repositories to
depend on. Every check is a module of one package, `wise_ci/<check>/`, and one command,
`uv run --locked wise-ci`, runs them all and prints a verdict for each. A repository pins wise-ci once,
by commit, in its dev dependencies.

## Writing a check

A check is a directory directly under `wise_ci/` holding `__init__.py`, `check.py` and `README.md`.
Every entry there whose name does not start with `_` or `.` must be one: the runner finds checks by
listing the directory, and an entry that is not a check, or that fails to import or lacks the
interface, is reported "not judged", naming it, while the rest still run and the run fails. A
`_`-prefixed entry is shared code and is never a check. The check's `__init__.py` holds only a module
docstring. Its `README.md` is the one home of the check's behaviour, its rulings and what it does not
catch.

`check.py` defines:

- `main() -> Verdict`, the check;
- `GITHUB_API = True` when the check reads the GitHub API, which gives it `GITHUB_TOKEN` and runs it
  only in CI; without it the token is left out of the check's environment (default `False`);
- for a language check, `CODEQL`, a `{language, build-mode}` mapping, with `file_set()`; the CodeQL
  matrix holds the language's leg when `file_set()` is not empty. An optional `config` is the CodeQL
  configuration's text;
- for a language check whose CodeQL leg is built by a command, `CODEQL_BUILD`, the `wise-ci.toml` key
  that states it, with `codeql_build() -> int`, which runs it. When the repository states a command
  there, or its `wise-ci.toml` cannot be read, the leg is marked `manual`, and the `codeql-analysis`
  job builds it in CodeQL's build mode `manual` by running `codeql_build` between CodeQL's `init` and
  `analyze`, so the analysis reads what the command compiles and no unit it does not. A copy of the
  workflow that reads no `manual` key keeps the declared build mode.

`Verdict` is defined in `wise_ci/_runner.py`: `PASSED`, `FAILED`, `NOT_JUDGED` and
`NOTHING_TO_JUDGE`, whose numeric values are the enum's. The runner reads a check's exit status as its verdict, and any other status,
a signal included, is "not judged", naming the status, so a check that forgets to return a verdict
fails closed. "Nothing to judge" is the check's own decision over tracked files, so a local run and
CI agree. A check prints its own reasons; the runner prints only the verdict.

The runner starts each check in its own process from the repository root, as
`python -P -m wise_ci._runner wise_ci.<check>`, with `--codeql-build` after it to run `codeql_build`. That form is
the runner's, not a developer's entry: `uv run --locked wise-ci [CHECK ...]` is, and with names it runs only those
checks. `wise-ci --codeql-matrix` prints the CodeQL matrix as one `matrix=<JSON>` line and runs no check.
`wise-ci --codeql-build LANGUAGE` runs the command a `manual` leg is built with, from the repository root and in the
environment the check's steps run under, exits with its status, and runs no check.

## Consuming the checks

A repository enrols by adding wise-ci to its dev dependencies (a tooling-only `pyproject.toml` with
`[tool.uv] package = false` and `requires-python = ">=3.12"` if it has no Python):

```toml
[dependency-groups]
dev = ["wise-ci"]

[tool.uv.sources]
wise-ci = { git = "https://github.com/WisewareOrg/wise-ci", rev = "<sha>" }
```

then pinning uv in the repository's mise file (`mise.toml`, `[tools]`, `uv = "<version>"`), running
`uv lock`, and copying, whole, [`.github/workflows/wise-ci.yml`](.github/workflows/wise-ci.yml) at the
commit its `rev` names. The copy is a one-time hand edit: nothing checks or rewrites it afterwards, and
it does not move with the pin. It holds the `wise-ci` job, which runs `uv run --locked wise-ci`, the
`codeql-matrix` job, the `codeql-analysis` job and the `codeql` job, which uploads the analysis's results.

Each of the copy's jobs sets its tools up with `jdx/mise-action`, which installs what the repository's
mise file pins and nothing else. The uv a job runs is therefore the repository's pinned uv; a repository
with no mise file, or one that does not pin uv, has no `uv` in the job, and the step that runs it fails.

The repository adds `wise-ci` to its ruleset's required status checks, deletes its own CodeQL legs for
the languages the matrix covers, and keeps one CodeQL configuration per category. Its local `check`
recipe is one line, `uv run --locked wise-ci`. The `wise-ci` job runs `branch`, `pr_title` and
`repo_floor` too, so the repository carries no job of its own for them. Jobs no shared check covers stay
the repository's own. The groups and extras the checks need are selected in the repository's own
`[tool.uv]` and dependency groups.

**The `wise-ci` job's grant is the grant of every check.** The copied job holds read permissions only
(see the file's `permissions`) and no secret. A repository that widens it gives that
grant to every check wise-ci runs.

**CodeQL.** The `codeql-analysis` job analyses each leg on every trigger the workflow has, and is not a
required context: it fails when it produces no analysis
([`docs/CI.md`](docs/CI.md#first-party-source-scanning) § First-party source scanning). An alert stops a merge
through the repository ruleset's `code_scanning` rule, where the ruleset carries it, and a dismissal is
recorded on the alert with its reason. A green `codeql-analysis` leg means the analysis ran, never that the
repository was clean.

**Versions and the lock.** `uv run --locked` installs from the repository's own `uv.lock`, not
wise-ci's: the checks' tools are `==`-pinned in wise-ci's `pyproject.toml`, but the rest of their
runtime closure resolves in each repository's own lock, so the closure wise-ci tested can differ from
the one a repository runs. A uv version the repository requires (`required-version`) that differs from
its mise pin fails the step at once. Checks run under each repository's interpreter: wise-ci's code holds
at every Python from 3.12, and a behaviour difference between interpreters above 3.12 is unmeasured.
A container build that installs the project's environment uses `uv sync --no-dev`; otherwise every
check tool, Node included, lands in the runtime image.

A repository pins wise-ci's commit once, in `rev`; wise-renovate's `wise-ci` group moves `rev` and the
lock in one pull request. Renovate's ordinary `github-actions` updates keep the action pins in each
repository's copy of the workflow current. The mise version in the copy's `mise-action` steps is read by a
Renovate pattern of the repository's own (wise-ci's is in `renovate.json`); the copy does not move with the pin.

## Versioning

wise-ci has no tags: a repository pins a merge commit, so each merge to `main` is a release, and each
pull request states its level and its effect on repositories. The level tracks whether a repository must
edit by hand what surrounds its pin, not how strict a check is:

- **Major** — the form of the dev dependency changes.
- **Minor** — a new check, or a check catching more than it did.
- **Patch** — a fix.

The level does not say whether a person reviews an update: every update is a digest update that
Renovate merges on green.
A stricter check is safe at minor: the repository's update pull request runs its CI, which goes red
before the new version reaches its `main`.

## Maintained tools

A tool someone else maintains — zizmor, commitlint, and the like — is decided tool by tool. As much as
possible is centralised here, though many such tools carry configuration specific to each project.

The org language standards run here as off-the-shelf tools with the one configuration this package ships beside
each check, and each tool's exit status is the verdict: [`python`](wise_ci/python/README.md),
[`go`](wise_ci/go/README.md), [`shell`](wise_ci/shell/README.md),
[`typescript`](wise_ci/typescript/README.md) and [`cpp`](wise_ci/cpp/README.md) over the tracked files of their
language, [`workflow_audit`](wise_ci/workflow_audit/README.md) over the workflows and
[`secret_scan`](wise_ci/secret_scan/README.md) over the history. A language's check has nothing to judge in a
repository that tracks none of its files, so a repository states nothing to select them. The checks' tools come
from [`wise_ci/_tools/mise.toml`](wise_ci/_tools/mise.toml), installed as its lock pins them, apart from the Python
and Node tools, which the distribution's own pins bring; a language's toolchain is the repository's own, from its
root mise file. `iconv`, which the UTF-8 step runs, is the host system's own and unpinned; a host without it is not judged.
A check of
this kind is a few lines of data over `wise_ci/_steps.py`, which also holds the line-length and UTF-8 steps the language
checks share.

## Documentation

- [`docs/README.md`](docs/README.md) — the documentation index: which document guarantees which
  kind of fact.
- [`docs/CI.md`](docs/CI.md) — every check this repository runs on itself: what it asserts and what
  it lets through.
- [`docs/TESTING.md`](docs/TESTING.md) — how a check is tested.
- [`docs/decisions/`](docs/decisions/README.md) — the decisions that took a trade study.
- [The organization contributing guide](https://github.com/WisewareOrg/.github/blob/main/CONTRIBUTING.md) — how to take part and get a change merged.
- [`SECURITY.md`](SECURITY.md) — the threat model.
