"""Finds the checks under a package, runs each in its own process and reports their verdicts."""

import argparse
import importlib
import json
import os
import signal
import subprocess
import sys
import tomllib
from collections.abc import Callable, Collection, Mapping, Sequence
from enum import IntEnum
from pathlib import Path
from typing import NamedTuple

from wise_ci import _toml

PACKAGE = "wise_ci"
_PROG = "wise-ci"


class Verdict(IntEnum):
    """What a check's `main` returns; the runner reads it as the child's exit status.

    Attributes:
        PASSED: The check judged and found nothing wrong.
        FAILED: The check judged and found a defect.
        NOT_JUDGED: The check could not judge.
        NOTHING_TO_JUDGE: The check had nothing to judge.
    """

    PASSED = 10
    FAILED = 11
    NOT_JUDGED = 12
    NOTHING_TO_JUDGE = 13


class Check(NamedTuple):
    """A valid check found under the package.

    Attributes:
        name: The check's directory name.
        path: The check's directory.
        github_api: Whether the check declares `GITHUB_API`.
        codeql: The check's `CODEQL` mapping, or None when undeclared.
        file_set: The check's `file_set`, or None when `CODEQL` is undeclared.
        codeql_build_key: The `wise-ci.toml` key the check's `CODEQL_BUILD` names, which holds the command its CodeQL
            leg is built with, or None when undeclared.
    """

    name: str
    path: Path
    github_api: bool
    codeql: Mapping[str, str] | None
    file_set: Callable[[], Collection[object]] | None
    codeql_build_key: str | None = None


class Reported(NamedTuple):
    """An entry that breaks the check rule.

    Attributes:
        name: The entry's name.
        reason: The text the verdict words wrap.
    """

    name: str
    reason: str


class Discovery(NamedTuple):
    """Everything found under a package, each tuple in name order.

    Attributes:
        checks: The valid checks.
        reported: The entries that are not valid checks.
    """

    checks: tuple[Check, ...]
    reported: tuple[Reported, ...]


def _first_line(text: str) -> str:
    """Return the first line of a text, empty when it has none.

    Args:
        text: The text.

    Returns:
        Its first line.
    """
    lines = text.splitlines()
    return lines[0] if lines else ""


def _inspect(package: str, entry: Path) -> Check | Reported:
    """Apply the check rule to one entry of the package's directory.

    Args:
        package: The importable package holding the entry.
        entry: The entry's path.

    Returns:
        The check, or the entry with the first reason it is not one.
    """
    name = entry.name
    if not entry.is_dir():
        return Reported(name, "not a check directory")
    for required in ("__init__.py", "check.py", "README.md"):
        if not (entry / required).is_file():
            return Reported(name, f"no {required}")
    try:
        module = importlib.import_module(f"{package}.{name}.check")
    except (Exception, SystemExit) as error:
        message = _first_line(str(error))
        return Reported(name, f"check.py raised {type(error).__name__}" + (f": {message}" if message else ""))
    if not callable(getattr(module, "main", None)):
        return Reported(name, "check.py has no callable main")
    github_api = getattr(module, "GITHUB_API", False)
    if not isinstance(github_api, bool):
        return Reported(name, "GITHUB_API is not a bool")
    codeql = getattr(module, "CODEQL", None)
    file_set = getattr(module, "file_set", None)
    if codeql is not None and not callable(file_set):
        return Reported(name, "CODEQL without a callable file_set")
    codeql_build = getattr(module, "CODEQL_BUILD", None)
    if codeql_build is not None and (codeql is None or not callable(getattr(module, "codeql_build", None))):
        return Reported(name, "CODEQL_BUILD without CODEQL and a callable codeql_build")
    return Check(name, entry, github_api, codeql, file_set if codeql is not None else None, codeql_build)


def discover(package: str) -> Discovery:
    """List the directory of a package and validate every entry that could be a check.

    Entries whose name starts with `_` or `.` are never checks and appear in neither tuple.

    Args:
        package: The importable package to walk.

    Returns:
        The checks and the reported entries, each in name order.
    """
    directory = Path(next(iter(importlib.import_module(package).__path__)))
    checks: list[Check] = []
    reported: list[Reported] = []
    for entry in sorted(directory.iterdir(), key=lambda path: path.name):
        if entry.name.startswith(("_", ".")):
            continue
        found = _inspect(package, entry)
        if isinstance(found, Check):
            checks.append(found)
        else:
            reported.append(found)
    return Discovery(tuple(checks), tuple(reported))


def child_argv(package: str, check: str) -> list[str]:
    """Build the command that runs one check in its own process.

    Args:
        package: The package holding the check.
        check: The check's name.

    Returns:
        The argument vector.
    """
    return [sys.executable, "-P", "-m", f"{PACKAGE}._runner", f"{package}.{check}"]


def words(status: int) -> str:
    """Map a child's exit status to its verdict words.

    Args:
        status: The child's exit status, negative for a signal.

    Returns:
        The words.
    """
    if status in iter(Verdict):
        return {
            Verdict.PASSED: "passed",
            Verdict.FAILED: "failed",
            Verdict.NOT_JUDGED: "not judged",
            Verdict.NOTHING_TO_JUDGE: "nothing to judge",
        }[Verdict(status)]
    if status < 0:
        return f"not judged (signal {signal.Signals(-status).name})"
    return f"not judged (exit {status})"


def _repository_root() -> Path:
    """Find the root of the repository the runner was started in.

    Returns:
        The root's path.
    """
    done = subprocess.run(["git", "rev-parse", "--show-toplevel"], check=True, stdout=subprocess.PIPE, text=True)
    return Path(done.stdout.strip())


