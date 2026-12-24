# python_coverage

Runs the repository's own tests, measured, and fails when they leave any product code unreached. A run is five parts,
each under a `python_coverage: <name>` header, in this order: `locations`, `tests`, `skips`, `system tier`, `reach`.
Every part runs every time, except that a `locations` failure stops the check. The verdict is not judged if any part
could not judge, else failed if any part failed. A repository tracking no Python file has nothing to judge, and no
part runs.

## The repository's statement

`wise-ci.toml` at the repository root states the system tier and, optionally, product code kept under test-looking
names ([`../../README.md`](../../README.md) § Versioning):

```toml
[tests]
system = ["tests/system"]        # literal repository paths, files or directories; [] says there is no system tier
product-code = ["pkg/fixtures"]  # literal repository paths whose files are product code whatever their path (LANG-17)
```

`[tests] system` is required in a repository with Python: a missing file or a missing key is `not judged: wise-ci.toml
states no [tests] system, which this check requires (README § Versioning)`. A file that is not valid is not judged on
one line to standard error, `python_coverage: wise-ci.toml is not valid; its row in the table names the cause`.

**`locations`** checks each entry of both keys with `git --literal-pathspecs ls-files --error-unmatch`. An entry holding
no tracked file (absent, untracked, an empty directory, beginning with `-`, or carrying pathspec magic) fails, naming
the entry; an entry git cannot judge (absolute, or outside the repository) is not judged, naming the entry. An entry
holding only non-Python files is valid. The check stops after this part when it fails or is not judged.

## What is product code

The population P is every tracked Python file that is not a `.pyi` stub, not in the system tier and not test code.
Test code is told by its path alone ([`../../README.md`](../../README.md) LANG-17): a basename matching `*_test.py` or
`conftest.py` is test code wherever it sits; else a file under a `[tests] product-code` location is product code; else
a file with a word of `mock`, `mocks`, `test`, `tests`, `testing`, `fixture` or `fixtures` in its path is test code
(the path split at `/`, `.`, `_` and `-` and before an upper-case letter that follows a lower-case one). Nothing is read
of what imports what. A file named a test word that is product, and not under a stated location, is left out of P;
whether it is a mock or a helper is review's. A repository whose tracked Python is all test code, stubs or system tier
has no product Python: the check prints `python_coverage: no product Python — every tracked Python file is test code, a
stub or under [tests] system.`, runs no test and has nothing to judge.

## The run

pytest runs as `-m pytest` inside `coverage run`, under the runner's own interpreter, given no path, so it collects as
the repository's own pytest configuration says; whatever that leaves out reads unreached and fails.

| Flag | Holds |
|---|---|
| `-o python_files=*_test.py` | The test postfix (LANG-9): a file named another way is not collected, reads 0% and fails |
| `-o addopts=`, and `PYTEST_ADDOPTS` removed from the environment | No repository option adds or drops tests through `addopts` (LANG-2, TST-14) |
| `--ignore=<entry>` per `[tests] system` entry | The system tier is not collected (TST-14) |
| `--strict-markers`, `--strict-config` | A misspelled marker or option fails (TST-11) |
| `--runxfail` | An expected-failure mark no longer passes a broken test (TST-7) |
| `--junitxml=<temporary file>` | Any skip fails the run, each named (TST-7) |
| `-p no:cacheprovider` | No state carries between runs (TST-13) |
| `-p wise_ci.python_coverage.ledger` | A collected case that never ran fails the run, named (TST-7) |

The check passes no `--import-mode`: pytest's default, `prepend`, lets a beside-unit test import its non-package
sibling. The environment is the runner's without `PYTEST_ADDOPTS`, `GITHUB_TOKEN` and every `COVERAGE_*` and
`COV_CORE_*` variable, with `COVERAGE_FILE` set to a fresh temporary path and `PYTHONDONTWRITEBYTECODE` set, so a run
leaves the repository as it found it. A test that starts a Python child passes `os.environ` and `sys.executable`
through, or the child is unmeasured.

