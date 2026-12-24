"""Finds the checks under a package, runs each in its own process and reports their verdicts."""

import argparse
import hashlib
import importlib
import json
import os
import signal
import subprocess
import sys
from collections.abc import Callable, Collection, Mapping, Sequence
from enum import IntEnum
from pathlib import Path
from typing import Any, NamedTuple

import yaml

from wise_ci import _config, _sarif
from wise_ci.go import environment as go_environment
from wise_ci.go import modules as go_modules

PACKAGE = "wise_ci"
_PROG = "wise-ci"
SARIF_DIRECTORY = "codeql-sarif"
CODEQL_CONFIG = "codeql-config.yml"
SARIF_STEMS = {"c-cpp": "cpp", "javascript-typescript": "javascript"}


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
        sarif_review: The check's `sarif_review` hook, or None when it defines none.
    """

    name: str
    path: Path
    github_api: bool
    codeql: Mapping[str, str] | None
    file_set: Callable[[Path], Collection[str]] | None
    sarif_review: Callable[[Path, Mapping[str, Any]], _sarif.Review] | None = None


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
    if codeql is None and (entry / CODEQL_CONFIG).is_file():
        return Reported(name, f"{CODEQL_CONFIG} without CODEQL")
    sarif_review = getattr(module, "sarif_review", None)
    if sarif_review is not None and not callable(sarif_review):
        return Reported(name, "sarif_review is not callable")
    if sarif_review is not None and codeql is None:
        return Reported(name, "sarif_review without CODEQL")
    return Check(name, entry, github_api, codeql, file_set if codeql is not None else None, sarif_review)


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


def _tracked_paths(root: Path) -> list[str]:
    """List the repository's tracked paths.

    Args:
        root: The repository's root.

    Returns:
        The paths, as git lists them.
    """
    done = subprocess.run(["git", "ls-files", "-z"], cwd=root, check=True, stdout=subprocess.PIPE)
    return [os.fsdecode(name) for name in done.stdout.split(b"\0") if name]


def _state(path: Path) -> str | None:
    """Read what a tracked path holds: its symlink target, its content's digest, or that it is not a file.

    Args:
        path: The path.

    Returns:
        None when the path is absent, else a string that differs whenever the content or target does.
    """
    if not os.path.lexists(path):
        return None
    if path.is_symlink():
        return f"link {os.readlink(path)}"
    if path.is_file():
        return f"file {hashlib.sha256(path.read_bytes()).hexdigest()}"
    return "not a file"


def _states(root: Path, names: Sequence[str]) -> dict[str, str | None]:
    """Read the state of each tracked path.

    Args:
        root: The repository's root.
        names: The tracked paths.

    Returns:
        Each path's state.
    """
    return {name: _state(root / name) for name in names}


def _run_prepare(root: Path, prepare: Sequence[str] | None) -> str:
    """Run the repository's prepare, its output going to the runner's.

    Args:
        root: The repository's root.
        prepare: The `[environment] prepare` argv, or None when absent.

    Returns:
        The file row's words.
    """
    if prepare is None:
        return "passed"
    names = _tracked_paths(root)
    before = _states(root, names)
    try:
        done = subprocess.run(list(prepare), cwd=root, env=_child_env(False), check=False)
    except OSError as error:
        return f"failed (cannot start: {type(error).__name__}: {_first_line(str(error))})"
    if done.returncode < 0:
        return f"failed (signal {signal.Signals(-done.returncode).name})"
    if done.returncode != 0:
        return f"failed (exit {done.returncode})"
    after = _states(root, names)
    changed = sorted(name for name in names if before[name] != after[name])
    if changed:
        return f"failed (the prepare changed tracked files: {', '.join(changed)})"
    return "passed"


def _run_file_row(root: Path, ci: bool, summary: Path | None) -> str | None:
    """Read the repository's `wise-ci.toml`, run its prepare and print the file's row.

    Args:
        root: The repository's root.
        ci: Whether the run is a GitHub Actions run.
        summary: The step-summary file, or None outside CI.

    Returns:
        The row's words, or None when no `wise-ci.toml` is tracked and so there is no row.
    """
    config: _config.Config | _config.ConfigError | None
    try:
        config = _config.read(root)
    except _config.ConfigError as error:
        config = error
    if config is None:
        return None
    print(f"::group::{_PROG}: {_config.FILE}" if ci else f"{_PROG}: {_config.FILE}", flush=True)
    verdict = (
        f"not judged ({config})" if isinstance(config, _config.ConfigError) else _run_prepare(root, config.prepare)
    )
    _record(_config.FILE, verdict, summary, first=True)
    return verdict


def _write_github_output(line: str) -> bool:
    """Append lines to the file `GITHUB_OUTPUT` names, when it names one.

    Args:
        line: The lines, without the newline that ends them.

    Returns:
        False when the file cannot be written.
    """
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return True
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"{line}\n")
    except OSError as error:
        print(f"{_PROG}: --codeql-matrix: cannot write GITHUB_OUTPUT {path}: {error.strerror}", file=sys.stderr)
        return False
    return True


def _codeql_sarif(checks: Sequence[Check], root: Path) -> int:
    """Edit each SARIF file of the CodeQL analysis job's directory.

    Untracked results are dropped, then the review of the check that owns the analysis is applied.

    Args:
        checks: The valid checks.
        root: The repository's root.

    Returns:
        0 when every file was edited, else 1.
    """
    temp = os.environ.get("RUNNER_TEMP")
    if not temp:
        print("codeql-sarif: RUNNER_TEMP is not set; this option runs in the CodeQL analysis job", file=sys.stderr)
        return 1
    stems: dict[str, Check | None] = {"actions": None}
    for check in checks:
        if check.codeql is not None:
            stems[SARIF_STEMS.get(check.codeql["language"], check.codeql["language"])] = check
    tracked = frozenset(_tracked_paths(root))
    status = 0
    for path in sorted((Path(temp) / SARIF_DIRECTORY).glob("*.sarif")):
        if path.stem not in stems:
            print(f"codeql-sarif: {path}: no check declares this analysis", file=sys.stderr)
            status = 1
            continue
        try:
            sarif = _sarif.load(path)
        except _sarif.SarifError as error:
            print(f"codeql-sarif: {error.path}: {error.cause}", file=sys.stderr)
            status = 1
            continue
        counts = [f"{_sarif.drop_untracked(sarif, tracked=tracked, root=root)} results in untracked files dropped"]
        check = stems[path.stem]
        if check is not None and check.sarif_review is not None:
            try:
                review = check.sarif_review(root, sarif)
            except _sarif.SarifError as error:
                named = error.cause if error.path is None else f"{error.path}: {error.cause}"
                print(f"codeql-sarif: {named}", file=sys.stderr)
                status = 1
                continue
            if review.scope is not None:
                outside = _sarif.drop_out_of_scope(sarif, scope=review.scope)
                counts.append(f"{outside} results outside {review.scope.prefix} scope dropped")
            counts.append(f"{_sarif.add_not_analysed(sarif, files=review.not_analysed)} files not analysed")
        _sarif.dump(path, sarif)
        for count in counts:
            print(f"codeql-sarif: {path}: {count}", flush=True)
    return status


def _codeql_go_build(root: Path) -> int:
    """Build each tracked Go module for the CodeQL analysis, from the module's own directory.

    Args:
        root: The repository's root.

    Returns:
        0 when every module built, else 1; also 1 when no `go.mod` is tracked.
    """
    found = go_modules.layout(root).modules
    if not found:
        print("codeql-go-build: no tracked go.mod, so nothing is built for the analysis", file=sys.stderr)
        return 1
    environment = {**go_environment.child_env(), "CGO_ENABLED": "0"}
    status = 0
    for module in found:
        try:
            done = subprocess.run(["go", "build", "./..."], cwd=root / module.directory, env=environment, check=False)
        except OSError as error:
            print(f"codeql-go-build: {module.directory}: cannot start go: {error.strerror}", file=sys.stderr)
            status = 1
            continue
        if done.returncode == 0:
            print(f"codeql-go-build: {module.directory}: passed", flush=True)
        else:
            print(f"codeql-go-build: {module.directory}: failed (exit {done.returncode})", file=sys.stderr)
            status = 1
    return status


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
        "--prepare", action="store_true", help="run the repository's prepare and print the `wise-ci.toml` row alone"
    )
    group.add_argument(
        "--codeql-sarif",
        action="store_true",
        help="drop the results in untracked files from the SARIF files in the CodeQL analysis directory",
    )
    group.add_argument(
        "--codeql-go-build",
        action="store_true",
        help="build each tracked Go module from its own directory, for the CodeQL analysis",
    )
    return parser


def codeql_legs(checks: Sequence[Check], root: Path) -> tuple[dict[str, str], ...]:
    """List the CodeQL legs: each declared language with files, then `actions`.

    Args:
        checks: The valid checks, in discovery order.
        root: The repository's root.

    Returns:
        The legs' matrix values.
    """
    include = [
        dict(check.codeql)
        for check in checks
        if check.codeql is not None and check.file_set is not None and check.file_set(root)
    ]
    return (*include, {"language": "actions", "build-mode": "none"})


class _PackOutsideRootError(Exception):
    """A check's `queries/` pack that has no `./` form relative to the repository root."""


