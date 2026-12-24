"""The valid repository `secret_scan` judges `passed`; never shipped."""

from wise_ci._testing.repo import FixtureRepo

NOTES = "scan/notes.txt"


def build_valid(repo: FixtureRepo) -> None:
    """Write one file that holds no secret.

    Args:
        repo: The repository to write into.
    """
    repo.write(NOTES, "Nothing in this repository is a secret.\n")
