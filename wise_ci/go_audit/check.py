"""Judges that every Go module has a committed, current `go.sum` and that no module holds an unrecorded advisory.

The parts run in the order `committed`, `current`, `advisories`, each under a `go_audit: <name>` header, and a clean
part prints nothing. The audit of every module runs before `current` prints, because `current`'s verdict for a module
depends on whether govulncheck's run over that same module reached its database. The contract is README.md.
"""

import json
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

from wise_ci import _audit, _config, _mise, _toolchain
from wise_ci._config import Ecosystem
from wise_ci._runner import Verdict
from wise_ci.go import environment, modules
from wise_ci.go_audit import report

NAME = __name__.split(".")[1]
SUM_FILE = "go.sum"


class Audit(NamedTuple):
    """The audit of one module.

    Attributes:
        module: The module's `go.mod`, repository-relative.
        findings: The module's findings, or None when govulncheck's database was not reached for it.
        lines: The `not judged` line and the tool's text that say why not, empty when it was reached.
    """

    module: str
    findings: tuple[_audit.Finding, ...] | None
    lines: tuple[str, ...]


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
    """Run a Go command from a module's directory, its standard error merged into its standard output.

    Args:
        directory: The module's directory, repository-relative.
        *command: The command and its arguments.

    Returns:
        The finished command.
    """
    return subprocess.run(
        command,
        cwd=directory,
        env=environment.child_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _committed(directory: str, tracked: frozenset[str]) -> tuple[list[str], Verdict]:
    """Judge that a module whose `go.mod` lists a `require` has a tracked `go.sum` beside it.

    Args:
        directory: The module's directory, repository-relative.
        tracked: Every tracked path.

    Returns:
        The module's lines and its verdict.
    """
    mod = _path(directory, "go.mod")
    done = _run(directory, "go", "mod", "edit", "-json")
    if done.returncode != 0:
        return [f"not judged: {mod}: go mod edit exited {done.returncode}", *done.stdout.splitlines()], (
            Verdict.NOT_JUDGED
        )
    try:
        required = bool(json.loads(done.stdout).get("Require"))
    except (ValueError, AttributeError):
        return [f"not judged: {mod}: go mod edit printed no JSON"], Verdict.NOT_JUDGED
    sums = _path(directory, SUM_FILE)
    if required and sums not in tracked:
        return [f"{mod}: {sums} is not tracked"], Verdict.FAILED
    return [], Verdict.PASSED


def _audit_module(govulncheck: Path, directory: str) -> Audit:
    """Run govulncheck over one module.

    Args:
        govulncheck: The pinned govulncheck.
        directory: The module's directory, repository-relative.

    Returns:
        The module's findings, or why its database was not reached.
    """
    mod = _path(directory, "go.mod")
    done = _run(directory, str(govulncheck), "-scan", "symbol", "-format", "json", "./...")
    if done.returncode != 0:
        return Audit(mod, None, (f"not judged: {mod}: govulncheck exited {done.returncode}", *done.stdout.splitlines()))
    found = report.findings(done.stdout.encode(), mod)
    if found is None:
        return Audit(mod, None, (f"not judged: {mod}: govulncheck printed no config object",))
    return Audit(mod, found, ())


def _current(directory: str, audit: Audit) -> tuple[list[str], Verdict]:
    """Judge that one module is tidy, its verdict waiting on whether its audit reached the database.

    Args:
        directory: The module's directory, repository-relative.
        audit: The module's audit.

    Returns:
        The module's lines and its verdict.
    """
    done = _run(directory, "go", "mod", "tidy", "-diff")
    if done.returncode == 0:
        return [], Verdict.PASSED
    text = done.stdout.splitlines()
    exited = f"{audit.module}: go mod tidy -diff exited {done.returncode}"
    if done.returncode != 1:
        return [f"not judged: {exited}", *text], Verdict.NOT_JUDGED
    if audit.findings is not None:
        return [exited, *text], Verdict.FAILED
    reason = f"not judged: {exited} and govulncheck's database was not reached for this module"
    return [reason, *text], Verdict.NOT_JUDGED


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
        NOTHING_TO_JUDGE for a repository with no Go module and no record, NOT_JUDGED if a module holds no Go file or
        a part could not judge, FAILED if a part failed, else PASSED.
    """
    root = Path.cwd()
    layout = modules.layout(root)
    config = _config.load(root, NAME)
    records = () if config is None else config.not_exploitable
    if not layout.files and not layout.modules:
        if not any(record.ecosystem == Ecosystem.GO for record in records):
            return Verdict.NOTHING_TO_JUDGE
        _part("advisories", _audit.lines(_audit.match(records, [], Ecosystem.GO, complete=True)))
        return Verdict.FAILED
    empty = [module for module in layout.modules if not module.files]
    for module in empty:
        print(f"{NAME}: {_path(module.directory, 'go.mod')}: module holds no Go file", file=sys.stderr)
    if not layout.files:
        return Verdict.NOT_JUDGED
    govulncheck = _mise.executable(NAME, tool="go:golang.org/x/vuln/cmd/govulncheck", binary="govulncheck")
    tracked = frozenset(_toolchain.tracked(root))
    judged = [module.directory for module in layout.modules if module.files]
    committed = [_committed(directory, tracked) for directory in judged]
    audits: Mapping[str, Audit] = {directory: _audit_module(govulncheck, directory) for directory in judged}
    current = [_current(directory, audits[directory]) for directory in judged]
    findings = [found for audit in audits.values() for found in audit.findings or ()]
    unaudited = [line for audit in audits.values() for line in audit.lines]
    matched = _audit.match(records, findings, Ecosystem.GO, complete=not unaudited and not empty)
    _part("committed", [line for part, _ in committed for line in part])
    _part("current", [line for part, _ in current for line in part])
    _part("advisories", [*unaudited, *_audit.lines(matched)])
    verdicts = [*(found for _, found in committed), *(found for _, found in current)]
    if unaudited or empty:
        verdicts.append(Verdict.NOT_JUDGED)
    if matched.unrecorded or matched.bad:
        verdicts.append(Verdict.FAILED)
    if Verdict.NOT_JUDGED in verdicts:
        return Verdict.NOT_JUDGED
    return Verdict.FAILED if Verdict.FAILED in verdicts else Verdict.PASSED