def codeql_config(check: Check, root: Path) -> str | None:
    """Compose the CodeQL configuration a check ships with the file set the runner owns.

    Args:
        check: A check that declares `CODEQL`.
        root: The repository's root.

    Returns:
        The text of the check's `codeql-config.yml` with `paths` set to the sorted file set and one more `queries`
        entry naming a `queries/` pack beside the check, or None when the check ships no configuration.

    Raises:
        _PackOutsideRootError: When the check's `queries/` pack is not below the root.
    """
    shipped = check.path / CODEQL_CONFIG
    if not shipped.is_file() or check.file_set is None:
        return None
    configuration = yaml.safe_load(shipped.read_text(encoding="utf-8")) or {}
    configuration["paths"] = sorted(check.file_set(root))
    pack = check.path / "queries"
    if pack.is_dir():
        try:
            relative = pack.resolve().relative_to(root.resolve())
        except ValueError:
            raise _PackOutsideRootError(check.name) from None
        configuration.setdefault("queries", []).append({"uses": f"./{relative.as_posix()}"})
    return yaml.safe_dump(configuration, sort_keys=False)


def main(argv: Sequence[str] | None = None, *, package: str = PACKAGE) -> int:
    """Run the selected checks and print their verdicts.

    Args:
        argv: The arguments; `sys.argv[1:]` when None.
        package: The package to walk.

    Returns:
        0 when every selected check passed or had nothing to judge or was not run, else 1.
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
    root = _repository_root()
    if args.codeql_sarif:
        return _codeql_sarif(discovery.checks, root)
    if args.codeql_go_build:
        return _codeql_go_build(root)
    if not checks and not reported:
        print(f"{_PROG}: no check found under {package}", file=sys.stderr)
        return 1

    if args.codeql_matrix:
        legs = codeql_legs(discovery.checks, root)
        try:
            configurations = {
                check.codeql["language"]: codeql_config(check, root) or ""
                for check in discovery.checks
                if check.codeql is not None and check.file_set is not None and check.file_set(root)
            }
        except _PackOutsideRootError as error:
            print(f"{_PROG}: {error}: queries/ is outside the repository root", file=sys.stderr)
            return 1
        text = f"matrix={json.dumps({'include': list(legs)})}\nconfig={json.dumps(configurations)}"
        print(text)
        return 0 if _write_github_output(text) else 1

    ci = _is_ci()
    summary_env = os.environ.get("GITHUB_STEP_SUMMARY")
    summary = Path(summary_env) if ci and summary_env else None
    file_verdict = _run_file_row(root, ci, summary)
    if args.prepare:
        return 0 if file_verdict in (None, "passed") else 1
    rows: list[tuple[str, str]] = [] if file_verdict is None else [(_config.FILE, file_verdict)]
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
    sys.exit(importlib.import_module(f"{sys.argv[1]}.check").main())