def _is_ci() -> bool:
    """Say whether the run is a GitHub Actions run.

    Returns:
        True when `GITHUB_ACTIONS` is set and not empty.
    """
    return bool(os.environ.get("GITHUB_ACTIONS"))


def _child_env(github_api: bool) -> dict[str, str]:
    """Build a check's environment: the runner's, without the token unless the check reads the API.

    Args:
        github_api: Whether the check declares `GITHUB_API`.

    Returns:
        The environment.
    """
    return {k: v for k, v in os.environ.items() if github_api or k != "GITHUB_TOKEN"}


def _record(name: str, verdict: str, summary: Path | None, first: bool) -> None:
    """Print a check's verdict line and append its step-summary row.

    Args:
        name: The entry's name.
        verdict: The words.
        summary: The step-summary file, or None outside CI.
        first: Whether this is the first row of the run.
    """
    if _is_ci():
        print("::endgroup::")
    print(f"{_PROG}: {name}: {verdict}", flush=True)
    if summary is not None:
        with summary.open("a") as handle:
            if first:
                handle.write("| Check | Verdict |\n|---|---|\n")
            handle.write(f"| {name} | {verdict.replace('|', r'\|')} |\n")


def _parser() -> argparse.ArgumentParser:
    """Build the argument parser.

    Returns:
        The parser.
    """
    parser = argparse.ArgumentParser(prog=_PROG, description="Run the checks found under the package.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("checks", nargs="*", metavar="CHECK", help="run only the named checks")
    group.add_argument(
        "--codeql-matrix", action="store_true", help="print the CodeQL matrix as a `matrix=` line and run no check"
    )
    group.add_argument(
        "--codeql-build",
        metavar="LANGUAGE",
        help="run the build command the repository states for a CodeQL language and run no check",
    )
    return parser


def _marks_manual(check: Check, root: Path) -> bool:
    """Say whether a check's CodeQL leg is built `manual`: the repository states its build command.

    Args:
        check: The check.
        root: The repository's root.

    Returns:
        True when the check names a key and `wise-ci.toml` states strings there, or cannot be read: the build then
        fails, in that leg alone, saying why.
    """
    if check.codeql_build_key is None:
        return False
    try:
        return bool(_toml.stated(check.codeql_build_key, optional=True, root=root))
    except (KeyError, OSError, tomllib.TOMLDecodeError):
        return True


def _codeql_matrix(checks: Sequence[Check], root: Path) -> str:
    """Build the CodeQL matrix line: each declared language with files, then `actions`.

    A leg whose build command the repository states is marked `manual` (README.md § Writing a check).

    Args:
        checks: The valid checks, in discovery order.
        root: The repository's root.

    Returns:
        The line `matrix=<JSON>`.
    """
    include: list[dict[str, object]] = []
    for check in checks:
        if check.codeql is None or check.file_set is None or not check.file_set():
            continue
        leg: dict[str, object] = dict(check.codeql)
        if _marks_manual(check, root):
            leg["manual"] = True
        include.append(leg)
    include.append({"language": "actions", "build-mode": "none"})
    return f"matrix={json.dumps({'include': include})}"


def main(argv: Sequence[str] | None = None, *, package: str = PACKAGE) -> int:
    """Run the selected checks and print their verdicts.

    Args:
        argv: The arguments; `sys.argv[1:]` when None.
        package: The package to walk.

    Returns:
        0 when every selected check passed or had nothing to judge or was not run, else 1; under `--codeql-build`, the
        build command's status.
    """
    parser = _parser()
    args = parser.parse_args(argv)
    names = list(dict.fromkeys(args.checks))
    discovery = discover(package)
    checks = {check.name: check for check in discovery.checks}
    reported = {entry.name: entry for entry in discovery.reported}
    unknown = [name for name in names if name not in checks and name not in reported]
    if unknown:
        parser.error(f"not a check: {', '.join(unknown)}")
    if not checks and not reported:
        print(f"{_PROG}: no check found under {package}", file=sys.stderr)
        return 1

    root = _repository_root()
    if args.codeql_matrix:
        print(_codeql_matrix(discovery.checks, root))
        return 0
    if args.codeql_build is not None:
        built = [c for c in discovery.checks if c.codeql and c.codeql["language"] == args.codeql_build]
        if not built or not _marks_manual(built[0], root):
            parser.error(f"no build command stated for {args.codeql_build}")
        argv = [*child_argv(package, built[0].name), "--codeql-build"]
        return subprocess.run(argv, cwd=root, env=_child_env(built[0].github_api), check=False).returncode

    ci = _is_ci()
    summary_env = os.environ.get("GITHUB_STEP_SUMMARY")
    summary = Path(summary_env) if ci and summary_env else None
    rows: list[tuple[str, str]] = []
    for name in sorted(names or [*checks, *reported]):
        print(f"::group::{_PROG}: {name}" if ci else f"{_PROG}: {name}", flush=True)
        if name in reported:
            verdict = f"not judged ({reported[name].reason})"
        elif checks[name].github_api and not ci:
            verdict = "not judged (CI only)" if names else "not run (CI only)"
        else:
            done = subprocess.run(
                child_argv(package, name), cwd=root, env=_child_env(checks[name].github_api), check=False
            )
            verdict = words(done.returncode)
        _record(name, verdict, summary, first=not rows)
        rows.append((name, verdict))

    width = max(len(name) for name, _ in rows)
    print(f"\n{_PROG}: verdicts")
    for name, verdict in rows:
        print(f"{name:<{width}}  {verdict}")
    return 0 if all(v in ("passed", "nothing to judge", "not run (CI only)") for _, v in rows) else 1


if __name__ == "__main__":
    _check = importlib.import_module(f"{sys.argv[1]}.check")
    sys.exit(_check.codeql_build() if sys.argv[2:] == ["--codeql-build"] else _check.main())
