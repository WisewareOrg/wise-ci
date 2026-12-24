"""Measures a Python project's tests over its product code, with the coverage settings this package ships."""

import os
import re
import subprocess
import tempfile
import tomllib
from pathlib import Path

_TEST_WORDS = frozenset({"mock", "mocks", "test", "tests", "testing", "fixture", "fixtures"})


def is_test_code(path: str, product_code: tuple[str, ...] = ()) -> bool:
    """Say whether the standard's naming makes a tracked path test code.

    Args:
        path: The tracked path.
        product_code: The paths the repository states as product code, each a file or a directory.

    Returns:
        False for a path equal to, or under, one of `product_code`. Otherwise True for a `conftest.py`, or a path
        with a test word in it, the words split at `/`, `.`, `_` and `-` and before an upper-case letter that
        follows a lower-case one.
    """
    if any(path == stated or path.startswith(f"{stated.rstrip('/')}/") for stated in product_code):
        return False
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
    config = Path("wise-ci.toml")
    stated = (
        tuple(tomllib.loads(config.read_text()).get("tests", {}).get("product-code", ())) if config.is_file() else ()
    )
    product = [name for name in listing.stdout.split("\0") if name and not is_test_code(name, stated)]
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
