"""The valid repository `go` judges `passed`; never shipped."""

from wise_ci._testing.repo import FixtureRepo


def build_valid(repo: FixtureRepo) -> None:
    """Write a dependency-free Go module in its own directory, as a C++ file beside it would fail it.

    Args:
        repo: The repository to write into.
    """
    repo.write("golang/go.mod", "module example.invalid/valid\n\ngo 1.21\n")
    repo.write(
        "golang/valid.go",
        "// Package valid is a package every tool passes.\npackage valid\n\n"
        "// Add returns the sum of a and b.\nfunc Add(a, b int) int {\n\treturn a + b\n}\n",
    )
