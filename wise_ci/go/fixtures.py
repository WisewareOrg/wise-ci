"""The valid repository `go` judges `passed`; never shipped."""

from wise_ci._testing.repo import FixtureRepo


def build_valid(repo: FixtureRepo) -> None:
    """Write a dependency-free Go module in its own directory, with a test reaching all of it.

    Args:
        repo: The repository to write into.
    """
    repo.write("golang/go.mod", "module example.invalid/valid\n\ngo 1.21\n")
    repo.write(
        "golang/valid.go",
        "// Package valid is a package every tool passes.\npackage valid\n\n"
        "// Add returns the sum of a and b.\nfunc Add(a, b int) int {\n\treturn a + b\n}\n",
    )
    repo.write(
        "golang/valid_test.go",
        'package valid\n\nimport "testing"\n\nfunc TestAdd(t *testing.T) {\n\tif Add(1, 2) != 3 {\n'
        '\t\tt.Fatal("Add(1, 2) is not 3")\n\t}\n}\n',
    )
