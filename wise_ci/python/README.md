# python

Runs the org Python standard over every tracked `*.py` file, with the settings in this directory and not the
repository's own: `ruff check` and `ruff format --check` ([`ruff.toml`](ruff.toml)), `interrogate` and `pydoclint`
([`docstrings.toml`](docstrings.toml)), and, per tracked `uv.lock`, the tests, collected from `*_test.py` files only (`-o python_files=*_test.py`, so a test in a file named otherwise is not run
and the code it tests reads unreached), under coverage.py with
[`coverage.toml`](coverage.toml) (branch, `subprocess` patch, 100%, only `if TYPE_CHECKING:` blocks and `...` stub bodies
excluded; no `source` or `omit`, so a repository's own `[tool.coverage]` is not read), reported over every tracked `.py`
file whose path does not name test code or is stated as product code ([`product_coverage.py`](product_coverage.py)), then `ty check`
([`ty.toml`](ty.toml)) against `./.venv`, which that run has synced, then `uv lock --check` and `pip-audit` over
`uv export`, and then the shared line-length (LANG-7) and UTF-8 (LANG-10) steps over every tracked `.py` file
([`../_steps.py`](../_steps.py)). Each tool's exit status is the verdict. The Python tools are the `==` pins of the
distribution; uv comes from the repository's mise file. A repository tracking no `.py` file has nothing to judge, and a tracked `.py` file under no `uv.lock` is reached by the lock steps, so the check reports it not judged.

When no tracked `.py` file is product, the tests still run under coverage, no coverage report is made, and the
measured run collecting no test (pytest's exit status 5) passes; any other failure of that run still fails. Whatever
leaves pytest nothing collected or selected (a test in a file not named `*_test.py`, a repository's own `addopts`
deselection, `testpaths` or `collect_ignore`) then passes without a report, the tests it leaves out neither run nor
judged; a collection error is status 2 and still fails. A stated `[tests] system` location
still runs apart, and that run collecting no test fails the check. With one or more product files, a measured run
collecting no test fails.

In this repository `[tool.ruff]` in `pyproject.toml` is `extend = "wise_ci/python/ruff.toml"` and nothing else, so the editor
reads the rules the check runs.

`ty` with no `./.venv` fails with its own message. Not decided by a tool's exit status, and so not run: the
interpreter pin, the install-command and Dockerfile rules, and the shebang rule.

The three `[tests]` lists are read by the [`typescript`](../typescript/README.md) check too, so an entry may name a file of any
language; this check uses the `.py` files under it.

| `wise-ci.toml` key | Meaning |
|---|---|
| `[tests] product-code` | A list of strings, each a tracked file or a directory (by whole path segments) measured as product code though its path holds a test word, such as a fixture that is the product. The only way a repository states product code. A value that is not a list of strings, or an entry matching no tracked file of any kind, fails the check naming it. |
| `[tests] test-code` | The mirror of `product-code`: a list of strings, each a tracked file or a directory (by whole path segments) that is test code though no word of its path says so, such as a repository's own gate scripts, harnesses and helpers. It is left out of the files the coverage report is run over; it is still linted and type-checked as every tracked file. `product-code` is read first. The Python and TypeScript coverage steps read this key; the Go, C and C++ and shell checks read no `test-code` key. A value that is not a list of strings, an entry matching no tracked file of any kind, or a tracked file under an entry of both lists, fails the check naming it. |
| `[tests] system` | A list of strings, each a tracked file or a directory (by whole path segments) holding system tests (LANG-14; the standard names no table or key, so this is a reading of "states where its system tests are, in its `wise-ci.toml`"). Each is left out of the measured run by `pytest --ignore`, and is then run on its own, unmeasured, by a second `pytest` invocation over the stated locations whose failure fails the step. Absent or `[]` states none and the run is the one without it; LANG-14's rule that a repository stating nothing fails is not run by the shared checks. A location holding no `.py` file, such as another language's, is left out of both runs, since `pytest` would collect nothing there and fail. A value that is not a list of strings, or an entry matching no tracked file of any kind, fails the check naming it. |
| `[[advisory]]` | An array of tables, one per recorded advisory, each with `advisory` (the advisory's id, any alias `pip-audit` accepts), `package` and `reason`, all non-blank strings, in the `wise-ci.toml` beside the `uv.lock` it audits. The `pip-audit` step passes each `advisory` to `pip-audit --ignore-vuln` and nothing else of the entry: `package` and `reason` are the record, read by no tool. An entry lacking a field, an `advisory` holding whitespace (which would name more than one id), or `advisory` not an array of tables, fails the step naming the entry and the field. |

A vulnerability no entry names fails `pip-audit`; `govulncheck`, `npm audit` and osv-scanner read no record, so
their vulnerabilities fail whether or not an entry names them. An entry for an advisory the locked dependencies no
longer have is passed to `pip-audit` all the same and changes nothing: `pip-audit` reports no error for it and the step passes, so a
stale entry is not caught (LANG-16 is not run by the shared checks). The entry is the record form the standard gives for
`pip-audit`; the key names are a reading of its words ("naming the advisory, the package and the reason"), the standard
naming no table.

```sh
uv run --locked wise-ci python
```
