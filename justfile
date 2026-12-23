set shell := ["bash", "-uc"]

[doc("List the available recipes.")]
default:
    @just --list

[doc("Run every test in the tree, plain: no coverage, nothing excluded (docs/TESTING.md § Running tests locally).")]
test-plain:
    @uv run --locked pytest

[doc("Run the distribution's tests in parallel, the system tier left out, measured by line and branch and failing under 100% (docs/TESTING.md § Running tests locally).")]
test:
    @uv run --locked pytest -n auto --ignore=system --cov
