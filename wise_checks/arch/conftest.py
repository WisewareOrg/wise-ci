"""The session fixture the `arch` tests share."""

import os

import pytest

from wise_checks._testing.repo import FixtureRepo
from wise_checks.arch import fixtures


@pytest.fixture(scope="session")
def baseline(tmp_path_factory: pytest.TempPathFactory, npm_cache: None) -> FixtureRepo:
    """Build the valid repository once per worker, committed; each case works on its own copy.

    The builder runs the model stage in-process against the real LikeC4, so it runs with `os.environ` made equal to
    the repository's own `env`, as the function-scoped `isolated_env` does for a case. A failing run leaves
    `--intent-to-add` entries in the index, which is why no case reuses the baseline itself.

    Args:
        tmp_path_factory: The pytest factory for temporary directories.
        npm_cache: The session's warm npm cache, so the builder's LikeC4 run is an install hit.

    Returns:
        The committed valid repository.
    """
    repo = FixtureRepo(tmp_path_factory.mktemp("baseline") / "repo")
    with pytest.MonkeyPatch.context() as monkeypatch:
        for name in set(os.environ) - set(repo.env):
            monkeypatch.delenv(name)
        for name, value in repo.env.items():
            monkeypatch.setenv(name, value)
        fixtures.build_valid(repo)
    repo.commit()
    return repo
