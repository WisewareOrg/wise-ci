"""Runs the repository's own tests measured and judges that they reach all of its product code.

The parts run in the order `locations`, `tests`, `skips`, `system tier`, `reach`, each under a `python_coverage:
<name>` header, and `locations` stops the check when the repository's statement is unusable. The contract is
README.md. The verdict is not judged if any part could not judge, else failed if any part failed.
"""

import os
import subprocess
import sys
import tempfile
from collections.abc import Collection
from pathlib import Path

from coverage import CoverageData

from wise_ci import _config, _coverage, _junit
from wise_ci._runner import Verdict
from wise_ci.python.file_set import TEST_NAMES, file_set
from wise_ci.python_coverage import ledger

NAME = __name__.split(".")[1]
SETTINGS = Path(__file__).with_name("settings.toml")
RUN_NOT_REACHED = "not read: the run did not reach its tests"
LEDGER_DID_NOT_RUN = "not judged: the removal ledger did not run"
STUB_SUFFIX = ".pyi"
_REMOVED_VARIABLES = ("PYTEST_ADDOPTS", "GITHUB_TOKEN")
_REMOVED_PREFIXES = ("COVERAGE_", "COV_CORE_")


def _environment(data_file: Path) -> dict[str, str]:
    """Build the environment of the measured run and of the coverage commands that read its data.

    Args:
        data_file: Where the run's coverage data is written.

    Returns:
        The runner's environment without `PYTEST_ADDOPTS`, `GITHUB_TOKEN` and every `COVERAGE_*` and `COV_CORE_*`
        variable, with `COVERAGE_FILE` set to `data_file` and no bytecode written.
    """
    kept = {
        name: value
        for name, value in os.environ.items()
        if name not in _REMOVED_VARIABLES and not name.startswith(_REMOVED_PREFIXES)
    }
    return {**kept, "COVERAGE_FILE": str(data_file), "PYTHONDONTWRITEBYTECODE": "1"}


def _coverage_command(command: str, *arguments: str) -> list[str]:
    """Build a `coverage` command that reads the shipped settings.

    Args:
        command: The `coverage` command.
        *arguments: Its arguments.

    Returns:
        The argv.
    """
    return [sys.executable, "-m", "coverage", command, f"--rcfile={SETTINGS}", *arguments]


def _skips(report: Path) -> Verdict:
    """Print each skipped case of the run's report.

    Args:
        report: The report the run wrote.

    Returns:
        NOT_JUDGED when the report cannot be read or the ledger did not run, FAILED when a case was skipped, else
        PASSED.
    """
    cases = _junit.read(report)
    if cases is None:
        print(_junit.NOT_READ, flush=True)
        return Verdict.NOT_JUDGED
    if _junit.property(report, ledger.PROPERTY) != "ran":
        print(LEDGER_DID_NOT_RUN, flush=True)
        return Verdict.NOT_JUDGED
    skipped = [case.name for case in cases if case.outcome == "skipped"]
    for name in skipped:
        print(f"{name}: skipped", flush=True)
    return Verdict.FAILED if skipped else Verdict.PASSED


def _system_tier(root: Path, data_file: Path, system: Collection[str]) -> Verdict:
    """Print each file of the system tier that executed a line in the measured run.

    Args:
        root: The repository's root.
        data_file: The run's coverage data, combined.
        system: The files of the system tier.

    Returns:
        FAILED when a file of the tier ran, else PASSED.
    """
    data = CoverageData(basename=str(data_file))
    data.read()
    ran = sorted(
        path
        for measured in data.measured_files()
        if data.lines(measured) and (path := os.path.relpath(measured, root)) in system
    )
    for path in ran:
        print(_coverage.describe(_coverage.Unreached(path, "system", "")), flush=True)
    return Verdict.FAILED if ran else Verdict.PASSED


