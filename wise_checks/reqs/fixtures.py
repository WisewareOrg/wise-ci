"""The valid repository `reqs` judges `passed`; never shipped."""

from wise_checks._testing import requirements_tree
from wise_checks._testing.repo import FixtureRepo

REQUIREMENTS = requirements_tree.REQUIREMENTS
SKIP_MARKER = ".claude/.doorstop.skip-all"


def build_valid(repo: FixtureRepo) -> None:
    """Write the requirements tree, the skip marker and the `.gitignore` of a tool directory.

    Args:
        repo: The repository to write into.
    """
    repo.write(SKIP_MARKER, "")
    repo.write(".gitignore", ".venv/\n")
    requirements_tree.build(repo)
