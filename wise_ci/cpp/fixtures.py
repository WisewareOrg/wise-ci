"""The valid repository `cpp` judges `passed`; never shipped."""

from wise_ci._testing.repo import FixtureRepo


def build_valid(repo: FixtureRepo) -> None:
    """Write one source file every tool passes.

    Args:
        repo: The repository to write into.
    """
    repo.write("valid.cpp", "int add(int a, int b) {\n    return a + b;\n}\n")
