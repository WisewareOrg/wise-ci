"""The session fixture the `reqs` tests share."""

import pytest

from wise_checks._testing.repo import FixtureRepo
from wise_checks.reqs import fixtures


@pytest.fixture(scope="session")
def baseline(tmp_path_factory: pytest.TempPathFactory) -> FixtureRepo:
    """Build the valid repository once per worker, committed; each case works on its own copy.

    Building runs the real `doorstop` CLI for every item, so it is costly; the repository's own `env` is the only
    environment it reaches.

    Args:
        tmp_path_factory: The pytest factory for temporary directories.

    Returns:
        The committed valid repository.
    """
    repo = FixtureRepo(tmp_path_factory.mktemp("baseline") / "repo")
    fixtures.build_valid(repo)
    repo.commit()
    return repo
