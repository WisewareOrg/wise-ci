"""Runs gitleaks' default rules over the commit range the event names, in three parts.

The parts run in the order `configuration`, `history`, `records`, each under a `secret_scan: <name>` header, and a
finding is printed redacted with its file, line, commit and rule. The contract is README.md. The verdict is not
judged if any part could not judge, else failed if any part failed.
"""

import json
import os
import re
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import Any, NamedTuple

from wise_ci import _github, _mise, _records, _text
from wise_ci._runner import Verdict
from wise_ci.secret_scan import commit_range

NAME = __name__.split(".")[1]
SHIPPED = Path(__file__).with_name("gitleaks.toml")
TOML = ".gitleaks.toml"
IGNORE = ".gitleaksignore"
ALLOW = "gitleaks:" + "allow"
TOML_LINE = f"{TOML} is tracked: {NAME} runs gitleaks' default rules and never reads it (LANG-2); remove it"
UNTRACKED_IGNORE_LINE = (
    f"not judged: {IGNORE} is not tracked: gitleaks reads it from the working tree, "
    "so this run would be more lenient than CI's; track it or remove it"
)
_FINGERPRINT = re.compile(r"(?:(?P<commit>[0-9a-f]{7,40}):)?(?P<file>[^:]+):(?P<rule>[^:]+):(?P<line>\d+)")
_OPTIONS = ("--no-banner", "--redact", "--report-format", "json")


class Part(NamedTuple):
    """What one part found.

    Attributes:
        lines: The lines it prints under its header.
        verdict: Its verdict.
    """

    lines: tuple[str, ...]
    verdict: Verdict


class Entry(NamedTuple):
    """One fingerprint of the `.gitleaksignore` file.

    Attributes:
        line: Its line in the file.
        commit: The commit it names, or `""` for a fingerprint with none.
        file: The file it names.
        rule: The rule it names.
        place: The line of that file it names.
    """

    line: int
    commit: str
    file: str
    rule: str
    place: int


class Found(NamedTuple):
    """One finding of a gitleaks report.

    Attributes:
        file: The file as the report wrote it.
        line: The line.
        rule: The rule's ID.
        commit: The commit, or `""` for a finding of no commit.
    """

    file: str
    line: int
    rule: str
    commit: str


def _tracked_file(root: Path, name: str) -> bool:
    """Tell whether git tracks a root file, a staged one included.

    Args:
        root: The repository's root.
        name: The file's name.

    Returns:
        Whether `git ls-files --error-unmatch` lists it.
    """
    done = subprocess.run(
        ["git", "ls-files", "--error-unmatch", "--", name], cwd=root, capture_output=True, check=False
    )
    return done.returncode == 0


def _configuration(root: Path) -> Part:
    """Judge that nothing the repository holds configures gitleaks.

    Args:
        root: The repository's root.

    Returns:
        The part: a tracked `.gitleaks.toml` fails, and an untracked `.gitleaksignore` is not judged.
    """
    if (root / IGNORE).exists() and not _tracked_file(root, IGNORE):
        return Part((UNTRACKED_IGNORE_LINE,), Verdict.NOT_JUDGED)
    if _tracked_file(root, TOML):
        return Part((TOML_LINE,), Verdict.FAILED)
    return Part((), Verdict.PASSED)


