"""The valid repository `python` judges `passed`; never shipped."""

import sys

from wise_checks._testing import python_project
from wise_checks._testing.repo import FixtureRepo


def build_valid(repo: FixtureRepo) -> None:
    """Write the shared Python project and a `.venv` for ty to check against; a second call keeps the first `.venv`.

    Args:
        repo: The repository to write into.
    """
    python_project.build(repo)
    repo.run("uv", "venv", "-q", "--allow-existing", "--python", sys.executable, ".venv")
