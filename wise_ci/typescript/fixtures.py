"""The valid repository `typescript` judges `passed`: the shared TypeScript project; never shipped."""

from wise_ci._testing import typescript_project
from wise_ci._testing.repo import FixtureRepo


def build_valid(repo: FixtureRepo) -> None:
    """Write the shared TypeScript project, its pin, its Prettier floor and its system-test location.

    Args:
        repo: The repository to write into.
    """
    typescript_project.build(repo)
