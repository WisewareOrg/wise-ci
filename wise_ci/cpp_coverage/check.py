"""Runs the repository's own C and C++ tests measured and judges that they reach all of its product code.

The parts run in the order `locations`, `tests`, `skips`, `system tier`, `reach`, each under a `cpp_coverage: <name>`
header, and `locations` stops the check when the repository's statement is unusable. The contract is README.md. The
verdict is not judged if any part could not judge, else failed if any part failed.
"""

import fnmatch
import os
import signal
import subprocess
import sys
import tempfile
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from wise_ci import _config, _coverage, _junit, _mise, _toolchain
from wise_ci._coverage import FileReach
from wise_ci._runner import Verdict
from wise_ci.cpp import deps, warnings
from wise_ci.cpp.check import NO_COMPILE_COMMANDS
from wise_ci.cpp.file_set import TEST_NAMES, file_set, headers, sources
from wise_ci.cpp_coverage import cppcheck, report, tools

NAME = __name__.split(".")[1]
NOT_READ = "not read: the measured run failed"
GCOVR_OPTIONS = ("--exclude-throw-branches", "--exclude-unreachable-branches")
HEADER_FLAGS = ("--coverage", "-O0", "-fkeep-inline-functions")
CPPCHECK_TEMPLATE = r"{file}\t{line}\t{id}\t{message}"
_REMOVED_VARIABLES = ("GITHUB_TOKEN",)


class Reach(NamedTuple):
    """What the counts the run left say.

    Attributes:
        system: The lines of the `system tier` part.
        reach: The lines of the `reach` part.
        verdicts: The verdicts of the two parts.
    """

    system: list[str]
    reach: list[str]
    verdicts: list[Verdict]


def _first_line(text: str) -> str:
    """Take the first line of a message.

    Args:
        text: The message.

    Returns:
        Its first line, or the empty text.
    """
    return text.splitlines()[0] if text else ""


def _delete(root: Path, junit: str) -> None:
    """Delete what an earlier run left: every untracked `.gcda` below the root, and the JUnit report.

    Args:
        root: The repository's root.
        junit: The `[cpp] junit` path.
    """
    listing = subprocess.run(
        ["git", "ls-files", "-z", "--others", "--", "*.gcda"], cwd=root, check=True, stdout=subprocess.PIPE
    ).stdout
    for name in listing.split(b"\0"):
        if name:
            (root / os.fsdecode(name)).unlink(missing_ok=True)
    (root / junit).unlink(missing_ok=True)


def _misnamed(root: Path, cases: Collection[_junit.Case], tracked: Mapping[Path, str]) -> list[str]:
    """Find the cases that name a tracked source not named with the test postfix.

    Args:
        root: The repository's root.
        cases: The cases of every report.
        tracked: Each tracked C and C++ file's resolved path and its repository-relative path.

    Returns:
        One line for each such file, once.
    """
    found: list[str] = []
    for case in cases:
        path = tracked.get((root / case.file).resolve()) if case.file else None
        if path is not None and not any(fnmatch.fnmatchcase(PurePosixPath(path).name, name) for name in TEST_NAMES):
            line = f"{path}: a test file not named *_test"
            if line not in found:
                found.append(line)
    return found


