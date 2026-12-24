# wise-ci

Authored CI checks, packaged as one distribution, `wise-ci`, for other repositories to
depend on. Every check is a module of one package, `wise_ci/<check>/`, and one command,
`uv run --locked wise-ci`, runs them all and prints a verdict for each. A repository pins wise-ci once,
by commit, in its dev dependencies. The tools the checks run come from the distribution too: the PyPI
ones are pinned in its `pyproject.toml`, the Node ones in each check's own `package.json` and lock, and every other
one in `wise_ci/_tools/mise.toml` and its lock, installed through mise as a check first runs it.

## Writing a check

A check is a directory directly under `wise_ci/` holding `__init__.py`, `check.py` and `README.md`.
Every entry there whose name does not start with `_` or `.` must be one: the runner finds checks by
listing the directory, and an entry that is not a check, or that fails to import or lacks the
interface, is reported "not judged", naming it, while the rest still run and the run fails. A
`_`-prefixed entry is shared code and is never a check: code that checks of more than one language use
is a `_`-prefixed module (`_mise.py`, `_toolchain.py`, `_records.py`), and code that only one language's checks
share lives in that language's static check, `wise_ci/<language>/`, which the language's other checks import (for
example `python_coverage` imports `wise_ci.python.file_set`). The check's `__init__.py` holds only a module
docstring. Its `README.md` is the one home of the check's behaviour, its rulings and what it does not
catch.

`check.py` defines:

- `main() -> Verdict`, the check;
- `GITHUB_API = True` when the check reads the GitHub API, which gives it `GITHUB_TOKEN` and runs it
  only in CI; without it the token is left out of the check's environment (default `False`);
- for a language check, `CODEQL`, a `{language, build-mode}` mapping, with `file_set()`; the CodeQL
  matrix holds the language's leg when `file_set()` is not empty.

`Verdict` is defined in `wise_ci/_runner.py`: `PASSED`, `FAILED`, `NOT_JUDGED` and
`NOTHING_TO_JUDGE`, whose numeric values are the enum's. The runner reads a check's exit status as its verdict, and any other status,
a signal included, is "not judged", naming the status, so a check that forgets to return a verdict
fails closed. "Nothing to judge" is the check's own decision over tracked files, so a local run and
CI agree. A check prints its own reasons; the runner prints only the verdict.

The runner starts each check in its own process from the repository root, as
`python -P -m wise_ci._runner wise_ci.<check>`. That form is the runner's, not a developer's entry:
`uv run --locked wise-ci [CHECK ...]` is, and with names it runs only those checks.
`wise-ci --codeql-matrix` prints the CodeQL matrix as one `matrix=<JSON>` line, appends it to the file
`GITHUB_OUTPUT` names when that is set, and runs no check. `wise-ci --prepare` runs the repository's
`wise-ci.toml` row alone, its prepare among it. `wise-ci --codeql-sarif` edits the SARIF files in the
CodeQL analysis job's `codeql-sarif` directory under `RUNNER_TEMP`, dropping the results located in
untracked files and then applying the `sarif_review` of the check that owns the analysis: for C and C++ that drops the
results of F´ rules outside flight code and adds a `wise-ci/cpp/not-extracted` result for each tracked C or C++ file the
analysis did not extract. Each edit prints its count.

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
`codeql-matrix` job, the `codeql-analyze` job, which analyses every leg with no write grant, and the
`codeql` job, which uploads each leg's results and runs no repository code. The `wise-ci` job needs the
`codeql` job and runs whatever it concluded, so that a leg that was dropped fails `code_scanning` instead of
skipping the job; its last step fails a cancelled run.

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

**CodeQL.** The `codeql-analyze` job analyses each leg on every trigger the workflow has, and the `codeql`
job uploads the results. Neither is a required context: the `wise-ci` job's `code_scanning` check reads the
analyses and alerts the run's commit carries and fails on every open alert at any severity, and on a dismissal
that records no comment, or, for a security alert, no accepted reason. A pull request's analysis is full, not
limited to the changed lines (`CODEQL_ACTION_DIFF_INFORMED_QUERIES: 'false'`). A leg with no analysis at the
run's commit is not judged. The `codeql-matrix` job installs uv alone, so the repository's mise file must pin
`uv` under that key and its `mise.lock` must hold it (`mise lock` writes it).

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

- **Major** — the form of the dev dependency changes, or a `wise-ci.toml` key is added as required, removed or renamed.
- **Minor** — a new check, or a check catching more than it did.
- **Patch** — a fix.

The level does not say whether a person reviews an update: every update is a digest update that
Renovate merges on green.
A stricter check is safe at minor: the repository's update pull request runs its CI, which goes red
before the new version reaches its `main`.

## Maintained tools

A tool someone else maintains — zizmor, commitlint, and the like — is decided tool by tool. As much as
possible is centralised here, though many such tools carry configuration specific to each project.

The org Python standard is the one tool set run from here: see
[`wise_ci/python/README.md`](wise_ci/python/README.md) for the tools and the ruff floor, since ruff's
configuration is read by the editor from the repository. How a repository's ruff configuration is held to the
check's is [ADR 0002 rev 3](docs/decisions/0002-org-python-standards-in-wise-ci.md)'s.

## Documentation

- [`docs/README.md`](docs/README.md) — the documentation index: which document guarantees which
  kind of fact.
- [`docs/CI.md`](docs/CI.md) — every check this repository runs on itself: what it asserts and what
  it lets through.
- [`docs/TESTING.md`](docs/TESTING.md) — how a check is tested.
- [`docs/decisions/`](docs/decisions/README.md) — the decisions that took a trade study.
- [The organization contributing guide](https://github.com/WisewareOrg/.github/blob/main/CONTRIBUTING.md) — how to take part and get a change merged.
- [`SECURITY.md`](SECURITY.md) — the threat model.
