"""Tells test code from product code by LANG-17, and reads what a repository states of either in `[tests]`."""

import re
from typing import Any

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


def _stated(config: dict[str, Any], key: str, tracked: list[str]) -> tuple[str, ...]:
    """Read one list of `[tests]`, each entry a file or a directory by whole path segments.

    Args:
        config: The parsed `wise-ci.toml`.
        key: The list's key.
        tracked: Every tracked path, whatever the file's language.

    Returns:
        The entries; an absent key and `[]` state none.

    Raises:
        ValueError: The value is not a list of strings, or an entry matches no tracked path.
    """
    entries = config.get("tests", {}).get(key, [])
    if not isinstance(entries, list) or not all(isinstance(entry, str) for entry in entries):
        raise ValueError(f"[tests] {key} in wise-ci.toml is not a list of strings")
    for entry in entries:
        if not any(is_under(name, entry) for name in tracked):
            raise ValueError(f"[tests] {key} entry {entry!r} in wise-ci.toml matches no tracked file")
    return tuple(entries)


def stated_product_code(config: dict[str, Any], tracked: list[str]) -> tuple[str, ...]:
    """Read the paths a repository states as product code, each a file or a directory.

    Args:
        config: The parsed `wise-ci.toml`.
        tracked: Every tracked path, whatever the file's language.

    Returns:
        The `[tests] product-code` entries.
    """
    return _stated(config, "product-code", tracked)


def stated_test_code(config: dict[str, Any], tracked: list[str], product_code: tuple[str, ...]) -> tuple[str, ...]:
    """Read the paths a repository states as test code though no word of the path says so, each a file or a directory.

    Args:
        config: The parsed `wise-ci.toml`.
        tracked: Every tracked path, whatever the file's language.
        product_code: The `[tests] product-code` entries.

    Returns:
        The `[tests] test-code` entries.

    Raises:
        ValueError: A tracked path lies under an entry of this list and of `product-code`.
    """
    entries = _stated(config, "test-code", tracked)
    for name in tracked:
        if any(is_under(name, entry) for entry in entries) and any(is_under(name, entry) for entry in product_code):
            raise ValueError(f"{name} is stated under both [tests] test-code and [tests] product-code in wise-ci.toml")
    return entries


def stated_system_tests(config: dict[str, Any], tracked: list[str]) -> tuple[str, ...]:
    """Read the locations a repository states as holding its system tests, each a file or a directory.

    Args:
        config: The parsed `wise-ci.toml`.
        tracked: Every tracked path, whatever the file's language.

    Returns:
        The `[tests] system` entries.
    """
    return _stated(config, "system", tracked)