def _read(
    root: Path, config: _config.Config, tracked: Mapping[Path, str]
) -> tuple[list[str], list[str], list[Verdict], bool]:
    """Run the repository's measured command and read the reports it wrote.

    Args:
        root: The repository's root.
        config: The repository's `wise-ci.toml`, holding `[cpp] test` and `[cpp] junit`.
        tracked: Each tracked C and C++ file's resolved path and its repository-relative path.

    Returns:
        The lines of `tests` and of `skips`, their verdicts, and whether the command exited 0.
    """
    assert config.cpp_test is not None
    assert config.cpp_junit is not None
    _delete(root, config.cpp_junit)
    with tempfile.TemporaryDirectory() as scratch:
        reports = Path(scratch)
        env = {name: value for name, value in os.environ.items() if name not in _REMOVED_VARIABLES}
        env["GTEST_OUTPUT"] = f"xml:{reports}/"
        try:
            done = subprocess.run(
                list(config.cpp_test),
                cwd=root,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
        except OSError as error:
            line = f"failed: [cpp] test cannot start: {type(error).__name__}: {_first_line(str(error))}"
            return [line], [], [Verdict.FAILED], False
        text = done.stdout.splitlines()
        if done.returncode < 0:
            return (
                [*text, f"failed: [cpp] test ended by signal {signal.Signals(-done.returncode).name}"],
                [],
                [Verdict.FAILED],
                False,
            )
        if done.returncode != 0:
            return [*text, f"failed: [cpp] test exited {done.returncode}"], [], [Verdict.FAILED], False
        documents = [root / config.cpp_junit, *sorted(reports.glob("*.xml"))]
        read = [(path, _junit.read(path)) for path in documents]
    cases = [case for path, found in read if found is not None for case in found]
    if any(found is None for _, found in read):
        return [_junit.NOT_READ], [], [Verdict.NOT_JUDGED], True
    failed = [f"{case.name}: {case.outcome}" for case in cases if case.outcome in ("failed", "error")]
    tests = [*failed, *_misnamed(root, cases, tracked)]
    skips = [f"{case.name}: skipped" for case in cases if case.outcome == "skipped"]
    return (
        tests,
        skips,
        [Verdict.FAILED if tests else Verdict.PASSED, Verdict.FAILED if skips else Verdict.PASSED],
        True,
    )


def _gcovr(root: Path, gcov: Path, search: Path | None) -> tuple[dict[str, FileReach] | None, list[str]]:
    """Run gcovr over the counts the measured run left, or over a directory of objects.

    Args:
        root: The repository's root.
        gcov: The toolchain's gcov.
        search: The directory of objects to read, or None for the repository.

    Returns:
        The report, or None when gcovr did not write a readable one, and the lines saying why.
    """
    with tempfile.TemporaryDirectory() as scratch:
        output = Path(scratch) / "report.json"
        command = [
            str(Path(sys.executable).with_name("gcovr")),
            "--root",
            str(root),
            "--config",
            "/dev/null",
            *GCOVR_OPTIONS,
            "--gcov-executable",
            str(gcov),
            "--json",
            str(output),
            *([str(search)] if search is not None else []),
        ]
        done = subprocess.run(
            command,
            cwd=root,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        read = report.read(output) if done.returncode == 0 else None
    if done.returncode != 0:
        return None, [*done.stdout.splitlines(), f"not judged: gcovr exited {done.returncode}"]
    if read is None:
        return None, ["not judged: gcovr wrote no readable report"]
    return read, []


def _database_entries(root: Path, databases: Sequence[str]) -> tuple[list[warnings.Entry], list[str]]:
    """Read every compilation database.

    Args:
        root: The repository's root.
        databases: The `[cpp] compile-commands` paths.

    Returns:
        Every entry in database order, and a line for each database that could not be read.
    """
    found: list[warnings.Entry] = []
    lines: list[str] = []
    for database in databases:
        try:
            found += warnings.entries(root / database)
        except warnings.DatabaseError as error:
            lines.append(f"not judged: {database}: {error.cause}")
    return found, lines


def _toolchain_tools(entries: Sequence[warnings.Entry]) -> tuple[tools.Tools | None, list[str]]:
    """Find the toolchain tools of every compiler the databases name.

    Args:
        entries: Every entry of every database.

    Returns:
        The first compiler's tools, or None when a compiler's could not be found, and a line for each that could not.
    """
    compilers = list(dict.fromkeys(entry.arguments[0] for entry in entries if entry.arguments))
    found: list[tools.Tools] = []
    lines: list[str] = []
    for compiler in compilers:
        try:
            found.append(tools.find(compiler))
        except tools.ToolsError as error:
            lines.append(f"not judged: {error}")
    if lines or not found:
        return None, lines or ["not judged: no compile database entry names a compiler"]
    return found[0], []


def _coverage_units(
    root: Path, entries: Sequence[warnings.Entry], names: Collection[str], directories: frozenset[Path], scratch: Path
) -> list[str]:
    """Compile each header alone under coverage, so a function no unit includes or calls reads as unreached.

    Args:
        root: The repository's root.
        entries: Every entry whose file is tracked, in database order.
        names: The tracked headers that are product code.
        directories: The directories that hold a tracked file.
        scratch: The directory the objects and their notes are written to.

    Returns:
        A not-judged line for each header whose unit does not compile.
    """
    lines: list[str] = []
    if not entries:
        return lines
    for index, name in enumerate(sorted(names)):
        header = root / name
        host = deps.host(header, entries)
        stripped = warnings.Entry(
            host.directory, host.file, tuple(a for a in host.arguments if host.directory / a != host.file)
        )
        command = warnings.argv(
            stripped,
            scratch / f"unit{index}.o",
            scratch / f"unit{index}.sarif",
            scratch / f"unit{index}.d",
            directories,
            False,
        )
        try:
            done = subprocess.run(
                [*command, *HEADER_FLAGS, "-x", "c++", "-c", "-"],
                cwd=host.directory,
                input=f'#include "{header.resolve()}"\n',
                text=True,
                capture_output=True,
                check=False,
            )
        except OSError as error:
            lines.append(f"not judged: {name}: {error}")
            continue
        if done.returncode != 0:
            lines.append(f"not judged: {name}: does not compile alone")
    return lines


def _unused(root: Path, cppcheck_tool: Path, databases: Sequence[str]) -> tuple[list[cppcheck.Unused], list[str]]:
    """Find the functions cppcheck reports as unused in every database.

    Args:
        root: The repository's root.
        cppcheck_tool: The pinned cppcheck.
        databases: The `[cpp] compile-commands` paths.

    Returns:
        The functions every database's run reports, and a not-judged line for a run that wrote nothing and failed.
    """
    runs: list[tuple[cppcheck.Unused, ...]] = []
    for database in databases:
        done = subprocess.run(
            [
                str(cppcheck_tool),
                f"--project={root / database}",
                "--enable=unusedFunction",
                "--quiet",
                f"--template={CPPCHECK_TEMPLATE}",
            ],
            cwd=root,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        text = f"{done.stdout}\n{done.stderr}"
        if done.returncode != 0 and not text.strip():
            return [], [f"not judged: cppcheck exited {done.returncode}: {database}"]
        runs.append(cppcheck.unused(text))
    return list(cppcheck.common(runs)), []


def _judge_reach(
    root: Path,
    config: _config.Config,
    cppcheck_tool: Path,
    system: _coverage.Locations,
    product: _coverage.Locations,
) -> Reach:
    """Read the counts the measured run left against the product code.

    Args:
        root: The repository's root.
        config: The repository's `wise-ci.toml`.
        cppcheck_tool: The pinned cppcheck.
        system: The files of the system tier.
        product: The files under the repository's stated product locations.

    Returns:
        The lines of `system tier` and of `reach` and their verdicts.
    """
    if config.cpp_compile_commands is None:
        return Reach([], [NO_COMPILE_COMMANDS], [Verdict.NOT_JUDGED])
    entries, lines = _database_entries(root, config.cpp_compile_commands)
    chosen, problems = _toolchain_tools(entries)
    lines += problems
    if chosen is None or lines:
        return Reach([], lines, [Verdict.NOT_JUDGED])
    tracked = {(root / name).resolve(): name for name in file_set(root)}
    candidates = [name for name in file_set(root) if name not in system.files]
    test_code = _coverage.test_code(candidates, TEST_NAMES, product.files)
    product_files = {name for name in candidates if name not in test_code}
    tracked_entries = [entry for entry in entries if entry.file.resolve() in tracked]
    directories = frozenset((root / name).parent.resolve() for name in _toolchain.tracked(root))
    measured, lines = _gcovr(root, chosen.gcov, None)
    if measured is None:
        return Reach([], lines, [Verdict.NOT_JUDGED])
    header_names = [name for name in headers(root) if name in product_files]
    with tempfile.TemporaryDirectory() as scratch:
        unit_lines = _coverage_units(root, tracked_entries, header_names, directories, Path(scratch))
        unit, unit_problems = (
            _gcovr(root, chosen.gcov, Path(scratch)) if any(Path(scratch).glob("*.gcno")) else ({}, [])
        )
    merged: dict[str, FileReach] = {
        name: FileReach(
            {**(unit[name].lines if unit and name in unit else {}), **measured[name].lines}, measured[name].branches
        )
        if name in measured
        else (unit or {})[name]
        for name in {*measured, *(unit or {})}
    }
    population = [name for name in sources(root) if name in product_files]
    population += [name for name in header_names if name in merged]
    items = _coverage.unreached(merged, population, system.files)
    reach = [_coverage.describe(item) for item in items if item.kind != "system"]
    ran = [_coverage.describe(item) for item in items if item.kind == "system"]
    unused, unused_problems = _unused(root, cppcheck_tool, config.cpp_compile_commands)
    reach += [
        f"{tracked[path]}:{found.line}: {found.message}"
        for found in unused
        if (path := (root / found.file).resolve()) in tracked and tracked[path] in product_files
    ]
    not_judged = [*unit_lines, *unit_problems, *unused_problems]
    verdicts = [Verdict.FAILED if ran else Verdict.PASSED, Verdict.FAILED if reach else Verdict.PASSED]
    if not_judged:
        verdicts.append(Verdict.NOT_JUDGED)
    return Reach(ran, [*not_judged, *reach], verdicts)


def _part(name: str, lines: Collection[str]) -> None:
    """Print a part's header and its lines.

    Args:
        name: The part's name.
        lines: The lines.
    """
    print(f"{NAME}: {name}", flush=True)
    for line in lines:
        print(line, flush=True)


def main() -> Verdict:
    """Run the repository's measured command and judge what it reached, each part under its own header.

    Returns:
        NOTHING_TO_JUDGE for a repository tracking no C or C++ file, NOT_JUDGED when a part could not judge, FAILED if
        a part failed, else PASSED.
    """
    root = Path.cwd()
    config = _config.load(root, NAME)
    if not file_set(root):
        return Verdict.NOTHING_TO_JUDGE
    cppcheck_tool = _mise.executable(NAME, tool="conda:cppcheck", binary="cppcheck")
    print(f"{NAME}: locations", flush=True)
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
    missing = [
        f"not judged: wise-ci.toml has no [cpp] {key}"
        for key, value in (("test", config.cpp_test), ("junit", config.cpp_junit))
        if value is None
    ]
    if missing:
        _part("tests", missing)
        return Verdict.NOT_JUDGED
    tracked = {(root / name).resolve(): name for name in file_set(root)}
    tests, skips, verdicts, reached = _read(root, config, tracked)
    _part("tests", tests)
    if not reached:
        for name in ("skips", "system tier", "reach"):
            _part(name, [NOT_READ])
        return Verdict.FAILED
    found = _judge_reach(root, config, cppcheck_tool, system, product)
    _part("skips", skips)
    _part("system tier", found.system)
    _part("reach", found.reach)
    verdicts += found.verdicts
    if Verdict.NOT_JUDGED in verdicts:
        return Verdict.NOT_JUDGED
    return Verdict.FAILED if Verdict.FAILED in verdicts else Verdict.PASSED
