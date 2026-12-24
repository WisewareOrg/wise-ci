"""Runs the org shell gate against the repository at the working directory.

The parts and their order are in the check's README; every part runs every time, each under a `shell: <part>` header.
A repository tracking no shell file but holding a recipe or step body runs `inline` alone, and every other part prints
that it did not run. A file that is not UTF-8 is reported by `utf-8` alone. The verdict is not judged if any part was
not judged, else failed if any part failed.
"""

import json
import os
import subprocess
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, NamedTuple

from wise_ci import _commands, _mise, _records, _shebang, _text, _toolchain
from wise_ci._runner import Verdict
from wise_ci.shell import complexity, directives, floor, guide, inline, interpreter, library, set_line
from wise_ci.shell.file_set import dialect, file_set

NAME = __name__.split(".")[1]
BASH_PINS = frozenset({"bash", "conda:bash"})
MAX_LINES = 100
EXECUTABLE_MODE = "100755"
SHELLCHECK_COMMAND = (
    "--norc",
    "-x",
    "-P",
    "SCRIPTDIR",
    "--enable=require-double-brackets,check-extra-masked-returns,check-set-e-suppressed",
    "-f",
    "json1",
)
NOT_RUN = "not run: no shell file"
NOTHING = f"{NAME}: no shell — no tracked shell file and no recipe or step body."
SET_LINES = {"bash": "set -euo pipefail", "sh": "set -eu"}
DIRECTIVE_LINE = "# shellcheck disable names no code or carries no reason (COD-3)"


class Part(NamedTuple):
    """What one part found.

    Attributes:
        lines: The lines it prints under its header.
        verdict: Its verdict.
    """

    lines: tuple[str, ...]
    verdict: Verdict


class Files(NamedTuple):
    """The tracked shell files as every part reads them.

    Attributes:
        root: The repository's root.
        texts: The text of each file that decodes, by path.
        undecodable: The files that do not decode.
        dialects: The dialect of each decoded file, None where no pinned tool reads it.
        modes: The git mode of each tracked file.
    """

    root: Path
    texts: Mapping[str, str]
    undecodable: tuple[str, ...]
    dialects: Mapping[str, str | None]
    modes: Mapping[str, str]

    def read(self) -> tuple[str, ...]:
        """List the decoded files a pinned tool reads.

        Returns:
            Their paths, in path order.
        """
        return tuple(path for path in self.texts if self.dialects[path] is not None)


def _passed_or_failed(lines: tuple[str, ...]) -> Part:
    """Make the part of a rule that either found problems or did not.

    Args:
        lines: The problems.

    Returns:
        FAILED with the lines, or PASSED with none.
    """
    return Part(lines, Verdict.FAILED if lines else Verdict.PASSED)


def _modes(root: Path) -> dict[str, str]:
    """Read the git mode of every tracked file.

    Args:
        root: The repository's root.

    Returns:
        Each tracked path's mode, such as `100755`.
    """
    listing = subprocess.run(["git", "ls-files", "-s", "-z"], cwd=root, check=True, stdout=subprocess.PIPE).stdout
    modes = {}
    for entry in listing.split(b"\0"):
        if entry:
            head, _, path = entry.partition(b"\t")
            modes[os.fsdecode(path)] = head.split(b" ", 1)[0].decode()
    return modes


def _files(root: Path) -> Files:
    """Read the tracked shell files.

    Args:
        root: The repository's root.

    Returns:
        The files, decoded where they decode.
    """
    decoded = {path: _text.decode(root / path) for path in file_set(root)}
    texts = {path: text for path, text in decoded.items() if text is not None}
    dialects = {path: dialect(path, _shebang.read(root / path), text) for path, text in texts.items()}
    undecodable = tuple(path for path, text in decoded.items() if text is None)
    return Files(root, texts, undecodable, dialects, _modes(root))


