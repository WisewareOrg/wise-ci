"""Runs each Go module's own tests measured and judges that they reach all of its product code.

The parts run in the order `locations`, `tests`, `skips`, `system tier`, `reach`, each under a `go_coverage: <name>`
header, and `locations` stops the check when the repository's statement is unusable. Each module is judged from its own
directory, and a part prints the lines of every module in turn. The contract is README.md. The verdict is not judged if
any part could not judge, else failed if any part failed.
"""

import json
import os
import posixpath
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from wise_ci import _config, _coverage
from wise_ci._runner import Verdict
from wise_ci.go import environment, modules
from wise_ci.go_coverage import report

NAME = __name__.split(".")[1]
_BUILD_SUFFIX = re.compile(r" \[[^\]]*\]$")
_SOURCES = ("GoFiles", "CgoFiles", "IgnoredGoFiles")


class Package(NamedTuple):
    """One package `go list` names.

    Attributes:
        path: Its import path.
        directory: Its directory, repository-relative.
        files: The profile's name of each source file to its repository-relative path.
        ignored: The repository-relative paths of its files built out by a constraint.
    """

    path: str
    directory: str
    files: Mapping[str, str]
    ignored: frozenset[str]


class Judged(NamedTuple):
    """What one module's run found, part by part.

    Attributes:
        tests: The lines of the `tests` part.
        skips: The lines of the `skips` part.
        system: The lines of the `system tier` part.
        reach: The lines of the `reach` part.
        verdicts: The verdicts the module's parts reached.
    """

    tests: list[str]
    skips: list[str]
    system: list[str]
    reach: list[str]
    verdicts: list[Verdict]


def _path(directory: str, name: str) -> str:
    """Name a file of a module.

    Args:
        directory: The module's directory, `.` for the root module.
        name: The file's name.

    Returns:
        The repository-relative path.
    """
    return name if directory == "." else f"{directory}/{name}"