def _report(path: Path) -> list[Found] | None:
    """Read a gitleaks JSON report.

    Args:
        path: The report's path.

    Returns:
        Its findings in the report's order, or None when the file is missing or does not parse.
    """
    try:
        document: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
        return [
            Found(str(each["File"]), int(each["StartLine"]), str(each["RuleID"]), str(each.get("Commit", "")))
            for each in document
        ]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _gitleaks(
    gitleaks: Path, arguments: Sequence[str], cwd: Path, text: str | None = None, over: str = ""
) -> tuple[list[Found] | None, tuple[str, ...]]:
    """Run gitleaks writing a JSON report, and read it by the status.

    Args:
        gitleaks: The pinned gitleaks.
        arguments: The subcommand and its arguments, after the binary and before the report options.
        cwd: The directory to run in; it holds no `.gitleaksignore` unless the repository's root is meant.
        text: What to give the standard input.
        over: What the not-judged lines say the run was over, empty for the scan of the history.

    Returns:
        The findings, or None when gitleaks could not judge, and the lines saying why: the status's line, then the
        tool's own text.
    """
    with tempfile.TemporaryDirectory() as scratch:
        report = Path(scratch) / "report.json"
        done = subprocess.run(
            [str(gitleaks), *arguments, *_OPTIONS, "--report-path", str(report)],
            cwd=cwd,
            input=text,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        read = _report(report) if done.returncode == 1 else []
    tail = f" {over}" if over else ""
    if done.returncode not in {0, 1}:
        return None, (f"not judged: gitleaks exited {done.returncode}{tail}", *done.stdout.splitlines())
    if read is None:
        return None, (f"not judged: gitleaks wrote no readable report{tail}", *done.stdout.splitlines())
    return read, ()


def _in_clone(root: Path, commit: str) -> bool:
    """Tell whether the clone holds a commit.

    Args:
        root: The repository's root.
        commit: The commit's sha.

    Returns:
        Whether `git cat-file -e` finds it.
    """
    done = subprocess.run(["git", "cat-file", "-e", f"{commit}^{{commit}}"], cwd=root, capture_output=True, check=False)
    return done.returncode == 0


def _history(root: Path, gitleaks: Path) -> Part:
    """Scan the commits the event names, or the whole history.

    Args:
        root: The repository's root.
        gitleaks: The pinned gitleaks.

    Returns:
        The part.
    """
    name = os.environ.get("GITHUB_EVENT_NAME")
    try:
        found = commit_range.read(name, _github.event())
    except commit_range.PayloadError as error:
        return Part((f"not judged: {name} payload has no {error.key}",), Verdict.NOT_JUDGED)
    if found is not None:
        for commit in found:
            if not _in_clone(root, commit):
                return Part((f"not judged: commit {commit} is not in this clone",), Verdict.NOT_JUDGED)
    options: list[str] = []
    scanned: tuple[str, ...] = ()
    if found is not None:
        span = f"{found.base}..{found.head}"
        counted = subprocess.run(
            ["git", "rev-list", "--count", span], cwd=root, capture_output=True, text=True, check=True
        )
        count = int(counted.stdout)
        if count == 0:
            return Part((f"not judged: {span} holds no commit",), Verdict.NOT_JUDGED)
        options = [f"--log-opts={span}"]
        scanned = (f"{span}: {count} commits scanned",)
    findings, lines = _gitleaks(gitleaks, ["git", "--config", str(SHIPPED), *options, "."], root)
    if findings is None:
        return Part(lines, Verdict.NOT_JUDGED)
    printed = tuple(f"{each.file}:{each.line}: {each.rule} in {each.commit}" for each in findings)
    return Part(printed or scanned, Verdict.FAILED if printed else Verdict.PASSED)


def _allow_files(root: Path) -> list[str]:
    """List the tracked files that hold the allow comment.

    Args:
        root: The repository's root.

    Returns:
        Their paths, in path order.
    """
    done = subprocess.run(["git", "grep", "-l", "-z", "-F", ALLOW], cwd=root, stdout=subprocess.PIPE, check=False)
    return sorted(os.fsdecode(name) for name in done.stdout.split(b"\0") if name)


def _entries(text: str) -> list[Entry]:
    """Read the fingerprints of a `.gitleaksignore` file.

    Args:
        text: The file's text.

    Returns:
        Each line of the form `[<commit>:]<file>:<rule>:<line>`; a comment, a blank line and a line of another form
        name no entry.
    """
    found: list[Entry] = []
    for number, row in enumerate(text.splitlines(), start=1):
        match = _FINGERPRINT.fullmatch(row.strip())
        if match is not None:
            found.append(Entry(number, match["commit"] or "", match["file"], match["rule"], int(match["line"])))
    return found


def _text_at(root: Path, entry: Entry) -> str | None:
    """Read the text of the file a fingerprint names, at its commit, or in the working tree for one with none.

    Args:
        root: The repository's root.
        entry: The fingerprint.

    Returns:
        The text, decoded with replacement, or None when the file is absent at that commit or from the working tree.
    """
    if not entry.commit:
        try:
            return (root / entry.file).read_bytes().decode("utf-8", errors="replace")
        except FileNotFoundError:
            return None
    done = subprocess.run(["git", "show", f"{entry.commit}:{entry.file}"], cwd=root, capture_output=True, check=False)
    return done.stdout.decode("utf-8", errors="replace") if done.returncode == 0 else None


def _allowed(
    root: Path, gitleaks: Path, files: Sequence[str]
) -> tuple[list[tuple[str, int, str]] | None, tuple[str, ...]]:
    """Find what gitleaks reports in the files holding the allow comment when the comments are ignored.

    Args:
        root: The repository's root.
        gitleaks: The pinned gitleaks.
        files: The files.

    Returns:
        The findings as `(path, line, rule)`, or None when gitleaks could not judge, and the lines saying why.
    """
    with tempfile.TemporaryDirectory() as scratch:
        copy = Path(scratch) / "copy"
        for name in files:
            target = copy / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((root / name).read_bytes())
        found, lines = _gitleaks(
            gitleaks,
            ["dir", "--config", str(SHIPPED), "--ignore-gitleaks-allow", str(copy)],
            Path(scratch),
            over="over the rerun without allow comments",
        )
    if found is None:
        return None, lines
    return [
        (str(PurePosixPath(each.file).relative_to(PurePosixPath(copy.as_posix()))), each.line, each.rule)
        for each in found
    ], ()


def _records_part(root: Path, gitleaks: Path) -> Part:
    """Judge the records: each allow comment and each `.gitleaksignore` fingerprint has a reason and suppresses a finding.

    Args:
        root: The repository's root.
        gitleaks: The pinned gitleaks.

    Returns:
        The part.
    """
    lines: list[str] = []
    records: list[_records.Record] = []
    found: list[tuple[str, int, str]] = []
    judged = True
    files = _allow_files(root)
    for name in files:
        text = _text.decode(root / name)
        if text is None:
            continue
        lines += [
            _records.no_reason(name, number, _records.Form.GITLEAKS_ALLOW.value)
            for number in _records.unexplained(text, _records.Form.GITLEAKS_ALLOW)
        ]
        records += [
            _records.Record(name, number, (number,), ())
            for number, row in enumerate(text.splitlines(), start=1)
            if ALLOW in row
        ]
    if files:
        allowed, problems = _allowed(root, gitleaks, files)
        if allowed is None:
            lines += problems
            judged = False
        else:
            found += allowed
    ignore = _text.decode(root / IGNORE) if (root / IGNORE).is_file() and _tracked_file(root, IGNORE) else None
    if ignore is not None:
        lines += [
            _records.no_reason(IGNORE, number, _records.Form.GITLEAKSIGNORE.value)
            for number in _records.unexplained(ignore, _records.Form.GITLEAKSIGNORE)
        ]
        for entry in _entries(ignore):
            if entry.commit and not _in_clone(root, entry.commit):
                lines.append(f"not judged: commit {entry.commit} is not in this clone")
                judged = False
                continue
            records.append(_records.Record(IGNORE, entry.line, (entry.line,), (entry.rule,)))
            text = _text_at(root, entry)
            if text is None:
                continue
            over = (
                f"over {entry.file}'s text at {entry.commit}"
                if entry.commit
                else f"over {entry.file}'s working-tree text"
            )
            with tempfile.TemporaryDirectory() as scratch:
                seen, problems = _gitleaks(gitleaks, ["stdin", "--config", str(SHIPPED)], Path(scratch), text, over)
            if seen is None:
                lines += problems
                judged = False
                continue
            found += [
                (IGNORE, entry.line, each.rule) for each in seen if each.line == entry.place and each.rule == entry.rule
            ]
    if not judged:
        return Part(tuple(lines), Verdict.NOT_JUDGED)
    for item in _records.stale(records, found):
        label = f"{item.code} " if item.code else ""
        lines.append(f"{item.record.path}:{item.record.line}: {label}suppresses no finding")
    return Part(tuple(lines), Verdict.FAILED if lines else Verdict.PASSED)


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
        NOT_JUDGED when a part could not judge, FAILED if a part failed, else PASSED.
    """
    root = Path.cwd()
    gitleaks = _mise.executable(NAME, tool="aqua:gitleaks/gitleaks", binary="gitleaks")
    verdicts = [_print("configuration", _configuration(root))]
    if verdicts[0] is Verdict.NOT_JUDGED:
        return Verdict.NOT_JUDGED
    verdicts.append(_print("history", _history(root, gitleaks)))
    verdicts.append(_print("records", _records_part(root, gitleaks)))
    if Verdict.NOT_JUDGED in verdicts:
        return Verdict.NOT_JUDGED
    return Verdict.FAILED if Verdict.FAILED in verdicts else Verdict.PASSED