def _toolchain_part(files: Files) -> Part:
    """Judge that bash is pinned once, to an exact version, in a root mise file.

    Args:
        files: The files.

    Returns:
        The part.
    """
    try:
        pins = _toolchain.mise_pins(files.root, BASH_PINS)
        others = (*_toolchain.image_pins(files.root, "bash"), *_toolchain.managers(files.root, "bash"))
    except _toolchain.Unreadable as unreadable:
        return Part((str(unreadable),), Verdict.NOT_JUDGED)
    return _passed_or_failed(_toolchain.one_pin(pins, others, BASH_PINS))


def _floor_part(files: Files) -> Part:
    """Judge that every file's EditorConfig properties hold the floor.

    Args:
        files: The files.

    Returns:
        The part.
    """
    return _passed_or_failed(
        tuple(f"{path}: .editorconfig lacks {line}" for path in files.texts for line in floor.missing(files.root, path))
    )


def _format_part(shfmt: Path, files: Files) -> Part:
    """Run shfmt in diff mode over the files it reads.

    Args:
        shfmt: The pinned shfmt.
        files: The files.

    Returns:
        The part: shfmt's own text under its header.
    """
    read = files.read()
    if not read:
        return Part((), Verdict.PASSED)
    done = subprocess.run(
        [str(shfmt), "-d", *floor.flags(), *read],
        cwd=files.root,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    text = tuple(done.stdout.splitlines()) if done.stdout else ()
    if done.returncode == 0:
        return Part(text, Verdict.PASSED)
    if done.returncode == 1:
        return Part(text, Verdict.FAILED)
    return Part((*text, f"not judged: {shfmt.name} exited {done.returncode}"), Verdict.NOT_JUDGED)


def _shellcheck(shellcheck: Path, cwd: Path, read: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
    """Run ShellCheck over files with the check's own options and none of the caller's.

    Args:
        shellcheck: The pinned shellcheck.
        cwd: The directory the paths are relative to.
        read: The files.

    Returns:
        The completed process, its standard output ShellCheck's `json1` document.
    """
    environment = {name: value for name, value in os.environ.items() if name != "SHELLCHECK_OPTS"}
    return subprocess.run(
        [str(shellcheck), *SHELLCHECK_COMMAND, *read],
        cwd=cwd,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )


def _comments(done: subprocess.CompletedProcess[str]) -> list[Mapping[str, Any]] | None:
    """Read the findings of a ShellCheck run.

    Args:
        done: The run.

    Returns:
        The `comments` of its `json1` document, or None when the document does not parse.
    """
    try:
        return json.loads(done.stdout)["comments"]
    except (ValueError, KeyError, TypeError):
        return None


def _covers(tree: Mapping[str, Any], line: int, count: int) -> tuple[int, ...]:
    """Find the lines a directive suppresses on.

    Args:
        tree: The file's `shfmt --to-json` document.
        line: The directive's line.
        count: The file's number of lines.

    Returns:
        Every line of the file for a directive before its first command, else the lines of the outermost statement
        that starts on the first line after the directive's, none when no statement follows.
    """
    statements = tree.get("Stmts", [])
    if statements and line < statements[0]["Pos"]["Line"]:
        return tuple(range(1, count + 1))
    following: list[Mapping[str, Any]] = []
    pending: list[Any] = [tree]
    while pending:
        node = pending.pop()
        if isinstance(node, dict):
            if "Cmd" in node and node["Pos"]["Line"] > line:
                following.append(node)
            pending.extend(node.values())
        elif isinstance(node, list):
            pending.extend(node)
    if not following:
        return ()
    start = min(node["Pos"]["Line"] for node in following)
    end = max(node["End"]["Line"] for node in following if node["Pos"]["Line"] == start)
    return tuple(range(start, end + 1))


def _tree(shfmt: Path, files: Files, path: str) -> Mapping[str, Any] | None:
    """Read one file through shfmt, under its own name.

    Args:
        shfmt: The pinned shfmt.
        files: The files.
        path: The file.

    Returns:
        shfmt's `--to-json` document, or None when shfmt cannot read the file.
    """
    done = subprocess.run(
        [str(shfmt), "--to-json", "--filename", path],
        input=files.texts[path],
        capture_output=True,
        text=True,
        check=False,
    )
    return json.loads(done.stdout) if done.returncode == 0 else None


def _stale(shellcheck: Path, shfmt: Path, files: Files) -> Part:
    """Find the `disable` directives that suppress no finding.

    Reruns ShellCheck over a copy of the files, under a temporary root with each path kept, in which every directive
    suppresses nothing.

    Args:
        shellcheck: The pinned shellcheck.
        shfmt: The pinned shfmt.
        files: The files.

    Returns:
        The part: one line per code that matches no finding on the lines its directive covers.
    """
    read = files.read()
    records = []
    for path in read:
        unexplained = set(directives.unexplained(files.texts[path]))
        tree = _tree(shfmt, files, path)
        count = _text.line_count(files.texts[path])
        for line, codes in directives.disables(files.texts[path]):
            if tree is not None and codes and line not in unexplained:
                records.append(_records.Record(path, line, _covers(tree, line, count), codes))
    if not records:
        return Part((), Verdict.PASSED)
    with tempfile.TemporaryDirectory() as directory:
        for path in read:
            target = Path(directory) / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(directives.blanked(files.texts[path]), encoding="utf-8")
        done = _shellcheck(shellcheck, Path(directory), read)
    comments = _comments(done) if done.returncode in {0, 1} else None
    if comments is None:
        return Part(
            (f"not judged: {shellcheck.name} exited {done.returncode} over the blanked copy",), Verdict.NOT_JUDGED
        )
    found = [(each["file"], each["line"], f"SC{each['code']}") for each in comments]
    return _passed_or_failed(
        tuple(
            f"{item.record.path}:{item.record.line}: {item.code} suppresses no finding"
            for item in _records.stale(records, found)
        )
    )


def _lint_part(shellcheck: Path, shfmt: Path, files: Files) -> Part:
    """Run ShellCheck, check each directive's reason, and find the directives that suppress nothing.

    Args:
        shellcheck: The pinned shellcheck.
        shfmt: The pinned shfmt.
        files: The files.

    Returns:
        The part.
    """
    read = files.read()
    if not read:
        return Part((), Verdict.PASSED)
    done = _shellcheck(shellcheck, files.root, read)
    comments = _comments(done) if done.returncode in {0, 1} else None
    if comments is None:
        return Part((f"not judged: {shellcheck.name} exited {done.returncode}",), Verdict.NOT_JUDGED)
    lines = [
        f"{each['file']}:{each['line']}:{each['column']}: {each['level']}: {each['message']} [SC{each['code']}]"
        for each in comments
    ]
    lines.extend(
        f"{path}:{line}: {DIRECTIVE_LINE}" for path in read for line in directives.unexplained(files.texts[path])
    )
    rerun = _stale(shellcheck, shfmt, files)
    if rerun.verdict is Verdict.NOT_JUDGED:
        return Part((*lines, *rerun.lines), Verdict.NOT_JUDGED)
    return _passed_or_failed((*lines, *rerun.lines))


def _length_part(files: Files) -> Part:
    """Judge that no file but a `.bats` file is over 100 lines.

    Args:
        files: The files.

    Returns:
        The part.
    """
    return _passed_or_failed(
        tuple(
            f"{path}: {_text.line_count(text)} lines, over {MAX_LINES} (SH-3)"
            for path, text in files.texts.items()
            if not path.endswith(".bats") and _text.line_count(text) > MAX_LINES
        )
    )


def _is_library(files: Files, path: str, run: frozenset[str]) -> bool:
    """Say whether a file is a library SH-5 does not hold to the `set` line.

    Args:
        files: The files.
        path: The file.
        run: The tracked `.sh` files a tracked command runs.

    Returns:
        True for a `.sh` file git does not record as executable that no tracked command runs.
    """
    return path.endswith(".sh") and files.modes.get(path) != EXECUTABLE_MODE and path not in run


def _set_line_part(shfmt: Path, files: Files) -> Part:
    """Judge that each script's first command is its dialect's `set` line.

    Args:
        shfmt: The pinned shfmt.
        files: The files.

    Returns:
        The part.
    """
    candidates = [path for path in files.read() if not path.endswith(".bats")]
    try:
        run = (
            library.run_files(_commands.commands(files.root), tuple(files.modes))
            if any(path.endswith(".sh") for path in candidates)
            else frozenset()
        )
    except _commands.Unparsed as unparsed:
        return Part((f"not judged: {unparsed.path}:{unparsed.line}: does not parse",), Verdict.NOT_JUDGED)
    lines = []
    for path in candidates:
        kind = files.dialects[path]
        tree = None if kind is None or _is_library(files, path, run) else _tree(shfmt, files, path)
        if tree is not None and kind is not None and not set_line.meets(tree, kind):
            lines.append(f"{path}: first command is not {SET_LINES[kind]} (SH-5)")
    return _passed_or_failed(tuple(lines))


def _line_length_part(files: Files) -> Part:
    """Judge LANG-7 over every decoded file.

    Args:
        files: The files.

    Returns:
        The part.
    """
    return _passed_or_failed(
        tuple(_text.long_line(path, number) for path, text in files.texts.items() for number in _text.long_lines(text))
    )


def _interpreter_part(files: Files) -> Part:
    """Judge each file's shebang: a shell that is bash or sh, and `#!/usr/bin/env bash` on an executable bash script.

    Args:
        files: The files.

    Returns:
        The part.
    """
    lines = []
    for path in files.texts:
        shebang = _shebang.read(files.root / path)
        if shebang is None:
            continue
        if not interpreter.judged(shebang.interpreter):
            lines.append(f"{path}: interpreter {shebang.interpreter} is not bash or sh (SH-2)")
        elif (
            shebang.interpreter == "bash"
            and files.modes.get(path) == EXECUTABLE_MODE
            and not interpreter.first_line_ok(shebang.line)
        ):
            lines.append(f"{path}: first line is not {interpreter.FIRST_LINE}: {shebang.line}")
    return _passed_or_failed(tuple(lines))


def _tree_part(
    shfmt: Path,
    files: Files,
    judge: Callable[[str, Mapping[str, Any]], tuple[str, ...]],
    extra: Callable[[str], str | None],
) -> Part:
    """Judge each file the pinned tools read through its shfmt tree.

    Args:
        shfmt: The pinned shfmt.
        files: The files.
        judge: The rule, over a path and its tree, giving the lines to print.
        extra: A rule over a path alone, giving one more line or None.

    Returns:
        The part.
    """
    lines = []
    for path in files.read():
        tree = _tree(shfmt, files, path)
        if tree is not None:
            lines.extend(judge(path, tree))
        more = extra(path)
        if more is not None:
            lines.append(more)
    return _passed_or_failed(tuple(lines))


def _guide_part(shfmt: Path, files: Files) -> Part:
    """Judge the guide's decidable rules and that no executable file has a `.sh` suffix.

    Args:
        shfmt: The pinned shfmt.
        files: The files.

    Returns:
        The part.
    """

    def judge(path: str, tree: Mapping[str, Any]) -> tuple[str, ...]:
        """Print a file's guide problems.

        Args:
            path: The file.
            tree: Its shfmt document.

        Returns:
            One line per problem.
        """
        return tuple(f"{path}:{line}: {message}" for line, message in guide.problems(tree, files.texts[path]))

    def suffix(path: str) -> str | None:
        """Print the line for an executable file with a `.sh` suffix.

        Args:
            path: The file.

        Returns:
            The line, or None.
        """
        if path.endswith(".sh") and files.modes.get(path) == EXECUTABLE_MODE:
            return f"{path}: an executable file with a .sh suffix (SH-1)"
        return None

    return _tree_part(shfmt, files, judge, suffix)


def _complexity_part(shfmt: Path, files: Files) -> Part:
    """Judge that no function counts above 15.

    Args:
        shfmt: The pinned shfmt.
        files: The files.

    Returns:
        The part.
    """

    def judge(path: str, tree: Mapping[str, Any]) -> tuple[str, ...]:
        """Print each function above the limit.

        Args:
            path: The file.
            tree: Its shfmt document.

        Returns:
            One line per function.
        """
        return tuple(
            f"{path}:{line}: {name} counts {count}, above {complexity.LIMIT} (LANG-6)"
            for name, line, count in complexity.counts(tree)
            if count > complexity.LIMIT
        )

    return _tree_part(shfmt, files, judge, lambda _path: None)


def _inline_part(bodies: tuple[_commands.Body, ...] | None, unparsed: _commands.Unparsed | None) -> Part:
    """Judge SH-7 over every recipe and step body.

    Args:
        bodies: The bodies, or None when one could not be read.
        unparsed: The body that could not be read.

    Returns:
        The part.
    """
    if bodies is None and unparsed is not None:
        return Part((f"not judged: {unparsed.path}:{unparsed.line}: does not parse",), Verdict.NOT_JUDGED)
    return _passed_or_failed(
        tuple(f"{body.path}:{line}: {form}" for body in bodies or () for line, form in inline.failures(body))
    )


def _bodies(root: Path) -> tuple[tuple[_commands.Body, ...] | None, _commands.Unparsed | None]:
    """Read the recipe and step bodies.

    Args:
        root: The repository's root.

    Returns:
        The bodies, or None and the body that could not be read.
    """
    try:
        return _commands.bodies(root), None
    except _commands.Unparsed as unparsed:
        return None, unparsed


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
        NOTHING_TO_JUDGE for a repository with no shell file and no recipe or step body, NOT_JUDGED if a part could
        not judge, FAILED if any part failed, else PASSED.
    """
    root = Path.cwd()
    shfmt = _mise.executable(NAME, tool="aqua:mvdan/sh", binary="shfmt")
    shellcheck = _mise.executable(NAME, tool="aqua:koalaman/shellcheck", binary="shellcheck")
    files = _files(root)
    bodies, unparsed = _bodies(root)
    if not files.texts and not files.undecodable and bodies == ():
        print(NOTHING)
        return Verdict.NOTHING_TO_JUDGE
    not_run = Part((NOT_RUN,), Verdict.PASSED)
    present = bool(files.texts or files.undecodable)
    rules: tuple[tuple[str, Callable[[], Part]], ...] = (
        ("toolchain", lambda: _toolchain_part(files)),
        ("floor", lambda: _floor_part(files)),
        ("format", lambda: _format_part(shfmt, files)),
        ("lint", lambda: _lint_part(shellcheck, shfmt, files)),
        ("length", lambda: _length_part(files)),
        ("set line", lambda: _set_line_part(shfmt, files)),
        ("line length", lambda: _line_length_part(files)),
        ("utf-8", lambda: _passed_or_failed(tuple(_text.not_utf8(path) for path in files.undecodable))),
        ("interpreter", lambda: _interpreter_part(files)),
        ("guide", lambda: _guide_part(shfmt, files)),
        ("complexity", lambda: _complexity_part(shfmt, files)),
    )
    verdicts = [_print(name, rule() if present else not_run) for name, rule in rules]
    verdicts.append(_print("inline", _inline_part(bodies, unparsed)))
    if Verdict.NOT_JUDGED in verdicts:
        return Verdict.NOT_JUDGED
    return Verdict.FAILED if Verdict.FAILED in verdicts else Verdict.PASSED
