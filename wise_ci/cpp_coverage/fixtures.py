"""The valid repository `cpp_coverage` judges `passed`: the shared C and C++ project; never shipped."""

from wise_ci._testing import cpp_project
from wise_ci._testing.repo import FixtureRepo


def build_valid(repo: FixtureRepo) -> None:
    """Write the shared C and C++ project, its pin, its declarations and its system-test location.

    Args:
        repo: The repository to write into.
    """
    cpp_project.build(repo)
