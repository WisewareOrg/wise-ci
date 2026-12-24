"""The valid repository `secret_scan` judges `passed`; never shipped."""

from wise_ci._testing.repo import FixtureRepo


def build_valid(repo: FixtureRepo) -> None:
    """Write nothing: the composed repository's own commits hold no secret.

    Args:
        repo: The repository to write into.
    """
