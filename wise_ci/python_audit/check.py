"""Judges that every uv project has a committed, current lock and that no lock holds an unrecorded advisory.

The parts run in the order `committed`, `current`, `advisories`, each under a `python_audit: <name>` header, and a
clean part prints nothing. The audit of every lock runs before `current` prints, because `current`'s verdict for a
lock depends on whether pip-audit's run over that same lock reached its service. The contract is README.md.
"""

import os
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from wise_ci import _audit, _commands, _config, _toolchain
from wise_ci._config import Ecosystem
from wise_ci._runner import Verdict
from wise_ci.python_audit import commands, report, spawns

NAME = __name__.split(".")[1]
PYPROJECT = "pyproject.toml"
LOCK = "uv.lock"
_ENVIRONMENT_PREFIX = "PIP_AUDIT_"
_EXPORT = ("--frozen", "--all-packages", "--all-groups", "--all-extras", "--no-emit-workspace")
_BYPASS = "installs the project with pip, bypassing its lock (PY-6)"
_CHANGES = "changes the lock (PY-6)"
_DEV = "installs development dependencies (PY-10)"


class Audit(NamedTuple):
    """The audit of one lock.

    Attributes:
        lock: The lock's repository-relative path.
        findings: The lock's findings, or None when pip-audit's service was not reached for it.
        lines: The `not judged` line and the tool's text that say why not, empty when it was reached.
    """

    lock: str
    findings: tuple[_audit.Finding, ...] | None
    lines: tuple[str, ...]


def _output(done: subprocess.CompletedProcess[str]) -> list[str]:
    """Split a finished command's output into lines.

    Args:
        done: The command, run with its standard error merged into its standard output.

    Returns:
        The lines.
    """
    return done.stdout.splitlines()


