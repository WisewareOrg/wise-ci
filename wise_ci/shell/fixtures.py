"""The valid repository `shell` judges `passed`; never shipped."""

from wise_ci._testing import shell_project
from wise_ci._testing.repo import FixtureRepo


def build_valid(repo: FixtureRepo) -> None:
    """Write the shared shell project: its scripts, its library, its tests and the root `.editorconfig`.

    Args:
        repo: The repository to write into.
    """
    shell_project.build(repo)