def reach(population: Collection[str], data_file: Path) -> Verdict:
    """Print coverage.py's own report over the population.

    Args:
        population: The product files, repository-relative.
        data_file: The run's coverage data, combined.

    Returns:
        PASSED when the report meets `fail_under`, FAILED when it does not, else NOT_JUDGED.
    """
    command = _coverage_command("report", f"--data-file={data_file}", *sorted(population))
    status = subprocess.run(command, env=_environment(data_file), stderr=subprocess.STDOUT, check=False).returncode
    if status == 0:
        return Verdict.PASSED
    if status == 2:
        return Verdict.FAILED
    print(f"not judged: coverage exited {status}", flush=True)
    return Verdict.NOT_JUDGED


def _population(files: Collection[str], system: Collection[str], product: Collection[str]) -> list[str]:
    """Pick the product code out of the tracked Python files.

    Args:
        files: The tracked Python files.
        system: The files of the system tier.
        product: The files under the repository's stated product locations.

    Returns:
        The files that are not stubs, not in the system tier and not test code.
    """
    candidates = [path for path in files if not path.endswith(STUB_SUFFIX) and path not in system]
    test_code = _coverage.test_code(candidates, TEST_NAMES, product)
    return [path for path in candidates if path not in test_code]


def _part(name: str) -> None:
    """Print a part's header.

    Args:
        name: The part's name.
    """
    print(f"{NAME}: {name}", flush=True)


def main() -> Verdict:
    """Run the repository's tests measured, each part under its own header.

    Returns:
        NOTHING_TO_JUDGE for a repository with no tracked Python, NOT_JUDGED if a part could not judge, FAILED if a
        part failed, else PASSED.
    """
    root = Path.cwd()
    files = file_set(root)
    if not files:
        return Verdict.NOTHING_TO_JUDGE
    config = _config.load(root, NAME)
    _part("locations")
    if config is None or config.system is None:
        print(_config.NO_SYSTEM, flush=True)
        return Verdict.NOT_JUDGED
    system = _coverage.locations(root, config.system)
    product = _coverage.locations(root, config.product_code)
    for line in (*system.failed, *product.failed, *system.not_judged, *product.not_judged):
        print(line, flush=True)
    if system.not_judged or product.not_judged:
        return Verdict.NOT_JUDGED
    if system.failed or product.failed:
        return Verdict.FAILED
    population = _population(files, system.files, product.files)
    if not population:
        print(f"{NAME}: no product Python — every tracked Python file is test code, a stub or under [tests] system.")
        return Verdict.NOTHING_TO_JUDGE
    verdicts: list[Verdict] = []
    with tempfile.TemporaryDirectory() as work:
        data_file = Path(work) / "data"
        report = Path(work) / "junit.xml"
        command = [
            sys.executable,
            "-m",
            "coverage",
            "run",
            f"--rcfile={SETTINGS}",
            "-m",
            "pytest",
            "-o",
            "python_files=*_test.py",
            "-o",
            "addopts=",
            *(f"--ignore={entry}" for entry in config.system),
            "--strict-markers",
            "--strict-config",
            "--runxfail",
            f"--junitxml={report}",
            "-p",
            "no:cacheprovider",
            "-p",
            ledger.__name__,
        ]
        _part("tests")
        status = subprocess.run(command, env=_environment(data_file), stderr=subprocess.STDOUT, check=False).returncode
        if 1 <= status <= 5:
            print(f"pytest exited {status}", flush=True)
            verdicts.append(Verdict.FAILED)
        elif status != 0:
            print(f"not judged: pytest exited {status}", flush=True)
            verdicts.append(Verdict.NOT_JUDGED)
        _part("skips")
        if status in (0, 1):
            verdicts.append(_skips(report))
        else:
            print(RUN_NOT_REACHED, flush=True)
        combined = subprocess.run(
            _coverage_command("combine", f"--data-file={data_file}"),
            env=_environment(data_file),
            capture_output=True,
            check=False,
        )
        _part("system tier")
        if combined.returncode != 0:
            print(f"not judged: coverage combine exited {combined.returncode}", flush=True)
            return Verdict.NOT_JUDGED
        verdicts.append(_system_tier(root, data_file, system.files))
        _part("reach")
        verdicts.append(reach(population, data_file))
    if Verdict.NOT_JUDGED in verdicts:
        return Verdict.NOT_JUDGED
    return Verdict.FAILED if Verdict.FAILED in verdicts else Verdict.PASSED
