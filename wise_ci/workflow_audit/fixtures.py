"""The valid repository `workflow_audit` judges `passed`; never shipped."""

from wise_ci._testing import workflow_project
from wise_ci._testing.repo import FixtureRepo


def build_valid(repo: FixtureRepo) -> None:
    """Write the shared valid workflow.

    Args:
        repo: The repository to write into.
    """
    workflow_project.build(repo)
