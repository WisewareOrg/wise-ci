"""Measures a TypeScript project's Vitest and Playwright tests as one figure over its product code."""

import os
import re
import subprocess
import tempfile
import tomllib
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from wise_ci import _steps
from wise_ci._test_code import is_test_code, is_under, stated_product_code, stated_system_tests, stated_test_code

GLOBS = ("*.ts", "*.mts", "*.cts", "*.svelte")
_REPORTER = Path(__file__).with_name("coverage-reporter.mjs")
_SPEC = re.compile(r"\.spec\.[mc]?ts$")
# Not shipped, so not product code: a declaration file (TS-11), a configuration file (TS-1) and a `*.spec.*` test (TS-8).
_NOT_PRODUCT = re.compile(r"\.(d|config|spec)\.[mc]?ts$")
_COVERAGE = (
    "--reporter=default",
    f"--reporter={_REPORTER}",
    "--coverage.enabled",
    "--coverage.provider=istanbul",
    "--coverage.reporter=text",
    "--coverage.exclude=",
    "--coverage.excludeAfterRemap",
    "--coverage.thresholds.perFile",
    "--coverage.thresholds.lines=100",
    "--coverage.thresholds.branches=100",
)


def is_product(path: str, product_code: tuple[str, ...], test_code: tuple[str, ...]) -> bool:
    """Say whether a tracked path is product code, which is counted whether a test loads it or not.

    Args:
        path: The tracked path from the repository root.
        product_code: The `[tests] product-code` entries.
        test_code: The `[tests] test-code` entries.

    Returns:
        True for a path under an entry of `product_code`, whatever its name. Otherwise False for test code by LANG-17, a
        declaration file, a `*.config.*` file and a `*.spec.*` file.
    """
    if any(is_under(path, entry) for entry in product_code):
        return True
    return not (_NOT_PRODUCT.search(path) or is_test_code(path, (), test_code))


class _Repository(NamedTuple):
    """The tracked files of the repository, each a path from its root, by what the coverage step does with them.

    Attributes:
        root: The repository root.
        tracked: Every tracked file.
        system: The files under a `[tests] system` location.
        product: The files of the check's language that are counted.
        specs: The Playwright tests that are measured.
    """

    root: Path
    tracked: list[str]
    system: list[str]
    product: list[str]
    specs: list[str]


def _repository() -> _Repository:
    """Read the repository holding the working directory, and the `wise-ci.toml` at its root.

    Returns:
        The repository.
    """
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True)
    root = Path(top.stdout.removesuffix("\n"))
    listing = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, text=True, check=True)
    tracked = [name for name in listing.stdout.split("\0") if name]
    config = root / "wise-ci.toml"
    parsed = tomllib.loads(config.read_text()) if config.is_file() else {}
    product_code = stated_product_code(parsed, tracked)
    test_code = stated_test_code(parsed, tracked, product_code)
    locations = stated_system_tests(parsed, tracked)
    system = [name for name in tracked if any(is_under(name, entry) for entry in locations)]
    measured = [name for name in tracked if name not in set(system) and any(fnmatch(name, glob) for glob in GLOBS)]
    product = [name for name in measured if is_product(name, product_code, test_code)]
    specs = [name for name in measured if _SPEC.search(name) and name not in set(product)]
    return _Repository(root, tracked, system, product, specs)


def _homes(tracked: list[str], *globs: str) -> set[PurePosixPath]:
    """List the directories tracking a file by its name.

    Args:
        tracked: The tracked paths.
        *globs: The patterns, any of which the file's name matches.

    Returns:
        The directories.
    """
    paths = [PurePosixPath(name) for name in tracked]
    return {path.parent for path in paths if any(fnmatch(path.name, glob) for glob in globs)}


def unrun_specs() -> list[str]:
    """List the Playwright tests that no coverage step runs.

    Returns:
        The tracked `*.spec.*` files outside the stated system locations with no directory at or above them that
        tracks both a Playwright configuration and a Vitest or Vite one.
    """
    repository = _repository()
    vitest = _homes(repository.tracked, "vitest.config.*", "vite.config.*")
    homes = vitest & _homes(repository.tracked, "playwright.config.*")
    return [spec for spec in repository.specs if not homes & set(PurePosixPath(spec).parents)]


def _globs(names: list[str], directory: PurePosixPath) -> list[str]:
    """Write the files under a directory as globs from it that match those files alone.

    Args:
        names: The paths from the repository root.
        directory: The directory from the repository root.

    Returns:
        The path of each file under the directory, its glob characters escaped.
    """
    below = [PurePosixPath(name) for name in names if PurePosixPath(name).is_relative_to(directory)]
    return [re.sub(r"([\\*?\[\](){}!+@|])", r"\\\1", str(path.relative_to(directory))) for path in below]


def main() -> int:
    """Run the Playwright and then the Vitest tests of the working directory, and judge what they reach together.

    The directory tracks a Vitest or Vite configuration. Its Playwright tests run when it tracks a Playwright
    configuration too, and leave their coverage in a folder `coverage-reporter.mjs` hands to Vitest.

    Returns:
        0 when every test passes and every line and branch of the product code under the directory is reached, else 1.
        Also 0, with no test run, when `vitest`, or a `playwright` the directory needs, is not installed: the check's
        own steps report that as not judged.
    """
    repository = _repository()
    here = Path.cwd().resolve()
    directory = PurePosixPath(here.relative_to(repository.root.resolve()))
    configured = directory in _homes(repository.tracked, "playwright.config.*")
    specs = [repository.root.resolve() / name for name in repository.specs if configured]
    # Playwright reads a file's name as a pattern, matched anywhere in the full path.
    patterns = [f"^{re.escape(str(spec))}$" for spec in specs if spec.is_relative_to(here)]
    search = (repository.root, here, os.environ["PATH"])
    vitest = _steps.resolved("node_modules/.bin/vitest", *search)
    playwright = _steps.resolved("node_modules/.bin/playwright", *search)
    if vitest is None or (patterns and playwright is None):
        return 0
    counted = _globs(repository.product, directory)
    coverage = [*_COVERAGE, *(f"--coverage.include={glob}" for glob in counted)]
    excluded = [f"--exclude={glob}" for glob in _globs(repository.system, directory)]
    env = {name: value for name, value in os.environ.items() if name not in ("VITE_COVERAGE", "ISTANBUL_TEMP_DIR")}
    codes: list[int] = []
    with tempfile.TemporaryDirectory() as folder:
        if patterns and playwright:
            collecting = {**env, "VITE_COVERAGE": "true", "ISTANBUL_TEMP_DIR": folder}
            codes.append(subprocess.run([playwright, "test", "--forbid-only", *patterns], env=collecting).returncode)
            env["ISTANBUL_TEMP_DIR"] = folder
        # With no file to count, Vitest would judge whatever its tests load.
        measure = coverage if counted else ["--coverage.enabled=false"]
        codes.append(subprocess.run([vitest, "run", "--passWithNoTests", *excluded, *measure], env=env).returncode)
    return int(any(codes))
