"""Runs the repository's `.bats` tests and judges that none fails and none is skipped.

The parts run in the order `locations`, `tests`, `skips`, each under a `shell_tests: <name>` header, and `locations`
stops the check when the repository's statement is unusable. Bats runs once from the root over the tracked `.bats`
files outside `[tests] system`, under the environment of `_mise`. The contract is README.md.
"""

import os
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path

from wise_ci import _config, _coverage, _junit, _mise
from wise_ci._junit import Case
from wise_ci._runner import Verdict
from wise_ci.shell.file_set import file_set

NAME = __name__.split(".")[1]
NOTHING = f"{NAME}: no shell tests — no tracked .bats file outside [tests] system."
SUFFIX = ".bats"
SEPARATOR = "::"


def status(code: int, cases: tuple[Case, ...] | None) -> Verdict:
    """Print the `tests` part's lines for bats' exit status and its report's cases.

    Args:
        code: Bats' exit status.
        cases: The report's cases, or None when it could not be read.

    Returns:
        NOT_JUDGED when the report could not be read, or when the exit status is not 0 and no case failed; FAILED when
        a case failed or errored; else PASSED.
    """
    if cases is None:
        if code != 0:
            print(f"not judged: bats exited {code}", flush=True)
        print(_junit.NOT_READ, flush=True)
        return Verdict.NOT_JUDGED
    broken = [case for case in cases if case.outcome in ("failed", "error")]
    for case in broken:
        print(f"{case.name}: {case.outcome}", flush=True)
    if broken:
        return Verdict.FAILED
    if code != 0:
        print(f"not judged: bats exited {code}", flush=True)
        return Verdict.NOT_JUDGED
    return Verdict.PASSED


def _skips(cases: tuple[Case, ...] | None) -> Verdict:
    """Print each skipped case of the run's report.

    Args:
        cases: The report's cases, or None when it could not be read.

    Returns:
        FAILED when a case was skipped, else PASSED; a report that could not be read judged nothing here.
    """
    skipped = [case.name for case in cases or () if case.outcome == "skipped"]
    for name in skipped:
        print(f"{name}: skipped", flush=True)
    return Verdict.FAILED if skipped else Verdict.PASSED


def _named(root: Path, first: str, case: Case) -> Case:
    """Name a case by its file's repository-relative path.

    Bats writes a file's `classname` relative to its first file's directory, and absolute when the file lies outside it.

    Args:
        root: The repository's root.
        first: The first file bats was given, repository-relative.
        case: The case as the report names it.

    Returns:
        The case with `<path>::<test>` as its name, the classname as given when its file lies outside the root.
    """
    classname, separator, test = case.name.partition(SEPARATOR)
    if not separator:
        return case
    resolved = root.resolve()
    path = Path(os.path.normpath(resolved / Path(first).parent / classname))
    shown = path.relative_to(resolved).as_posix() if path.is_relative_to(resolved) else classname
    return case._replace(name=f"{shown}{SEPARATOR}{test}")


def _part(name: str) -> None:
    """Print a part's header.

    Args:
        name: The part's name.
    """
    print(f"{NAME}: {name}", flush=True)


def _run(bats: Path, files: Sequence[str], report: Path) -> int:
    """Run bats over the files from the working directory.

    Args:
        bats: The pinned bats.
        files: The tracked `.bats` files, repository-relative.
        report: The directory bats writes its JUnit report into.

    Returns:
        Bats' exit status.
    """
    return subprocess.run(
        [str(bats), "--report-formatter", "junit", "--output", str(report), *files],
        env=_mise.environment(),
        stderr=subprocess.STDOUT,
        check=False,
    ).returncode


def main() -> Verdict:
    """Run the repository's `.bats` tests, each part under its own header.

    Returns:
        NOTHING_TO_JUDGE for a repository with no tracked `.bats` file outside the stated locations, NOT_JUDGED if a
        part could not judge, FAILED if a part failed, else PASSED.
    """
    root = Path.cwd()
    tracked = [path for path in file_set(root) if path.endswith(SUFFIX)]
    if not tracked:
        print(NOTHING, flush=True)
        return Verdict.NOTHING_TO_JUDGE
    config = _config.load(root, NAME)
    stated = () if config is None or config.system is None else config.system
    system = _coverage.locations(root, stated)
    problems = (*system.failed, *system.not_judged)
    if problems:
        _part("locations")
        for line in problems:
            print(line, flush=True)
        return Verdict.NOT_JUDGED if system.not_judged else Verdict.FAILED
    files = [path for path in tracked if path not in system.files]
    if not files:
        print(NOTHING, flush=True)
        return Verdict.NOTHING_TO_JUDGE
    bats = _mise.executable(NAME, tool="aqua:bats-core/bats-core", binary="bats")
    _part("locations")
    with tempfile.TemporaryDirectory() as work:
        _part("tests")
        code = _run(bats, files, Path(work))
        read = _junit.read(Path(work) / "report.xml")
        cases = None if read is None else tuple(_named(root, files[0], case) for case in read)
        verdicts = [status(code, cases)]
        _part("skips")
        verdicts.append(_skips(cases))
    if Verdict.NOT_JUDGED in verdicts:
        return Verdict.NOT_JUDGED
    return Verdict.FAILED if Verdict.FAILED in verdicts else Verdict.PASSED
