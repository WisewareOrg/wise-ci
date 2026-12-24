"""The valid repository `python_audit` judges `passed`: the shared Python project and its lock; never shipped."""

from wise_ci._testing import python_project
from wise_ci._testing.repo import FixtureRepo


def build_valid(repo: FixtureRepo) -> None:
    """Write the shared Python project and lock it offline; the project holds no package, so the lock holds none.

    Args:
        repo: The repository to write into.
    """
    python_project.build(repo)
    repo.run("uv", "lock", "--offline")
    repo.track("uv.lock")
