"""Tells test code from product code by the words of LANG-17, for the checks that measure product code."""

import re

_TEST_WORDS = frozenset({"mock", "mocks", "test", "tests", "testing", "fixture", "fixtures"})


def is_under(path: str, entry: str) -> bool:
    """Say whether a path is the entry or lies under it, by whole path segments.

    Args:
        path: The tracked path.
        entry: A stated file or directory.

    Returns:
        True for the entry itself or a path beneath it.
    """
    return path == entry or path.startswith(f"{entry.rstrip('/')}/")


def is_test_code(path: str, product_code: tuple[str, ...], test_code: tuple[str, ...]) -> bool:
    """Say whether the standard's naming makes a tracked path test code.

    Args:
        path: The tracked path.
        product_code: The paths the repository states as product code, each a file or a directory.
        test_code: The paths the repository states as test code, each a file or a directory.

    Returns:
        False for a path equal to, or under, one of `product_code`, and True for one under `test_code`. Otherwise
        True for a `conftest.py`, or a path with a test word in it, the words split at `/`, `.`, `_` and `-` and
        before an upper-case letter that follows a lower-case one.
    """
    if any(is_under(path, stated) for stated in product_code):
        return False
    if any(is_under(path, stated) for stated in test_code):
        return True
    words = re.split(r"[/._-]", re.sub(r"(?<=[a-z])(?=[A-Z])", "/", path))
    return path.rsplit("/", 1)[-1] == "conftest.py" or not _TEST_WORDS.isdisjoint(word.lower() for word in words)
