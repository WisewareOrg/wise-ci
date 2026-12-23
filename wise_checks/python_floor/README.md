# python_floor

Holds the repository's root `pyproject.toml` to the org Python floor, so a repository's ruff
configuration cannot drift from the standard `python` assumes. Has nothing to judge, printing a `no Python` line
and not reading `pyproject.toml`, when `git ls-files '*.py'` is empty. Otherwise:

- a root `pyproject.toml` must exist;
- `[tool.ruff]` may hold only `line-length = 120`, `lint.select` equal as a set to
  `E, F, W, I, UP, B, SIM, D, D417`, `lint.pydocstyle.convention = "google"`, and `src` (any value,
  never judged); any other key, or a different value, fails;
- `[tool.ty]`, `[tool.interrogate]` and `[tool.pydoclint]` must be absent;
- `requires-python` must be present with a lower bound of at least 3.12;
- no tracked `ruff.toml`, `.ruff.toml` or `ty.toml` exists anywhere, and no `pyproject.toml` below
  the root has a `[tool.ruff]` or `[tool.ty]`, since either would configure the tool outside the
  allowlist.

One stderr line per violation, in a fixed order, no summary: `pyproject.toml: [<table>] <key>:
<reason>` for the root file, `<path>: not allowed by the floor` for a stray configuration file, and
`<path>: [tool.<table>] not allowed by the floor` for a stray table below the root; a pass prints
`python_floor: pyproject.toml meets the floor.`. The floor is data at the top of
[`check.py`](check.py).

**What this does not catch:** that the repository runs `python` at all, or that it passes. The
floor holds the configuration only.

## Run locally

From the repository root, with the distribution installed as [`../../README.md`](../../README.md)
§ Consuming the checks describes:

```sh
uv run --locked wise-checks python_floor
```

No arguments.

Run it from the root of the repository it checks: the repository is the working directory, so a run
from a subfolder sees only that subtree. A subfolder that tracks `.py` files but holds no
`pyproject.toml` fails as missing, and one with no `.py` file has nothing to judge.