def _uv(root: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    """Run uv over the repository with its output captured.

    Args:
        root: The repository's root.
        *arguments: uv's arguments.

    Returns:
        The finished command, its standard error merged into its standard output.
    """
    return subprocess.run(
        ["uv", *arguments], cwd=root, check=False, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )


def _is_project(root: Path, path: str) -> bool:
    """Say whether a tracked `pyproject.toml` is a uv project: it has a `[project]` table, or is not valid TOML.

    uv refuses a file with no `[project]` table, so a tool-configuration file has nothing to lock; a file that does
    not parse is left to uv to judge.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.

    Returns:
        True when uv would take it for a project.
    """
    try:
        return "project" in tomllib.loads((root / path).read_bytes().decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        return True


def _lock_of(directory: str) -> str:
    """Name the lock of a directory.

    Args:
        directory: The directory, repository-relative, `.` for the root.

    Returns:
        The path of its `uv.lock`.
    """
    return LOCK if directory == "." else f"{directory}/{LOCK}"


def _project(root: Path, path: str) -> commands.Project:
    """Name a uv project by its directory and its `[project] name`.

    Args:
        root: The repository's root.
        path: The project's tracked `pyproject.toml`.

    Returns:
        The project, its name empty when the file is not valid TOML or names none.
    """
    try:
        document = tomllib.loads((root / path).read_bytes().decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        document = {}
    name = document.get("project", {}).get("name", "")
    return commands.Project(PurePosixPath(path).parent.as_posix(), name if isinstance(name, str) else "")


def _command_lines(root: Path, projects: list[commands.Project]) -> tuple[list[str], bool]:
    """Find the tracked commands that change the lock, install development dependencies or install a project.

    Args:
        root: The repository's root.
        projects: The uv projects.

    Returns:
        One line for each cause each command meets, sorted by path then line, a command's causes in the order lock,
        development dependencies, project; and False when a body could not be read, whose line is then the only one.
    """
    try:
        found = (*_commands.commands(root), *spawns.commands(root))
    except _commands.Unparsed as unparsed:
        return [str(unparsed)], False
    lines: list[tuple[str, int, str]] = []
    for command in found:
        text = " ".join("<not literal>" if word is None else word for word in command.words)
        causes = (
            (commands.changes_lock(command), _CHANGES),
            (commands.installs_dev(command), _DEV),
            (commands.installs_project(command, projects), _BYPASS),
        )
        lines += [
            (command.path, command.line, f"{command.path}:{command.line}: {text}: {cause}")
            for hit, cause in causes
            if hit
        ]
    return [line for _, _, line in sorted(lines, key=lambda each: each[:2])], True


def _committed(root: Path, projects: list[str], locks: set[str]) -> tuple[list[str], Verdict, list[str]]:
    """Judge the tracked locks, and the tracked commands that change a lock or install a project.

    Each uv project's workspace root has a tracked lock, every tracked lock has a project, and no tracked command
    changes a lock, installs development dependencies or installs a project.

    Args:
        root: The repository's root.
        projects: The tracked `pyproject.toml` files uv takes for projects.
        locks: The tracked `uv.lock` files.

    Returns:
        The part's lines, its verdict, and the workspace roots with a tracked lock, repository-relative.
    """
    lines: list[str] = []
    judged = True
    roots: dict[str, None] = {}
    for path in projects:
        directory = PurePosixPath(path).parent.as_posix()
        done = _uv(root, "workspace", "dir", "--offline", "--project", directory)
        if done.returncode != 0:
            lines += [f"not judged: {path}: uv workspace dir exited {done.returncode}", *_output(done)]
            judged = False
            continue
        workspace = Path(os.path.relpath(Path(done.stdout.strip()).resolve(), root.resolve())).as_posix()
        roots[workspace] = None
        if _lock_of(workspace) not in locks:
            lines.append(f"{path}: {_lock_of(workspace)} is not tracked")
    if judged:
        owned = {_lock_of(workspace) for workspace in roots}
        lines += [f"{lock}: belongs to no uv project" for lock in sorted(locks - owned)]
    offending, read = _command_lines(root, [_project(root, path) for path in projects])
    lines += offending
    judged = judged and read
    verdict = Verdict.NOT_JUDGED if not judged else Verdict.FAILED if lines else Verdict.PASSED
    return lines, verdict, [workspace for workspace in roots if _lock_of(workspace) in locks]


def _audit_lock(root: Path, workspace: str, environment: Mapping[str, str]) -> Audit:
    """Export one lock and run pip-audit over it.

    Args:
        root: The repository's root.
        workspace: The lock's workspace root, repository-relative.
        environment: The environment pip-audit runs in.

    Returns:
        The lock's findings, or why its service was not reached.
    """
    lock = _lock_of(workspace)
    with tempfile.TemporaryDirectory() as work:
        requirements, output = Path(work) / "requirements.txt", Path(work) / "report.json"
        exported = _uv(root, "export", *_EXPORT, "--project", workspace, "-o", str(requirements))
        if exported.returncode != 0:
            line = f"not judged: {lock}: uv export exited {exported.returncode}"
            return Audit(lock, None, (line, *_output(exported)))
        command = [
            str(Path(sys.executable).with_name("pip-audit")),
            *("-r", str(requirements), "--no-deps", "--disable-pip", "-s", "pypi", "-f", "json", "-o", str(output)),
        ]
        done = subprocess.run(
            command,
            cwd=root,
            env=dict(environment),
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        found = report.findings(output.read_bytes(), lock) if output.exists() else None
        if done.returncode in (0, 1) and found is not None:
            return Audit(lock, found, ())
        return Audit(lock, None, (f"not judged: {lock}: pip-audit could not reach its service", *_output(done)))


def _current(root: Path, workspace: str, audits: Mapping[str, Audit]) -> tuple[list[str], Verdict]:
    """Judge that one lock is current, its verdict waiting on whether its audit reached the service.

    Args:
        root: The repository's root.
        workspace: The lock's workspace root, repository-relative.
        audits: The audit of each lock, by path.

    Returns:
        The lock's lines and its verdict.
    """
    lock = _lock_of(workspace)
    done = _uv(root, "lock", "--check", "--project", workspace)
    if done.returncode == 0:
        return [], Verdict.PASSED
    exited = f"{lock}: uv lock --check exited {done.returncode}"
    if audits[lock].findings is not None:
        return [exited, *_output(done)], Verdict.FAILED
    reason = f"not judged: {exited} and pip-audit's service was not reached for this lock"
    return [reason, *_output(done)], Verdict.NOT_JUDGED


def _part(name: str, lines: list[str]) -> None:
    """Print a part's header and its lines.

    Args:
        name: The part's name.
        lines: The lines.
    """
    print(f"{NAME}: {name}", flush=True)
    for line in lines:
        print(line, flush=True)


def main() -> Verdict:
    """Run the three parts.

    Returns:
        NOTHING_TO_JUDGE for a repository with no uv project, no tracked lock and no record, NOT_JUDGED if a part
        could not judge, FAILED if a part failed, else PASSED.
    """
    root = Path.cwd()
    config = _config.load(root, NAME)
    records = () if config is None else config.not_exploitable
    tracked = _toolchain.tracked(root)
    projects = [path for path in tracked if PurePosixPath(path).name == PYPROJECT and _is_project(root, path)]
    locks = {path for path in tracked if PurePosixPath(path).name == LOCK}
    if not projects and not locks:
        if not any(record.ecosystem == Ecosystem.PYPI for record in records):
            return Verdict.NOTHING_TO_JUDGE
        _part("advisories", _audit.lines(_audit.match(records, [], Ecosystem.PYPI, complete=True)))
        return Verdict.FAILED
    lines, verdict, workspaces = _committed(root, projects, locks)
    environment = {name: value for name, value in os.environ.items() if not name.startswith(_ENVIRONMENT_PREFIX)}
    audits = {_lock_of(workspace): _audit_lock(root, workspace, environment) for workspace in workspaces}
    current = [_current(root, workspace, audits) for workspace in workspaces]
    findings = [found for audit in audits.values() for found in audit.findings or ()]
    unaudited = [line for audit in audits.values() for line in audit.lines]
    matched = _audit.match(records, findings, Ecosystem.PYPI, complete=not unaudited)
    _part("committed", lines)
    _part("current", [line for part, _ in current for line in part])
    _part("advisories", [*unaudited, *_audit.lines(matched)])
    verdicts = [verdict, *(found for _, found in current)]
    if unaudited:
        verdicts.append(Verdict.NOT_JUDGED)
    if matched.unrecorded or matched.bad:
        verdicts.append(Verdict.FAILED)
    if Verdict.NOT_JUDGED in verdicts:
        return Verdict.NOT_JUDGED
    return Verdict.FAILED if Verdict.FAILED in verdicts else Verdict.PASSED
