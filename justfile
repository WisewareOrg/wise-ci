set shell := ["bash", "-uc"]

[doc("List the available recipes.")]
default:
    @just --list

[doc("Run every test in the tree but the CodeQL CLI classes, plain: no coverage (docs/TESTING.md § Running tests locally).")]
test-plain:
    @uv run --locked pytest --deselect wise_ci/cpp/codeql_test.py::TestQuerySet --deselect wise_ci/cpp/codeql_test.py::TestJplSuite --deselect wise_ci/cpp/codeql_test.py::TestWiseCiQueries
