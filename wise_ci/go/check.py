"""Runs the org Go gate against the repository at the working directory.

The parts and their order are in the check's README; every part runs every time. A `go: <name>` header precedes each
part's lines, and a tool's own text is printed as it wrote it, its standard error merged into its standard output.
`lint` runs golangci-lint once per module from the module's directory, under the shipped settings and the one Go
environment. The verdict is not judged if any part was not judged, else failed if any part failed.
"""

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, NamedTuple

import yaml

from wise_ci import _mise, _records, _text, _toolchain
from wise_ci._runner import Verdict
from wise_ci.go import environment, modules, toolchain

NAME = __name__.split(".")[1]
CODEQL = {"language": "go", "build-mode": "manual"}
SETTINGS = Path(__file__).with_name("golangci-settings.yml")
GO_PINS = frozenset({"core:go"})
NOSEC = re.compile(r"(?://|/\*).*?#nosec\b(?P<rest>[^\n]*)")
NOSEC_CODE = re.compile(r"\bG\d+\b")
RERUN = ("--enable-only", "gosec")


class Part(NamedTuple):
    """What one part found.

    Attributes:
        lines: The lines it prints under its header.
        verdict: Its verdict.
    """

    lines: tuple[str, ...]
    verdict: Verdict


def file_set(root: Path) -> tuple[str, ...]:
    """List the repository's tracked Go files, which the CodeQL analysis reads.

    Args:
        root: The repository's root.

    Returns:
        The tracked `*.go` paths.
    """
    return modules.layout(root).files


def _go_mod(directory: str) -> str:
    """Name a module by its `go.mod`.

    Args:
        directory: The module's directory, `.` for the root module.

    Returns:
        The `go.mod` path, repository-relative.
    """
    return "go.mod" if directory == "." else f"{directory}/go.mod"


def _toolchain_part(root: Path) -> Part:
    """Judge that Go is pinned once, to an exact version, in a root mise file.

    Args:
        root: The repository's root.

    Returns:
        The part.
    """
    try:
        pins = _toolchain.mise_pins(root, GO_PINS)
        others = (
            *toolchain.own_pins(root),
            *_toolchain.image_pins(root, "go"),
            *_toolchain.setup_pins(root, "actions/setup-go", {"go-version", "go-version-file"}),
            *_toolchain.managers(root, "go"),
        )
        found = _toolchain.one_pin(pins, others, GO_PINS)
    except _toolchain.Unreadable as unreadable:
        return Part((str(unreadable),), Verdict.NOT_JUDGED)
    return Part(found, Verdict.FAILED if found else Verdict.PASSED)


def _records_of(root: Path, files: tuple[str, ...]) -> list[_records.Record]:
    """Read the `#nosec` comments of a module's files.

    Args:
        root: The repository's root.
        files: The module's tracked Go files.

    Returns:
        One record for each comment, covering its own line, with the rule codes it names.
    """
    found = []
    for path in files:
        text = _text.decode(root / path)
        for number, line in enumerate((text or "").splitlines(), start=1):
            comment = NOSEC.search(line)
            if comment is not None:
                codes = tuple(NOSEC_CODE.findall(comment.group("rest").split("--")[0]))
                found.append(_records.Record(path, number, (number,), codes))
    return found


