set shell := ["bash", "-uc"]

[doc("List the available recipes.")]
default:
    @just --list

[doc("Run every test in the tree, plain: no coverage, nothing excluded (docs/TESTING.md § Running tests locally).")]
test-plain:
    @uv run --locked pytest
