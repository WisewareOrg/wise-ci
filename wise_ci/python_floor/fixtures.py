"""The valid repository `python_floor` judges `passed`; never shipped."""

from wise_checks._testing import python_project
from wise_checks._testing.repo import FixtureRepo


def build_valid(repo: FixtureRepo) -> None:
    """Write the shared Python project.

    Args:
        repo: The repository to write into.
    """
    python_project.build(repo)
