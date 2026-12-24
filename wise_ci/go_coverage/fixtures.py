"""The valid repository `go_coverage` judges `passed`: the shared Go module and its stated system tier; never shipped."""

from wise_ci._testing import go_project
from wise_ci._testing.repo import FixtureRepo


def build_valid(repo: FixtureRepo) -> None:
    """Write the shared Go module, its pins and its system-test location, which `commit()` writes as `[tests] system`.

    Args:
        repo: The repository to write into.
    """
    go_project.build(repo)
