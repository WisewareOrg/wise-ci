# python

Runs the org Python standard against the repository at the working directory: the `utf-8`, `floor` and `toolchain` rules,
`ruff check`, `ruff format --check`, `interrogate`, `pydoclint`, `ty check` and the `records` and `line length` rules, in
that order, every part every run. Each tool's own output follows a `python: <name>` header, unfiltered. The verdict is not judged if any tool was not judged, else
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
  there is none. ruff reads the repository's own `[tool.ruff]` (`--config pyproject.toml`), which the `floor`
  part holds to [`ruff-floor.toml`](ruff-floor.toml). ty runs against `./.venv` on the shipped
  `ty-settings.toml` (`--config-file`), so a repository's `[tool.ty]` and `ty.toml` govern nothing: the default
  rules with warnings as errors, `# type: ignore` not honoured, and an unused or blanket `# ty: ignore` an error.

**A repository tracking no `.py` file has nothing to judge**: it prints the one line `python: no Python — no
tracked .py files.` and no part runs.

**`utf-8` (LANG-10)**: a tracked Python file whose bytes are not UTF-8 fails, `<path>: not UTF-8 (LANG-10)`. It is
reported here once and is handed to no other part's file list.

**`floor` (PY-1 to PY-5, LANG-6)**: the repository's root `[tool.ruff]` equals the `[tool.ruff]` table of
`ruff-floor.toml`, which is shaped to paste. `src` is the one key excepted; `lint.select` and `lint.ignore` compare as
sets, every other list in order, and a key the floor lacks is a difference. It also fails a tracked `ruff.toml` or
`.ruff.toml` anywhere, a `[tool.ruff]` in a `pyproject.toml` below the root, and a `requires-python` whose lower
bound is below 3.12. Each difference prints `pyproject.toml: [tool.ruff] <key>: differs from the floor`.

**`toolchain` (LANG-3, PY-12)**: the interpreter is pinned once, in a root `.python-version` holding one `X.Y.Z` line
(blank lines and whole-line `#` comments aside). It fails when that file is missing or holds anything else, when a
tracked `.python-version` sits below the root, and when any tracked mise file or `.tool-versions` also pins `python`,
even at the same version. A mise or `.tool-versions` file that cannot be read, or a tracked file naming a variable
that moves mise's files, makes the part `not judged: <path>: <why>`; the other parts still run. The part reads
mise's own registry to tell the names of Python (`mise tool <key> --backend`), so it needs `mise` on `PATH`. A
tracked Python script whose first line starts `#!` and not `#!/usr/bin/env ` (one space) also fails (PY-12), naming the
file and the line.

**`records` (COD-3, LANG-11)**: a `# noqa` or `# ty: ignore` comment with no ` -- <reason>` after its codes fails,
naming the file and the line: `<path>:<line>: <marker> has no reason`.

**`line length` (LANG-7)**: a line is at most 120 characters, counted as Unicode code points without its line
terminator. A longer line passes only when the run of non-whitespace characters holding its 121st character continues to
the line's end, so a long URL passes and trailing whitespace after it does not. Whitespace is a space or a tab, and only
LF ends a line. Each failure prints `<path>:<line>: longer than 120 characters (LANG-7)`.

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