The coverage settings are the shipped [`settings.toml`](settings.toml), passed by `--rcfile`, so a repository's
`[tool.coverage]` governs nothing: branch coverage with `patch = ["subprocess"]`, threads and multiprocessing,
`fail_under = 100` over the population (any unreached line or branch fails, said in those words and never as a
percentage), `partial_branches = []`, and two `exclude_lines` patterns only: an `if TYPE_CHECKING:` block and a stub
body `...` after a signature. There is no comment pattern, so `# pragma: no cover` and `# pragma: no branch` count
their lines. `source` and `omit` are not set.

## The parts

- **`tests`**: pytest's own output, then its status. Statuses 1 to 5 print `pytest exited <N>` and fail; any other
  status, a signal's negative one included, prints `not judged: pytest exited <N>`. The ledger prints
  `<nodeid>: collected but not run` for each case that was collected and never got a report, whichever hook removed it
  (`modifyitems`, `collection_finish`, the run loop, `-k`, `--deselect`), and ends the run with status 1.
- **`skips`**: read from the JUnit report after status 0 or 1; `<case>: skipped` fails for each skipped case (a marker,
  a parametrised case, `pytest.skip()`, a module skipped at collection, `importorskip`). After any other status it
  prints `not read: the run did not reach its tests`. A report that is missing, does not parse or holds no case is
  `not judged: the JUnit report is missing, does not parse or holds no test case`; a report without the ledger's
  testsuite property `wise-ci-ledger=ran`, which a `conftest.py` that unregisters the ledger leaves, is `not judged:
  the removal ledger did not run`.
- **`system tier`**: the combined coverage data is read for the files of the system tier. A file with an executed line
  fails, `<path>: a system-tier file ran in the measured run`; every route that brings such a file into the run
  executes its module-level lines, so one measurement covers them all. A `coverage combine` that exits nonzero (the run
  wrote no data) prints `not judged: coverage combine exited <N>` and ends the check.
- **`reach`**: `coverage report` over the population, printed as coverage.py writes it (`Name Stmts Miss Branch BrPart
  Cover Missing`). Status 2, `fail_under`, fails; any other nonzero status prints `not judged: coverage exited <N>`.

## Code shapes the gate requires

Each follows from the settings, not from a rule of its own: a body that never runs is a docstring alone, not `...`
(the stub pattern hides only a body after a signature); a test passes `os.environ` to a child; a failure path in test
code is a one-line `assert` or a library's raise, and a mock records calls for the test to judge; a job-time fixture
builder is called by import, with no `__main__` block; beside-unit tests in a non-package directory do not share a
basename; code only the system tier uses lives under its stated location; `pytest.importorskip`, `skipif` and
`pytest.skip()` are not used in the measured tiers. A contract test's fixture starts its outside system from an image
pinned by digest and waits for readiness through a maintained library, never a hand-written loop; a developer without
Docker gets a red local run.

## What this does not catch

- A real system location left out of `[tests] system`: its tests run measured and raise reach. Review holds the tier
  (TST-3), reading the file against the repository's testing document (TST-6).
- An untracked `*_test.py` in a developer's tree runs locally and can raise local reach; CI checks out clean, so CI's
  verdict is a function of the revision (TST-13).
- A stray pytest plugin installed locally beyond the lock stays importable and can change a local run, never CI's.
- One Python project per repository root: a repository whose tests need a second project's environment fails closed.
- A contract test that needs a credential cannot run measured, since the coverage run drops `GITHUB_TOKEN`. It runs
  unmeasured in the repository's own job, and the code only it reaches must also be reached by a measured test that
  mocks the boundary.

## Run locally

Sync the repository, then run it from the repository root:

```sh
uv run --locked wise-ci python_coverage
```

No arguments. The run is the repository's whole test suite, measured.
