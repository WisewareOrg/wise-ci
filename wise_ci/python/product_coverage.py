"""Measures a Python project's tests over its product code, with the coverage settings this package ships."""

import os
import re
import subprocess
import tempfile

_TEST_WORDS = frozenset({"mock", "mocks", "test", "tests", "testing", "fixture", "fixtures"})


def is_test_code(path: str) -> bool:
    """Say whether the standard's naming makes a tracked path test code.

    Args:
        path: The tracked path.

    Returns:
        True for a `conftest.py`, or a path with a test word in it, the words split at `/`, `.`, `_` and `-` and
        before an upper-case letter that follows a lower-case one.
    """
    words = re.split(r"[/._-]", re.sub(r"(?<=[a-z])(?=[A-Z])", "/", path))
    return path.rsplit("/", 1)[-1] == "conftest.py" or not _TEST_WORDS.isdisjoint(word.lower() for word in words)


def main(rcfile: str) -> int:
    """Run the tests under coverage and report the product code, which is every tracked `.py` file not test code.

    Args:
        rcfile: The shipped coverage settings.

    Returns:
        0 when the tests pass and the report meets its threshold, else 1.
    """
    listing = subprocess.run(["git", "ls-files", "-z", "--", "*.py"], capture_output=True, text=True, check=True)
    product = [name for name in listing.stdout.split("\0") if name and not is_test_code(name)]
    coverage = ["uv", "run", "--locked", "coverage"]
    with tempfile.TemporaryDirectory() as data:
        env = {**os.environ, "COVERAGE_FILE": f"{data}/data"}
        commands = (
            [*coverage, "run", f"--rcfile={rcfile}", "--source=.", "-m", "pytest"],
            [*coverage, "combine", f"--rcfile={rcfile}"],
            [
                *coverage,
                "report",
                f"--rcfile={rcfile}",
                "--show-missing",
                "--skip-covered",
                f"--include={','.join(product)}",
            ],
        )
        codes = [subprocess.run(command, env=env).returncode for command in commands]
    return int(any(codes))
