"""Measures a Python project's tests over its product code, with the coverage settings this package ships."""

import os
import subprocess
import tempfile
import tomllib
from pathlib import Path

from wise_ci._test_code import is_test_code, is_under, stated_product_code, stated_system_tests, stated_test_code

_PYTEST_NO_TESTS_COLLECTED = 5
_PYTEST = ("-o", "python_files=*_test.py")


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
            tracked file, or put one file in both the product-code and test-code lists.
    """
    listing = subprocess.run(["git", "ls-files", "-z"], capture_output=True, text=True, check=True)
    tracked = [name for name in listing.stdout.split("\0") if name]
    config = Path("wise-ci.toml")
    parsed = tomllib.loads(config.read_text()) if config.is_file() else {}
    stated = stated_product_code(parsed, tracked)
    python = [name for name in tracked if name.endswith(".py")]
    # A location that holds no `.py` file is another language's, and pytest would collect nothing in it and fail.
    system = [entry for entry in stated_system_tests(parsed, tracked) if any(is_under(name, entry) for name in python)]
    ignored = [f"--ignore={path}" for path in system]
    tests = stated_test_code(parsed, tracked, stated)
    product = [name for name in python if not is_test_code(name, stated, tests)]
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
