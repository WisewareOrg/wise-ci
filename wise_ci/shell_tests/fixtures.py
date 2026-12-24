"""The valid repository `shell_tests` judges `passed`; never shipped."""

from wise_ci._testing import shell_project
from wise_ci._testing.repo import FixtureRepo


def build_valid(repo: FixtureRepo) -> None:
    """Write the shared shell project: scripts, a library and the `.bats` tests that start them.

    Args:
        repo: The repository to write into.
    """
    shell_project.build(repo)
