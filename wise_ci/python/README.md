# python

Runs the org Python standard against the repository at the working directory: the `toolchain` rule, `ruff check`,
`ruff format --check`, `interrogate`, `pydoclint` and `ty check`, in that order, every tool every
run. Each tool's own output follows a `python: <name>` header, unfiltered. The verdict is not judged if any tool was not judged, else
failed if any tool failed. The tools are `==`-pinned in this package, so CI and a local run use the
same versions; why they ride the one pin is
[ADR 0003 rev 2](../../docs/decisions/0003-one-entry-pinned-once.md)'s.

- interrogate reads the shipped `settings.toml` (`-c`): 100% with `ignore-overloaded-functions`, so a
  repository's `[tool.interrogate]` governs nothing. pydoclint reads the same file (`--config`): the Google style,
  type hints in signatures and not in docstrings, return types unchecked, short docstrings checked, `__init__`
  docstrings allowed and `Raises` sections not checked.
- Every tool receives the tracked Python files by path, so a tracked file under a gitignored path is judged.
  The set is `wise_ci/python/file_set.py`'s: each tracked `.py` and `.pyi` file, and each tracked file with no
  suffix that is Python by its first line (`python`, `python3`, `python3.N` or `python3.Nt` through `env` or
  directly, or `uv` with `--script`) or by a PEP 723 `# /// script` block. interrogate receives the `.py` and
  `.pyi` members alone, since it refuses any other path, and prints `no .py or .pyi file to read` where
  there is none. ruff reads the repository's own `[tool.ruff]`, which
  [`../python_floor/README.md`](../python_floor/README.md) holds to the floor. ty runs against `./.venv` on the shipped
  `ty-settings.toml` (`--config-file`), so a repository's `[tool.ty]` and `ty.toml` govern nothing: the default
  rules with warnings as errors, `# type: ignore` not honoured, and an unused or blanket `# ty: ignore` an error.

**A repository tracking no `.py` file has nothing to judge**: it prints the one line `python: no Python — no
tracked .py files.` and no tool runs, as `python_floor` does.

**`toolchain` (LANG-3)**: the interpreter is pinned once, in a root `.python-version` holding one `X.Y.Z` line
(blank lines and whole-line `#` comments aside). It fails when that file is missing or holds anything else, when a
tracked `.python-version` sits below the root, and when any tracked mise file or `.tool-versions` also pins `python`,
even at the same version. A mise or `.tool-versions` file that cannot be read, or a tracked file naming a variable
that moves mise's files, makes the part `not judged: <path>: <why>`; the other parts still run. The part reads
mise's own registry to tell the names of Python (`mise tool <key> --backend`), so it needs `mise` on `PATH`.

A tool's status 1 is a failure; any other nonzero status is `not judged: <tool> exited <status>`.

**Run with no `.venv` at the working directory, and ty prints `not judged — no .venv at ./.venv; run
uv sync first`**, makes the check not judged, and the other four tools still run. ty is never left to find an
interpreter itself, which would silently resolve against the wrong environment.

**What this does not catch:** whether a `Raises` section lists the right errors. pydoclint's checks of it (DOC501,
DOC502, DOC503) are off: no setting tells an error a function lets propagate from one it cannot raise, and a docstring
that lists the propagated errors is valid Google style (§3.8). The list is the errors relevant to the interface, a
judgement for review. Also not caught: anything ty cannot see without a build. ty and ruff see what
`uv run --locked` syncs. A module the project's build backend builds is built by that sync; a module
any other build makes is unresolved.

## Run locally

Sync the repository with the distribution installed as [`../../README.md`](../../README.md)
§ Consuming the checks describes, then run it from the repository root:

```sh
uv run --locked wise-ci python
```

No arguments.

Run it from the root of the repository it checks: the repository is the working directory, so a run
from a subfolder sees only that subtree, and a subtree with no `.py` file has nothing to judge.
