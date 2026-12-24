# python

Runs the org Python standard over every tracked `*.py` file, with the settings in this directory and not the
repository's own: `ruff check` and `ruff format --check` ([`ruff.toml`](ruff.toml)), `interrogate` and `pydoclint`
([`docstrings.toml`](docstrings.toml)), `ty check` ([`ty.toml`](ty.toml)) against `./.venv`, and, per tracked `uv.lock`,
`uv lock --check` and `pip-audit` over `uv export`. Each tool's exit status is the verdict. The Python tools are the
`==` pins of the distribution; uv comes from the repository's mise file. A repository tracking no `.py` file has nothing to
judge.

`ty` with no `./.venv` fails with its own message. Not decided by a tool's exit status, and so not run: coverage, the
line-length count, the interpreter pin, the install-command and Dockerfile rules, and the shebang rule.

```sh
uv run --locked wise-ci python
```
