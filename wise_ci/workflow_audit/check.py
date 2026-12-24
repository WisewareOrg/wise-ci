"""Judges every tracked GitHub Actions workflow in four parts.

The parts run in the order `zizmor`, `actionlint`, `shell declaration`, `records`, each under a
`workflow_audit: <part>` header, and every part runs though an earlier one did not pass. The contract is README.md.
The verdict is not judged if any part could not judge, else failed if any part failed.
"""

import json
import os
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from wise_ci import _mise, _records, _text, _workflows
from wise_ci._runner import Verdict

NAME = __name__.split(".")[1]
NO_CONFIGURATION = "/dev/null"
SHELL = "bash"
_ZIZMOR_FAILED = range(10, 15)
_IGNORE = re.compile(r"#\s*zizmor:\s*ignore\b(?:\[(?P<codes>[^\]]*)\])?")
_RERUN = "over the rerun without ignores"


class Part(NamedTuple):
    """What one part found.

    Attributes:
        lines: The lines it prints under its header.
        verdict: Its verdict.
    """

    lines: tuple[str, ...]
    verdict: Verdict


def _run(command: Sequence[str], root: Path, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    """Run a tool from the root, reading both streams as text.

    Args:
        command: The tool and its arguments.
        root: The repository's root.
        env: The environment, or None for the caller's.

    Returns:
        The completed process.
    """
    return subprocess.run(
        list(command),
        cwd=root,
        env=env,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _tool_part(tool: str, done: subprocess.CompletedProcess[str], failed: Sequence[int], over: str = "") -> Part:
    """Read a tool's status into a part, printing the tool's own text where the part fails or cannot judge.

    Args:
        tool: The tool's name.
        done: The completed process.
        failed: The statuses that mean findings.
        over: What the not-judged line says the run was over, empty for the first run.

    Returns:
        The part: passed on status 0, failed with the tool's standard output on a status of `failed`, else not
        judged with a line naming the status, then the tool's standard output and standard error.
    """
    if done.returncode == 0:
        return Part((), Verdict.PASSED)
    if done.returncode in failed:
        return Part(tuple(done.stdout.splitlines()), Verdict.FAILED)
    tail = f" {over}" if over else ""
    text = (*done.stdout.splitlines(), *done.stderr.splitlines())
    return Part((f"not judged: {tool} exited {done.returncode}{tail}", *text), Verdict.NOT_JUDGED)


def _zizmor_command(*options: str, files: Sequence[str]) -> list[str]:
    """Write zizmor's command: offline, strict about its collection, with no repository configuration.

    Args:
        *options: The options after the fixed ones.
        files: The workflow files.

    Returns:
        The command, zizmor being the one beside the running interpreter.
    """
    zizmor = Path(sys.executable).with_name("zizmor")
    return [str(zizmor), "--offline", "--strict-collection", "--no-config", "--persona=pedantic", *options, *files]


def _zizmor(root: Path, files: Sequence[str]) -> Part:
    """Run zizmor over the files.

    Args:
        root: The repository's root.
        files: The tracked workflow files.

    Returns:
        The part.
    """
    return _tool_part("zizmor", _run(_zizmor_command("--format=plain", files=files), root), _ZIZMOR_FAILED)


def _actionlint(root: Path, files: Sequence[str], actionlint: Path, shellcheck: Path) -> Part:
    """Run actionlint over the files with the shell check's ShellCheck and no repository configuration.

    Args:
        root: The repository's root.
        files: The tracked workflow files.
        actionlint: The pinned actionlint.
        shellcheck: The pinned ShellCheck.

    Returns:
        The part.
    """
    env = {name: value for name, value in os.environ.items() if name != "SHELLCHECK_OPTS"}
    done = _run([str(actionlint), f"-shellcheck={shellcheck}", "-config-file", NO_CONFIGURATION, *files], root, env)
    return _tool_part("actionlint", done, (1,))


def _default_shell(holder: Mapping[str, object]) -> object:
    """Read the `defaults.run.shell` a workflow or a job sets.

    Args:
        holder: The workflow or the job.

    Returns:
        The shell, or None when it sets none.
    """
    defaults = holder.get("defaults")
    run = defaults.get("run") if isinstance(defaults, dict) else None
    return run.get("shell") if isinstance(run, dict) else None


def _declaration_lines(path: str, document: Mapping[str, object]) -> list[str]:
    """Judge the shell each `run:` step of a workflow runs under.

    Args:
        path: The workflow's path.
        document: The loaded workflow.

    Returns:
        A line for each step whose effective shell, its `shell:`, else its job's default, else the workflow's, is
        not exactly `bash`, or is declared nowhere.
    """
    lines: list[str] = []
    jobs = document.get("jobs")
    for job in jobs.values() if isinstance(jobs, dict) else ():
        steps = job.get("steps") if isinstance(job, dict) else None
        for step in steps if isinstance(steps, list) else ():
            run = step.get("run") if isinstance(step, dict) else None
            if not isinstance(run, _workflows.Text):
                continue
            declared = next(
                (shell for shell in (step.get("shell"), _default_shell(job), _default_shell(document)) if shell), None
            )
            if declared is None:
                lines.append(f"{path}:{run.line}: no shell is declared (SH-12)")
            elif declared != SHELL:
                lines.append(f"{path}:{run.line}: shell {declared} is not {SHELL} (SH-12)")
    return lines


def _declaration(root: Path, files: Sequence[str]) -> Part:
    """Judge SH-12 over every workflow file.

    Args:
        root: The repository's root.
        files: The tracked workflow files.

    Returns:
        The part: failed for a step not under `bash`, not judged for a file that does not load.
    """
    lines: list[str] = []
    judged = True
    for path in files:
        document = _workflows.load(root, path)
        if document is None:
            lines.append(f"not judged: {path}: does not load as a YAML mapping")
            judged = False
            continue
        lines += _declaration_lines(path, document)
    if not judged:
        return Part(tuple(lines), Verdict.NOT_JUDGED)
    return Part(tuple(lines), Verdict.FAILED if lines else Verdict.PASSED)


def _findings(report: str) -> list[tuple[str, int, str]] | None:
    """Read the places zizmor's JSON report found each audit.

    Args:
        report: zizmor's `--format=json` output.

    Returns:
        A `(path, line, audit)` for every line of every location of every finding, or None when the report is not
        the shape zizmor writes.
    """
    try:
        document: list[dict[str, Any]] = json.loads(report)
        return [
            (location["symbolic"]["key"]["Local"]["verbatim_path"], row + 1, finding["ident"])
            for finding in document
            for location in finding["locations"]
            for row in range(
                location["concrete"]["location"]["start_point"]["row"],
                location["concrete"]["location"]["end_point"]["row"] + 1,
            )
        ]
    except (ValueError, KeyError, TypeError):
        return None


def _ignores(path: str, text: str) -> list[_records.Record]:
    """Read the `# zizmor: ignore` records of a workflow file.

    Args:
        path: The file's path.
        text: Its text.

    Returns:
        A record for each line holding one, covering that line, with the audits it names.
    """
    found = []
    for number, row in enumerate(text.splitlines(), start=1):
        match = _IGNORE.search(row)
        if match is not None:
            codes = tuple(code.strip() for code in (match["codes"] or "").split(",") if code.strip())
            found.append(_records.Record(path, number, (number,), codes))
    return found


def _stale(root: Path, records: Sequence[_records.Record]) -> Part:
    """Find the records that suppress nothing, by rerunning zizmor without ignores over their files.

    Args:
        root: The repository's root.
        records: The ignore records.

    Returns:
        The part: a line for each audit of a record that no finding on its line matches.
    """
    files = sorted({record.path for record in records})
    done = _run(_zizmor_command("--format=json", "--no-ignores", files=files), root)
    if done.returncode != 0 and done.returncode not in _ZIZMOR_FAILED:
        return _tool_part("zizmor", done, (), _RERUN)
    findings = _findings(done.stdout) if done.returncode else []
    if findings is None:
        return Part((f"not judged: zizmor wrote no readable report {_RERUN}",), Verdict.NOT_JUDGED)
    lines = tuple(
        f"{item.record.path}:{item.record.line}: {item.code + ' ' if item.code else ''}suppresses no finding"
        for item in _records.stale(records, findings)
    )
    return Part(lines, Verdict.FAILED if lines else Verdict.PASSED)


def _records_part(root: Path, files: Sequence[str]) -> Part:
    """Judge the `# zizmor: ignore` records: each has a reason and suppresses a finding.

    Args:
        root: The repository's root.
        files: The tracked workflow files.

    Returns:
        The part.
    """
    lines: list[str] = []
    records: list[_records.Record] = []
    for path in files:
        text = _text.decode(root / path)
        if text is None:
            continue
        lines += [
            _records.no_reason(path, number, _records.Form.ZIZMOR.value)
            for number in _records.unexplained(text, _records.Form.ZIZMOR)
        ]
        records += _ignores(path, text)
    if records:
        rerun = _stale(root, records)
        lines += rerun.lines
        if rerun.verdict is Verdict.NOT_JUDGED:
            return Part(tuple(lines), Verdict.NOT_JUDGED)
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
        NOTHING_TO_JUDGE for a repository with no tracked workflow file, NOT_JUDGED if a part could not judge,
        FAILED if any part failed, else PASSED.
    """
    root = Path.cwd()
    actionlint = _mise.executable(NAME, tool="aqua:rhysd/actionlint", binary="actionlint")
    shellcheck = _mise.executable(NAME, tool="aqua:koalaman/shellcheck", binary="shellcheck")
    files = _workflows.workflows(root)
    if not files:
        return Verdict.NOTHING_TO_JUDGE
    verdicts = [
        _print("zizmor", _zizmor(root, files)),
        _print("actionlint", _actionlint(root, files, actionlint, shellcheck)),
        _print("shell declaration", _declaration(root, files)),
        _print("records", _records_part(root, files)),
    ]
    if Verdict.NOT_JUDGED in verdicts:
        return Verdict.NOT_JUDGED
    return Verdict.FAILED if Verdict.FAILED in verdicts else Verdict.PASSED
