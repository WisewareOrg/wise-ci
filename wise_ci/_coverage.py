"""What the coverage checks share: stated locations, the words of a path, test code and the form of a finding."""

import fnmatch
import os
import re
import subprocess
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Literal, NamedTuple

TEST_WORDS = frozenset({"mock", "mocks", "test", "tests", "testing", "fixture", "fixtures"})
Kind = Literal["absent", "line", "branch", "system"]
_WORD_BOUNDARY = re.compile(r"[/._-]|(?<=[a-z])(?=[A-Z])")
_FORMS: dict[Kind, str] = {
    "absent": "{path}: absent from the coverage report (not built or not loaded in the measured run)",
    "line": "{path}:{where}: line not reached",
    "branch": "{path}: branch {where} not taken",
    "system": "{path}: a system-tier file ran in the measured run",
}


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


class FileReach(NamedTuple):
    """What a coverage tool reports of one file, in one neutral shape.

    Attributes:
        lines: A line number to its count; where a tool reports several blocks or statements starting on one line,
            the adapter keeps their minimum.
        branches: A branch label to its count.
    """

    lines: Mapping[int, int]
    branches: Mapping[str, int]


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


def unreached(
    report: Mapping[str, FileReach], population: Collection[str], system: Collection[str]
) -> tuple[Unreached, ...]:
    """Find what a coverage report leaves unreached in the population, and what it reaches of the system tier.

    Args:
        report: Each reported file's counts.
        population: The product files, each of which must be reached.
        system: The system-tier files, none of which may be.

    Returns:
        In path order, each file's items in the report's order: `absent` for a file of the population not in the
        report, `line` and `branch` for each count of 0 with the lines first, and `system` for a file of the system
        tier with any count above 0.
    """
    nothing = FileReach({}, {})
    by_path: dict[str, list[Unreached]] = {
        path: [Unreached(path, "system", "")]
        for path in system
        if path not in population and any(count > 0 for count in _counts(report.get(path, nothing)))
    }
    for path in population:
        reached = report.get(path)
        by_path[path] = (
            [Unreached(path, "absent", "")]
            if reached is None
            else [
                *(Unreached(path, "line", str(line)) for line, count in reached.lines.items() if count == 0),
                *(Unreached(path, "branch", label) for label, count in reached.branches.items() if count == 0),
            ]
        )
    return tuple(item for path in sorted(by_path) for item in by_path[path])


def _counts(reached: FileReach) -> list[int]:
    """List every count of a file's report.

    Args:
        reached: The file's report.

    Returns:
        Its line counts, then its branch counts.
    """
    return [*reached.lines.values(), *reached.branches.values()]


def describe(item: Unreached) -> str:
    """Print a finding, the one form for every coverage check.

    Args:
        item: The finding.

    Returns:
        The line.
    """
    return _FORMS[item.kind].format(path=item.path, where=item.where)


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
