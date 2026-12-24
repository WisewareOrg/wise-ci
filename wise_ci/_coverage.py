"""What the coverage checks share: stated locations, the words of a path, test code and the form of a finding."""

import fnmatch
import os
import re
import subprocess
from collections.abc import Collection, Sequence
from pathlib import Path, PurePosixPath
from typing import Literal, NamedTuple

TEST_WORDS = frozenset({"mock", "mocks", "test", "tests", "testing", "fixture", "fixtures"})
Kind = Literal["absent", "line", "branch", "system"]
_WORD_BOUNDARY = re.compile(r"[/._-]|(?<=[a-z])(?=[A-Z])")
_ABSENT = "absent from the coverage report (not built or not loaded in the measured run)"


class Unreached(NamedTuple):
    """One finding of a coverage report.

    Attributes:
        path: The file's repository-relative path.
        kind: `absent` for a file of the population not in the report, `line` and `branch` for a count of 0, and
            `system` for a file of the system tier counted above 0.
        where: The line number or the branch label, and `""` for `absent` and `system`.
    """

    path: str
    kind: Kind
    where: str


class Locations(NamedTuple):
    """The files under a check's stated locations.

    Attributes:
        files: The tracked files under every entry that git could judge.
        failed: One message for each entry that holds no tracked file, naming the entry.
        not_judged: One message for each entry git could not judge, naming the entry.
    """

    files: frozenset[str]
    failed: tuple[str, ...]
    not_judged: tuple[str, ...]


def describe(item: Unreached) -> str:
    """Print a finding, the one form for every coverage check.

    Args:
        item: The finding.

    Returns:
        The line.
    """
    match item.kind:
        case "absent":
            return f"{item.path}: {_ABSENT}"
        case "line":
            return f"{item.path}:{item.where}: line not reached"
        case "branch":
            return f"{item.path}: branch {item.where} not taken"
        case "system":
            return f"{item.path}: a system-tier file ran in the measured run"


def locations(root: Path, system: Sequence[str]) -> Locations:
    """List the tracked files under each stated location, as `git --literal-pathspecs ls-files --error-unmatch` does.

    Args:
        root: The repository's root.
        system: The stated entries, literal repository paths of files or directories.

    Returns:
        The files of every entry git could judge, and a message for each entry that holds no tracked file (git exits
        1) or that git could not judge, such as one outside the repository (any other status).
    """
    files: set[str] = set()
    failed: list[str] = []
    not_judged: list[str] = []
    for entry in system:
        done = subprocess.run(
            ["git", "--literal-pathspecs", "ls-files", "-z", "--error-unmatch", "--", entry],
            cwd=root,
            check=False,
            capture_output=True,
        )
        if done.returncode == 0:
            files.update(os.fsdecode(name) for name in done.stdout.split(b"\0") if name)
        elif done.returncode == 1:
            failed.append(f"{entry}: no tracked file at this location")
        else:
            reason = os.fsdecode(done.stderr).strip().splitlines()[0] if done.stderr.strip() else "no reason given"
            not_judged.append(f"{entry}: git could not judge this location (exited {done.returncode}): {reason}")
    return Locations(frozenset(files), tuple(failed), tuple(not_judged))


def words(path: str) -> tuple[str, ...]:
    """Split a path into its lower-cased words.

    Args:
        path: The path.

    Returns:
        The words, split at `/`, `.`, `_` and `-` and before an upper-case letter that follows a lower-case one,
        empty words dropped.
    """
    return tuple(word.lower() for word in _WORD_BOUNDARY.split(path) if word)


def test_code(paths: Collection[str], names: Collection[str], product: Collection[str]) -> frozenset[str]:
    """Pick the test code out of a set of tracked paths, by their names alone.

    A path is test code when its basename matches one of `names`; else it is product code when it is in `product`;
    else it is test code when a word of its path is in `TEST_WORDS`.

    Args:
        paths: The tracked paths.
        names: The language's test postfixes and framework file, as `fnmatch` patterns.
        product: The files under the repository's stated product locations.

    Returns:
        The paths that are test code.
    """
    return frozenset(
        path
        for path in paths
        if any(fnmatch.fnmatchcase(PurePosixPath(path).name, name) for name in names)
        or (path not in product and not TEST_WORDS.isdisjoint(words(path)))
    )
