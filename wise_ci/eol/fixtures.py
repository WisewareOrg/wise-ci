"""The valid repository `eol` judges `passed`; never shipped."""

from wise_checks._testing.repo import FixtureRepo

VALID_FILE = "eol-valid.txt"


def build_valid(repo: FixtureRepo) -> None:
    """Write one LF-only tracked text file.

    Args:
        repo: The repository to write into.
    """
    repo.write(VALID_FILE, "line one\nline two\n")
