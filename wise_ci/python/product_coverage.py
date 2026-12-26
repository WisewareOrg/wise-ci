"""Measures a Python project's tests over its product code, with the coverage settings this package ships."""

import os
import re
import subprocess
import tempfile
import tomllib
from pathlib import Path
from typing import Any

_PYTEST_NO_TESTS_COLLECTED = 5
_PYTEST = ("-o", "python_files=*_test.py")
_TEST_WORDS = frozenset({"mock", "mocks", "test", "tests", "testing", "fixture", "fixtures"})


def _is_under(path: str, entry: str) -> bool:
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
    if any(_is_under(path, stated) for stated in product_code):
        return False
    if any(_is_under(path, stated) for stated in test_code):
        return True
    words = re.split(r"[/._-]", re.sub(r"(?<=[a-z])(?=[A-Z])", "/", path))
    return path.rsplit("/", 1)[-1] == "conftest.py" or not _TEST_WORDS.isdisjoint(word.lower() for word in words)


def stated_product_code(config: dict[str, Any], tracked: list[str]) -> tuple[str, ...]:
    """Read the paths a repository states as product code, each a file or a directory by whole path segments.

    Args:
        config: The parsed `wise-ci.toml`.
        tracked: The tracked `.py` paths.

    Returns:
        The `[tests] product-code` entries.

    Raises:
        ValueError: The value is not a list of strings, or an entry matches no tracked path.
    """
    entries = config.get("tests", {}).get("product-code", [])
    if not isinstance(entries, list) or not all(isinstance(entry, str) for entry in entries):
        raise ValueError("[tests] product-code in wise-ci.toml is not a list of strings")
    for entry in entries:
        if not any(_is_under(name, entry) for name in tracked):
            raise ValueError(f"[tests] product-code entry {entry!r} in wise-ci.toml matches no tracked .py file")
    return tuple(entries)


def stated_test_code(config: dict[str, Any], tracked: list[str], product_code: tuple[str, ...]) -> tuple[str, ...]:
    """Read the paths a repository states as test code though no word of the path says so, each a file or a directory.

    Args:
        config: The parsed `wise-ci.toml`.
        tracked: The tracked `.py` paths.
        product_code: The `[tests] product-code` entries.

    Returns:
        The `[tests] test-code` entries.

    Raises:
        ValueError: The value is not a list of strings, an entry matches no tracked path, or a tracked path lies
            under an entry of this list and of `product-code`.
    """
    entries = config.get("tests", {}).get("test-code", [])
    if not isinstance(entries, list) or not all(isinstance(entry, str) for entry in entries):
        raise ValueError("[tests] test-code in wise-ci.toml is not a list of strings")
    for entry in entries:
        if not any(_is_under(name, entry) for name in tracked):
            raise ValueError(f"[tests] test-code entry {entry!r} in wise-ci.toml matches no tracked .py file")
    for name in tracked:
        if any(_is_under(name, entry) for entry in entries) and any(_is_under(name, entry) for entry in product_code):
            raise ValueError(f"{name} is stated under both [tests] test-code and [tests] product-code in wise-ci.toml")
    return tuple(entries)


def stated_system_tests(config: dict[str, Any], tracked: list[str]) -> tuple[str, ...]:
    """Read the locations a repository states as holding its system tests, each a file or a directory.

    Args:
        config: The parsed `wise-ci.toml`.
        tracked: The tracked `.py` paths.

    Returns:
        The `[tests] system` entries; an absent key and `[]` state none.

    Raises:
        ValueError: The value is not a list of strings, or an entry matches no tracked path.
    """
    entries = config.get("tests", {}).get("system", [])
    if not isinstance(entries, list) or not all(isinstance(entry, str) for entry in entries):
        raise ValueError("[tests] system in wise-ci.toml is not a list of strings")
    for entry in entries:
        if not any(_is_under(name, entry) for name in tracked):
            raise ValueError(f"[tests] system entry {entry!r} in wise-ci.toml matches no tracked .py file")
    return tuple(entries)


def main(rcfile: str) -> int:
    """Run the tests under coverage and report the product code, which is every tracked `.py` file not test code.

    The system tests the repository states run apart, unmeasured, after the measured run.

    Args:
        rcfile: The shipped coverage settings.

    Returns:
        0 when the tests pass and the report meets its threshold, else 1. With no product file the report is not made,
        and pytest collecting no test is not a failure.

    Raises:
        ValueError: `wise-ci.toml` states product code, test code or system tests that are malformed, match no
            tracked `.py` file, or put one file in both the product-code and test-code lists.
    """
    listing = subprocess.run(["git", "ls-files", "-z", "--", "*.py"], capture_output=True, text=True, check=True)
    tracked = [name for name in listing.stdout.split("\0") if name]
    config = Path("wise-ci.toml")
    parsed = tomllib.loads(config.read_text()) if config.is_file() else {}
    stated = stated_product_code(parsed, tracked)
    system = stated_system_tests(parsed, tracked)
    ignored = [f"--ignore={path}" for path in system]
    tests = stated_test_code(parsed, tracked, stated)
    product = [name for name in tracked if not is_test_code(name, stated, tests)]
    coverage = ["uv", "run", "--locked", "coverage"]
    with tempfile.TemporaryDirectory() as data:
        env = {**os.environ, "COVERAGE_FILE": f"{data}/data"}
        run = [*coverage, "run", f"--rcfile={rcfile}", "--source=.", "-m", "pytest", *_PYTEST, *ignored]
        codes = [subprocess.run(run, env=env).returncode]
        if product:
            combine = [*coverage, "combine", f"--rcfile={rcfile}"]
            include = f"--include={','.join(product)}"
            report = [*coverage, "report", f"--rcfile={rcfile}", "--show-missing", "--skip-covered", include]
            codes += [subprocess.run(command, env=env).returncode for command in (combine, report)]
        elif codes == [_PYTEST_NO_TESTS_COLLECTED]:
            codes = [0]
    unmeasured = [["uv", "run", "--locked", "python", "-m", "pytest", *_PYTEST, *system]] if system else []
    codes += [subprocess.run(command).returncode for command in unmeasured]
    return int(any(codes))