def _golangci(golangci: Path, module: modules.Module, *arguments: str) -> subprocess.CompletedProcess[str]:
    """Run golangci-lint over a module from its directory.

    Args:
        golangci: The pinned golangci-lint.
        module: The module.
        *arguments: The options after `run`.

    Returns:
        The completed process, its standard error merged into its standard output.
    """
    return subprocess.run(
        [str(golangci), "run", *arguments, "./..."],
        cwd=module.directory,
        env=environment.child_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _stale(golangci: Path, root: Path, module: modules.Module) -> Part:
    """Find the `#nosec` rule codes that suppress no finding.

    Reruns golangci-lint with only gosec, under a copy of the shipped settings in which gosec ignores every `#nosec`.

    Args:
        golangci: The pinned golangci-lint.
        root: The repository's root.
        module: The module.

    Returns:
        The part: one line per code that matches no finding on its comment's line.
    """
    records = _records_of(root, module.files)
    if not records:
        return Part((), Verdict.PASSED)
    settings: dict[str, Any] = yaml.safe_load(SETTINGS.read_text(encoding="utf-8"))
    settings["linters"]["settings"]["gosec"]["config"]["global"]["nosec"] = True
    with tempfile.TemporaryDirectory() as directory:
        copy = Path(directory) / SETTINGS.name
        copy.write_text(yaml.safe_dump(settings), encoding="utf-8")
        done = _golangci(
            golangci,
            module,
            "--config",
            str(copy),
            *RERUN,
            "--output.json.path",
            "stdout",
            "--output.text.path",
            "",
            "--show-stats=false",
        )
    try:
        issues = json.loads(done.stdout)["Issues"] or []
    except (ValueError, KeyError, TypeError):
        issues = None
    if done.returncode not in {0, 1} or issues is None:
        line = f"not judged: {_go_mod(module.directory)}: golangci-lint {' '.join(RERUN)} exited {done.returncode}"
        return Part((line,), Verdict.NOT_JUDGED)
    findings = [
        (issue["Pos"]["Filename"], issue["Pos"]["Line"], issue["Text"].split(":", 1)[0])
        for issue in issues
        if issue["FromLinter"] == "gosec"
    ]
    lines = tuple(
        f"{item.record.path}:{item.record.line}: {item.code or '#nosec'} suppresses no finding"
        for item in _records.stale(records, findings)
    )
    return Part(lines, Verdict.FAILED if lines else Verdict.PASSED)


def _lint_module(golangci: Path, root: Path, module: modules.Module) -> Part:
    """Run golangci-lint over one module and judge its `#nosec` records.

    Args:
        golangci: The pinned golangci-lint.
        root: The repository's root.
        module: The module.

    Returns:
        The part.
    """
    done = _golangci(golangci, module, "--config", str(SETTINGS))
    text = tuple(done.stdout.splitlines()) if done.stdout else ()
    if done.returncode not in {0, 1}:
        line = f"not judged: {_go_mod(module.directory)}: golangci-lint exited {done.returncode}"
        return Part((*text, line), Verdict.NOT_JUDGED)
    rerun = _stale(golangci, root, module)
    verdict = Verdict.FAILED if done.returncode == 1 or rerun.lines else Verdict.PASSED
    return Part((*text, *rerun.lines), Verdict.NOT_JUDGED if rerun.verdict is Verdict.NOT_JUDGED else verdict)


def _lint_part(golangci: Path, root: Path, layout: modules.Layout) -> Part:
    """Judge every module with golangci-lint, and name each Go file under no module.

    Args:
        golangci: The pinned golangci-lint.
        root: The repository's root.
        layout: The repository's Go files and modules.

    Returns:
        The part.
    """
    lines = [f"{path}: not in a Go module" for path in layout.orphans]
    verdicts = [Verdict.FAILED] if lines else []
    for module in layout.modules:
        if module.files:
            part = _lint_module(golangci, root, module)
            lines.extend(part.lines)
            verdicts.append(part.verdict)
    if Verdict.NOT_JUDGED in verdicts:
        return Part(tuple(lines), Verdict.NOT_JUDGED)
    return Part(tuple(lines), Verdict.FAILED if Verdict.FAILED in verdicts else Verdict.PASSED)


def _utf8_part(root: Path, layout: modules.Layout) -> Part:
    """Judge that every Go file decodes as UTF-8.

    Args:
        root: The repository's root.
        layout: The repository's Go files and modules.

    Returns:
        The part.
    """
    lines = tuple(_text.not_utf8(path) for path in layout.files if _text.decode(root / path) is None)
    return Part(lines, Verdict.FAILED if lines else Verdict.PASSED)


def _print(name: str, part: Part) -> Verdict:
    """Print a part under its header.

    Args:
        name: The part's name.
        part: The part.

    Returns:
        The part's verdict.
    """
    print(f"{NAME}: {name}", flush=True)
    for line in part.lines:
        print(line, flush=True)
    return part.verdict


def main() -> Verdict:
    """Run every part, each under its header.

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
        print(f"{NAME}: {_go_mod(module.directory)}: module holds no Go file", file=sys.stderr)
    if not layout.files:
        return Verdict.NOT_JUDGED
    golangci = _mise.executable(NAME, tool="aqua:golangci/golangci-lint", binary="golangci-lint")
    verdicts = [
        _print("toolchain", _toolchain_part(root)),
        _print("lint", _lint_part(golangci, root, layout)),
        _print("utf-8", _utf8_part(root, layout)),
    ]
    if empty or Verdict.NOT_JUDGED in verdicts:
        return Verdict.NOT_JUDGED
    return Verdict.FAILED if Verdict.FAILED in verdicts else Verdict.PASSED
