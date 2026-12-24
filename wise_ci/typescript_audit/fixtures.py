"""The valid repository `typescript_audit` judges `passed`: the shared TypeScript project and its lock; never shipped."""

from wise_ci._testing import typescript_project
from wise_ci._testing.repo import FixtureRepo


def build_valid(repo: FixtureRepo) -> None:
    """Write the shared TypeScript project, whose lock holds Vitest's whole tree and no advisory.

    Args:
        repo: The repository to write into.
    """
    typescript_project.build(repo)