def _run(directory: str, *command: str) -> subprocess.CompletedProcess[str]:
    """Run a Go command from a module's directory under the one Go environment.

    Args:
        directory: The module's directory, repository-relative.
        *command: The command and its arguments.

    Returns:
        The finished command, its standard output and standard error apart.
    """
    return subprocess.run(
        command,
        cwd=directory,
        env=environment.child_env(),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _not_judged(mod: str, tool: str, done: subprocess.CompletedProcess[str]) -> list[str]:
    """Word why a tool's run could not be judged.

    Args:
        mod: The module's `go.mod`.
        tool: The command as the line names it.
        done: The finished command.

    Returns:
        The not-judged line, then the tool's standard error.
    """
    return [f"not judged: {mod}: {tool} exited {done.returncode}", *done.stderr.splitlines()]


def _objects(text: str) -> list[dict[str, Any]]:
    """Read a stream of JSON objects, one or many to a line.

    Args:
        text: The stream.

    Returns:
        Each object, in order; text that is not an object is skipped.
    """
    decoder = json.JSONDecoder()
    found: list[dict[str, Any]] = []
    place = 0
    while place < len(text):
        if text[place].isspace():
            place += 1
            continue
        try:
            value, place = decoder.raw_decode(text, place)
        except ValueError:
            place = text.find("\n", place)
            if place < 0:
                break
            continue
        if isinstance(value, dict):
            found.append(value)
    return found


def _events(text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Read `go test -json`'s stream, one event to a line.

    Args:
        text: The stream.

    Returns:
        The events in order, and the lines that are no event.
    """
    events: list[dict[str, Any]] = []
    other: list[str] = []
    for line in text.splitlines():
        try:
            value = json.loads(line)
        except ValueError:
            value = None
        if isinstance(value, dict):
            events.append(value)
        else:
            other.append(line)
    return events, other


def _packages(root: Path, directory: str, text: str) -> tuple[Package, ...]:
    """Read `go list -json`'s packages.

    Args:
        root: The repository's root.
        directory: The module's directory, repository-relative.
        text: What `go list -json ./...` printed.

    Returns:
        The packages, in the order listed.
    """
    resolved = root.resolve()
    found: list[Package] = []
    for listed in _objects(text):
        where = os.path.relpath(listed["Dir"], resolved)
        files = {name: posixpath.normpath(_path(where, name)) for key in _SOURCES for name in listed.get(key) or ()}
        ignored = frozenset(posixpath.normpath(_path(where, name)) for name in listed.get("IgnoredGoFiles") or ())
        found.append(Package(listed["ImportPath"], posixpath.normpath(where), files, ignored))
    return tuple(found)


def _under(directory: str, system: Sequence[str]) -> bool:
    """Tell whether a directory is under a stated location.

    Args:
        directory: The directory, repository-relative.
        system: The stated locations.

    Returns:
        True when the directory is a location or inside one.
    """
    entries = (posixpath.normpath(entry) for entry in system)
    return any(directory == entry or directory.startswith(f"{entry}/") for entry in entries)


def _build(name: str) -> str:
    """Drop a test binary's suffix from a build's name.

    Args:
        name: An import path as `go test` names a build, `<path> [<path>.test]` for a test binary.

    Returns:
        The import path.
    """
    return _BUILD_SUFFIX.sub("", name)


def _outputs(events: Collection[Mapping[str, Any]]) -> list[str]:
    """Read the text of output events, as printed.

    Args:
        events: The events, in order.

    Returns:
        The text of each `output` and `build-output` event, split into lines.
    """
    return [
        line
        for event in events
        if event.get("Action") in ("output", "build-output")
        for line in event["Output"].splitlines()
    ]


def _stream(
    order: Sequence[str], events: Sequence[Mapping[str, Any]]
) -> tuple[list[str], list[str], dict[str, list[Mapping[str, Any]]]]:
    """Group the events of a run per package in the order of the list handed to `go test`.

    Args:
        order: The import paths, in the order listed.
        events: Every event, in stream order.

    Returns:
        The `tests` lines, the `skips` lines, and the events by package.
    """
    by_package: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    builds: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for event in events:
        if "Package" in event:
            by_package[event["Package"]].append(event)
        elif event.get("Action") == "build-output":
            builds[_build(event["ImportPath"])].append(event)
    tests: list[str] = []
    skips: list[str] = []
    announced: set[str] = set()
    for package in (*order, *(name for name in by_package if name not in order)):
        held = by_package.get(package, [])
        failed_test = any(event.get("Action") == "fail" and "Test" in event for event in held)
        for event in held:
            action, test = event.get("Action"), event.get("Test")
            if action == "skip" and test is not None:
                skips.append(f"{package}: {test}: skipped")
            elif action == "fail" and test is not None:
                tests.append(f"{package}: {test}: failed")
                tests.extend(_outputs([each for each in held if each.get("Test") == test]))
            elif action == "fail" and "FailedBuild" in event:
                build = _build(event["FailedBuild"])
                if build not in announced:
                    announced.add(build)
                    tests.append(f"{build}: build failed")
                    tests.extend(_outputs(builds[build]))
            elif action == "fail" and not failed_test:
                tests.append(f"{package}: failed")
                tests.extend(_outputs([each for each in held if "Test" not in each]))
    return tests, skips, by_package


def _judge(
    root: Path, module: modules.Module, system: _coverage.Locations, product: _coverage.Locations, stated: Sequence[str]
) -> Judged:
    """Run one module's tests measured and read what they reached.

    Args:
        root: The repository's root.
        module: The module.
        system: The files under the stated system locations.
        product: The files under the stated product-code locations.
        stated: The stated system locations.

    Returns:
        What the module's run found.
    """
    mod = _path(module.directory, "go.mod")
    listed = _run(module.directory, "go", "list", "-json", "./...")
    if listed.returncode != 0:
        return Judged(_not_judged(mod, "go list", listed), [], [], [], [Verdict.NOT_JUDGED])
    every = _packages(root, module.directory, listed.stdout)
    measured = [package for package in every if not _under(package.directory, stated)]
    if not measured:
        return Judged([], [], [], [], [Verdict.PASSED])
    with tempfile.TemporaryDirectory() as work:
        profile = Path(work) / "cover.out"
        done = _run(
            module.directory,
            "go",
            "test",
            "-race",
            "-covermode=atomic",
            "-coverpkg=./...",
            f"-coverprofile={profile}",
            "-json",
            *(package.path for package in measured),
        )
        events, other = _events(done.stdout)
        if done.returncode not in (0, 1) or not events:
            return Judged(_not_judged(mod, "go test", done), [], [], [], [Verdict.NOT_JUDGED])
        tests, skips, _ = _stream([package.path for package in measured], events)
        measured_run = report.read(profile)
    if done.returncode != 0 and not tests:
        return Judged([*_not_judged(mod, "go test", done), *other], skips, [], [], [Verdict.NOT_JUDGED])
    verdicts = [Verdict.FAILED if done.returncode == 1 else Verdict.PASSED, Verdict.FAILED if skips else Verdict.PASSED]
    names = {f"{package.path}/{name}": path for package in every for name, path in package.files.items()}
    reached = {names[key]: found for key, found in (measured_run or {}).items() if key in names}
    ignored = {path for package in measured for path in package.ignored}
    candidates = [path for path in module.files if path not in system.files]
    test_code = _coverage.test_code(candidates, modules.TEST_NAMES, product.files)
    product_files = [path for path in candidates if path not in test_code]
    population = [path for path in product_files if measured_run is None or path in reached or path in ignored]
    items = _coverage.unreached(reached, population, system.files)
    ran = [_coverage.describe(item) for item in items if item.kind == "system"]
    missed = [_coverage.describe(item) for item in items if item.kind != "system"]
    verdicts += [Verdict.FAILED if ran else Verdict.PASSED, Verdict.FAILED if missed else Verdict.PASSED]
    return Judged(tests, skips, ran, missed, verdicts)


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
    """Run every module's tests measured, each part under its own header.

    Returns:
        NOTHING_TO_JUDGE for a repository tracking no Go file and no `go.mod`, NOT_JUDGED when a module holds no Go
        file or a part could not judge, FAILED if a part failed, else PASSED.
    """
    root = Path.cwd()
    layout = modules.layout(root)
    if not layout.files and not layout.modules:
        return Verdict.NOTHING_TO_JUDGE
    empty = [module for module in layout.modules if not module.files]
    for module in empty:
        print(f"{NAME}: {_path(module.directory, 'go.mod')}: module holds no Go file", file=sys.stderr)
    if not layout.files:
        return Verdict.NOT_JUDGED
    config = _config.load(root, NAME)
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
    found = [_judge(root, module, system, product, config.system) for module in layout.modules if module.files]
    for name, lines in (
        ("tests", [line for each in found for line in each.tests]),
        ("skips", [line for each in found for line in each.skips]),
        ("system tier", [line for each in found for line in each.system]),
        ("reach", [line for each in found for line in each.reach]),
    ):
        _part(name, lines)
    verdicts = [verdict for each in found for verdict in each.verdicts]
    if empty or Verdict.NOT_JUDGED in verdicts:
        return Verdict.NOT_JUDGED
    return Verdict.FAILED if Verdict.FAILED in verdicts else Verdict.PASSED
