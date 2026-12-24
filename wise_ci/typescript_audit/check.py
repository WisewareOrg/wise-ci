"""Judges that every npm project has a committed, current lock, installs by `npm ci`, and holds no unrecorded advisory.

The parts run in the order `committed`, `current`, `advisories`, `installs`, each under a `typescript_audit: <name>`
header, and a clean part prints nothing. Every npm child runs from a temporary directory holding copies of the lock and
of the `package.json` files of its workspace, under empty user and global npm configurations, so no `.npmrc` reaches it.
The contract is README.md.
"""

import json
import shutil
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
from typing import Any, NamedTuple

from wise_ci import _audit, _commands, _config, _mise, _npm, _toolchain
from wise_ci._config import Ecosystem
from wise_ci._runner import Verdict
from wise_ci.typescript import installs
from wise_ci.typescript_audit import report

NAME = __name__.split(".")[1]
PACKAGE = "package.json"
LOCK = "package-lock.json"
_OTHER_LOCKS = frozenset({"yarn.lock", "pnpm-lock.yaml", "bun.lockb", "npm-shrinkwrap.json"})
_DEPENDENCY_KEYS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
_AUDIT = ("audit", "--package-lock-only", "--json")
_CI = ("ci", "--dry-run", "--ignore-scripts", "--offline")
_LS = ("ls", "--package-lock-only", "--json")


class Part(NamedTuple):
    """What one part found.

    Attributes:
        lines: The lines it prints under its header.
        verdict: Its verdict.
    """

    lines: tuple[str, ...]
    verdict: Verdict


class Audit(NamedTuple):
    """The audit of one lock.

    Attributes:
        findings: The lock's findings, or None when npm printed no report for it.
        lines: The `not judged` line and npm's text that say why not, empty when it did.
    """

    findings: tuple[_audit.Finding, ...] | None
    lines: tuple[str, ...]


def _join(directory: str, name: str) -> str:
    """Name a file of a directory.

    Args:
        directory: The directory, `.` for the root.
        name: The file's name.

    Returns:
        The repository-relative path.
    """
    return name if directory == "." else f"{directory}/{name}"


def _directory(path: str) -> str:
    """Name the directory of a path.

    Args:
        path: A repository-relative path.

    Returns:
        Its directory, `.` for the root.
    """
    return PurePosixPath(path).parent.as_posix()


