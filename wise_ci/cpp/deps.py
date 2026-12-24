"""Reads compile dependency lists and decides which tracked C and C++ files are flight code by their own compile."""

import re
import subprocess
import tempfile
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path

from wise_ci.cpp.warnings import Entry

_PATH = re.compile(r"(?:\\ |\S)+")


def parse(text: str) -> tuple[Path, ...]:
    """Read a make-format dependency file.

    Args:
        text: The file's text: `<target>: <path> ...`, broken over backslash-newline lines, spaces escaped.

    Returns:
        The paths after the target's colon, in order.
    """
    _, _, listed = text.replace("\\\n", " ").partition(":")
    return tuple(Path(word.replace("\\ ", " ")) for word in _PATH.findall(listed))


def on_fprime(deps: Collection[Path]) -> bool:
    """Tell whether a dependency lies under F´'s framework directory.

    Args:
        deps: A compile's dependency list.

    Returns:
        Whether one lies under a directory holding both `cmake/FPrime.cmake` and `Fw/`.
    """
    directories = {parent for dependency in deps for parent in dependency.parents}
    return any((top / "cmake" / "FPrime.cmake").is_file() and (top / "Fw").is_dir() for top in directories)


def host(header: Path, entries: Sequence[Entry]) -> Entry:
    """Pick the entry whose arguments a header is preprocessed under.

    Args:
        header: The header, absolute.
        entries: The candidate entries, in database order.

    Returns:
        The entry whose source shares the longest directory prefix with the header; the first of a tie.
    """
    return max(entries, key=lambda entry: _shared(header.parent, entry.file.parent))


def _shared(first: Path, second: Path) -> int:
    """Count the leading directories two paths share.

    Args:
        first: One absolute directory.
        second: Another.

    Returns:
        How many leading path parts are equal.
    """
    count = 0
    for left, right in zip(first.parts, second.parts, strict=False):
        if left != right:
            break
        count += 1
    return count


def header(header: Path, entry: Entry) -> tuple[Path, ...] | None:
    """Preprocess a header alone, as the one-line unit that includes it, under an entry's arguments.

    Args:
        header: The header, absolute.
        entry: The entry whose compiler and arguments the unit is preprocessed under.

    Returns:
        The unit's dependency list, or None when the preprocess exits non-zero.
    """
    with tempfile.TemporaryDirectory() as scratch:
        listing = Path(scratch) / "unit.d"
        command = [*_kept(entry), "-x", "c++", "-M", "-MF", str(listing), "-"]
        done = subprocess.run(
            command,
            cwd=entry.directory,
            input=f'#include "{header}"\n',
            text=True,
            capture_output=True,
            check=False,
        )
        return parse(listing.read_text(encoding="utf-8")) if done.returncode == 0 else None


def _kept(entry: Entry) -> list[str]:
    """Drop from an entry's arguments what the header's unit replaces.

    Args:
        entry: The entry.

    Returns:
        The arguments without `-o` and its value and the entry's own source, which standard input replaces.
    """
    kept: list[str] = []
    arguments = iter(entry.arguments)
    for argument in arguments:
        if argument == "-o":
            next(arguments, None)
        elif entry.directory / argument != entry.file:
            kept.append(argument)
    return kept


def lists(entries: Sequence[Entry]) -> dict[Path, tuple[Path, ...]]:
    """Preprocess each entry for its dependency list, so its compile can carry the flags its list decides.

    Each entry runs its own arguments less `-o` and its argument, then `-M -MF <temporary file>`, in its `directory`:
    the trailing `-MF` wins over an entry's own.

    Args:
        entries: The entries, in database order.

    Returns:
        Each entry's source and its dependency list as the compiler wrote it. A source an earlier entry already listed
        is not preprocessed again, and an entry whose preprocess cannot run or exits non-zero is left out.
    """
    found: dict[Path, tuple[Path, ...]] = {}
    for entry in entries:
        if entry.file in found:
            continue
        with tempfile.TemporaryDirectory() as scratch:
            listing = Path(scratch) / "entry.d"
            arguments = iter(entry.arguments)
            command: list[str] = []
            for argument in arguments:
                if argument == "-o":
                    next(arguments, None)
                else:
                    command.append(argument)
            try:
                done = subprocess.run(
                    [*command, "-M", "-MF", str(listing)],
                    cwd=entry.directory,
                    capture_output=True,
                    check=False,
                )
            except OSError:
                continue
            if done.returncode == 0:
                found[entry.file] = parse(listing.read_text(encoding="utf-8"))
    return found


def flight(
    root: Path,
    entries: Sequence[Entry],
    deps: Mapping[Path, tuple[Path, ...]],
    headers: Mapping[Path, tuple[Path, ...]],
    test: Collection[str],
) -> frozenset[str]:
    """Find the tracked files that are flight code, each by its own compile and its own path.

    Args:
        root: The repository's root.
        entries: The databases' entries.
        deps: Each entry's source and its dependency list.
        headers: Each tracked header and the dependency list of its own one-line unit.
        test: The repository-relative paths that are test code by name.

    Returns:
        The repository-relative POSIX paths of the sources and headers that are flight code.
    """
    resolved = root.resolve()
    candidates = [(entry.file, deps.get(entry.file, ())) for entry in entries]
    candidates += list(headers.items())
    found: set[str] = set()
    for file, listed in candidates:
        try:
            name = file.resolve().relative_to(resolved).as_posix()
        except ValueError:
            continue
        if name not in test and on_fprime(listed) and not _binding(listed):
            found.add(name)
    return frozenset(found)


def _binding(listed: Collection[Path]) -> bool:
    """Tell whether a dependency list reads a Python binding.

    Args:
        listed: A compile's dependency list.

    Returns:
        Whether it holds `Python.h` or a header under a `pybind11` directory.
    """
    return any(dependency.name == "Python.h" or "pybind11" in dependency.parent.parts for dependency in listed)
