"""The valid repository `typescript_coverage` judges `passed`: the shared TypeScript project and its tests; never shipped."""

from wise_ci._testing import typescript_project
from wise_ci._testing.repo import FixtureRepo


def build_valid(repo: FixtureRepo) -> None:
    """Write the shared TypeScript project, whose two Vitest projects reach every statement and branch.

    Args:
        repo: The repository to write into.
    """
    typescript_project.build(repo)