def _read(root: Path, path: str) -> Any:  # noqa: ANN401 -- a JSON document of any shape
    """Read a tracked JSON file.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.

    Returns:
        The parsed document, or None when the file is not valid JSON.
    """
    try:
        return json.loads((root / path).read_bytes().decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None


def _declares(document: Any) -> bool:  # noqa: ANN401 -- a JSON document of any shape
    """Tell whether a `package.json` declares a dependency.

    Args:
        document: The parsed file.

    Returns:
        True when any of its dependency tables holds an entry.
    """
    return isinstance(document, dict) and any(document.get(key) for key in _DEPENDENCY_KEYS)


def _names(pattern: str, member: PurePosixPath) -> bool:
    """Tell whether a `workspaces` entry names a directory.

    Args:
        pattern: The entry.
        member: The directory, relative to the manifest that holds the entry.

    Returns:
        Whether the entry, less a leading `./` and a trailing `/`, has as many `/`-separated parts as the directory
        and each part matches by `fnmatch`.
    """
    parts = pattern.removeprefix("./").rstrip("/").split("/")
    return len(parts) == len(member.parts) and all(
        fnmatchcase(name, part) for name, part in zip(member.parts, parts, strict=True)
    )


def _workspace(root: Path, packages: Sequence[str], path: str) -> str:
    """Find the root of the npm workspace a `package.json` belongs to.

    Args:
        root: The repository's root.
        packages: The tracked `package.json` files.
        path: One of them.

    Returns:
        The nearest directory above it whose `package.json` names it in `workspaces`, else its own directory.
    """
    directory = _directory(path)
    for candidate in PurePosixPath(directory).parents:
        manifest = _join(candidate.as_posix(), PACKAGE)
        if manifest not in packages:
            continue
        document = _read(root, manifest)
        listed = document.get("workspaces") if isinstance(document, dict) else None
        relative = PurePosixPath(directory).relative_to(candidate)
        if isinstance(listed, list) and any(
            isinstance(pattern, str) and _names(pattern, relative) for pattern in listed
        ):
            return candidate.as_posix()
    return directory


def _entries(root: Path, lock: str) -> list[str] | None:
    """Find the entries of a lock that name neither a version nor a resolved source.

    Args:
        root: The repository's root.
        lock: The lock's repository-relative path.

    Returns:
        One line for each entry other than a workspace link, or None when the lock is not valid JSON.
    """
    document = _read(root, lock)
    if not isinstance(document, dict):
        return None
    entries = document.get("packages")
    if not isinstance(entries, dict):
        return []
    return [
        f"{lock}: {key}: has neither version nor resolved"
        for key, entry in entries.items()
        if key
        and isinstance(entry, dict)
        and not entry.get("link")
        and "version" not in entry
        and "resolved" not in entry
    ]


def _committed(root: Path, tracked: Sequence[str]) -> tuple[Part, dict[str, str]]:
    """Judge the tracked manifests and locks.

    Every `package.json` declaring a dependency has a tracked `package-lock.json` at its workspace root, every such lock
    has a project, no other package manager's lock is tracked, and every lock entry names a version or a source.

    Args:
        root: The repository's root.
        tracked: Every tracked path.

    Returns:
        The part, and each workspace root's tracked lock by the lock's path, mapped to the root.
    """
    names = {path: PurePosixPath(path).name for path in tracked}
    packages = [path for path, name in names.items() if name == PACKAGE]
    locks = [path for path, name in names.items() if name == LOCK]
    lines: list[tuple[str, str]] = []
    verdicts = [Verdict.PASSED]
    for path in packages:
        document = _read(root, path)
        if document is None:
            lines.append((path, f"not judged: {path}: not valid JSON"))
            verdicts.append(Verdict.NOT_JUDGED)
        elif _declares(document):
            workspace = _workspace(root, packages, path)
            lock = _join(workspace, LOCK)
            if lock not in locks:
                lines.append((path, f"{path}: {lock} is not tracked"))
    owners = {_directory(path) for path in packages}
    for lock in locks:
        if _directory(lock) not in owners:
            lines.append((lock, f"{lock}: belongs to no npm project"))
        found = _entries(root, lock)
        if found is None:
            lines.append((lock, f"not judged: {lock}: not valid JSON"))
            verdicts.append(Verdict.NOT_JUDGED)
        else:
            lines.extend((lock, line) for line in found)
    lines.extend((path, f"{path}: a lock other than {LOCK}") for path, name in names.items() if name in _OTHER_LOCKS)
    printed = tuple(line for _, line in sorted(lines))
    verdict = Verdict.NOT_JUDGED if Verdict.NOT_JUDGED in verdicts else Verdict.FAILED if printed else Verdict.PASSED
    return Part(printed, verdict), {lock: _directory(lock) for lock in locks if _directory(lock) in owners}


def _stage(root: Path, scratch: Path, lock: str, packages: Mapping[str, str]) -> None:
    """Copy a lock and the manifests of its workspace into a directory, at their relative paths.

    Args:
        root: The repository's root.
        scratch: The directory.
        lock: The lock's repository-relative path.
        packages: Every tracked `package.json` mapped to the root of its workspace.
    """
    base = _directory(lock)
    shutil.copy(root / lock, scratch / LOCK)
    for path, workspace in packages.items():
        if workspace == base:
            relative = PurePosixPath(path).relative_to(base) if base != "." else PurePosixPath(path)
            (scratch / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(root / path, scratch / relative)


def _npm_run(scratch: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    """Run the wheel's npm over a staged workspace under empty user and global configurations.

    Args:
        scratch: The staged workspace.
        *arguments: The npm command and its options.

    Returns:
        The completed process, its two streams kept apart.
    """
    user, system = scratch.parent / "user.npmrc", scratch.parent / "global.npmrc"
    user.write_text("", encoding="utf-8")
    system.write_text("", encoding="utf-8")
    return subprocess.run(
        [*_npm.npm_command(), *arguments, "--userconfig", str(user), "--globalconfig", str(system)],
        cwd=scratch,
        env=_npm.child_env(),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _extraneous(node: Any) -> list[str]:  # noqa: ANN401 -- a node of npm's JSON tree
    """Collect the packages `npm ls` marks extraneous.

    Args:
        node: A node of the `npm ls` tree.

    Returns:
        The names of its extraneous dependencies, at any depth, in the order npm lists them.
    """
    found: list[str] = []
    dependencies = node.get("dependencies") if isinstance(node, dict) else None
    for name, child in (dependencies or {}).items():
        if isinstance(child, dict) and child.get("extraneous"):
            found.append(name)
        found.extend(_extraneous(child))
    return found


def _current(root: Path, lock: str, packages: Mapping[str, str]) -> Part:
    """Judge that one lock is in step with its workspace's manifests.

    Args:
        root: The repository's root.
        lock: The lock's repository-relative path.
        packages: Every tracked `package.json` mapped to the root of its workspace.

    Returns:
        The part.
    """
    with tempfile.TemporaryDirectory() as directory:
        scratch = Path(directory) / "workspace"
        scratch.mkdir()
        _stage(root, scratch, lock, packages)
        installed = _npm_run(scratch, *_CI)
        listed = _npm_run(scratch, *_LS)
    errors = tuple(installed.stderr.splitlines())
    if installed.returncode == 1:
        return Part((f"{lock}: npm ci --dry-run exited 1", *errors), Verdict.FAILED)
    if installed.returncode != 0:
        return Part(
            (f"not judged: {lock}: npm ci --dry-run exited {installed.returncode}", *errors), Verdict.NOT_JUDGED
        )
    try:
        tree = json.loads(listed.stdout)
    except ValueError:
        return Part(
            (f"not judged: {lock}: npm ls exited {listed.returncode}", *listed.stderr.splitlines()), Verdict.NOT_JUDGED
        )
    names = _extraneous(tree)
    lines = tuple(f"{lock}: {name}: in the lock and not declared" for name in names)
    return Part((*lines, *(listed.stderr.splitlines() if lines else ())), Verdict.FAILED if lines else Verdict.PASSED)


def _audit_lock(root: Path, lock: str, packages: Mapping[str, str]) -> Audit:
    """Run `npm audit` over one lock.

    Args:
        root: The repository's root.
        lock: The lock's repository-relative path.
        packages: Every tracked `package.json` mapped to the root of its workspace.

    Returns:
        The lock's findings, or why npm printed no report for it.
    """
    with tempfile.TemporaryDirectory() as directory:
        scratch = Path(directory) / "workspace"
        scratch.mkdir()
        _stage(root, scratch, lock, packages)
        done = _npm_run(scratch, *_AUDIT)
    found = report.findings(done.stdout.encode("utf-8"), lock)
    if found is not None:
        return Audit(found, ())
    line = f"not judged: {lock}: npm audit printed no vulnerabilities report"
    return Audit(None, (line, *done.stderr.splitlines()))


def _installs(root: Path) -> Part:
    """Judge that no tracked command installs packages other than by `npm ci`.

    Args:
        root: The repository's root.

    Returns:
        The part.
    """
    try:
        found = _commands.commands(root)
    except _commands.Unparsed as unparsed:
        return Part((str(unparsed),), Verdict.NOT_JUDGED)
    lines = sorted(
        (command.path, command.line, " ".join("<not literal>" if word is None else word for word in command.words))
        for command in found
        if installs.fails(command)
    )
    return Part(
        tuple(f"{path}:{line}: {text}: installs without npm ci (TS-7)" for path, line, text in lines),
        Verdict.FAILED if lines else Verdict.PASSED,
    )


def _print(name: str, lines: Sequence[str]) -> None:
    """Print a part's header and its lines.

    Args:
        name: The part's name.
        lines: The lines.
    """
    print(f"{NAME}: {name}", flush=True)
    for line in lines:
        print(line, flush=True)


def main() -> Verdict:
    """Run the four parts.

    Returns:
        NOTHING_TO_JUDGE for a repository tracking no `package.json` and no `package-lock.json` and holding no npm
        record, NOT_JUDGED if a part could not judge, FAILED if a part failed, else PASSED.
    """
    root = Path.cwd()
    config = _config.load(root, NAME)
    records = () if config is None else config.not_exploitable
    tracked = _toolchain.tracked(root)
    packages = [path for path in tracked if PurePosixPath(path).name == PACKAGE]
    if not packages and not any(PurePosixPath(path).name == LOCK for path in tracked):
        if not any(record.ecosystem == Ecosystem.NPM for record in records):
            return Verdict.NOTHING_TO_JUDGE
        _print("advisories", _audit.lines(_audit.match(records, [], Ecosystem.NPM, complete=True)))
        return Verdict.FAILED
    _mise.executable(NAME, tool="aqua:casey/just", binary="just")
    committed, locks = _committed(root, tracked)
    workspaces = {path: _workspace(root, packages, path) for path in packages}
    audits = {lock: _audit_lock(root, lock, workspaces) for lock in sorted(locks)}
    current = [_current(root, lock, workspaces) for lock in sorted(locks)]
    findings = [found for audit in audits.values() for found in audit.findings or ()]
    unaudited = [line for audit in audits.values() for line in audit.lines]
    matched = _audit.match(records, findings, Ecosystem.NPM, complete=not unaudited)
    advisories = [*unaudited, *_audit.lines(matched)]
    judged = _installs(root)
    _print("committed", committed.lines)
    _print("current", [line for part in current for line in part.lines])
    _print("advisories", advisories)
    _print("installs", judged.lines)
    verdicts = [committed.verdict, judged.verdict, *(part.verdict for part in current)]
    if unaudited:
        verdicts.append(Verdict.NOT_JUDGED)
    if matched.unrecorded or matched.bad:
        verdicts.append(Verdict.FAILED)
    if Verdict.NOT_JUDGED in verdicts:
        return Verdict.NOT_JUDGED
    return Verdict.FAILED if Verdict.FAILED in verdicts else Verdict.PASSED
