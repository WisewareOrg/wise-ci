"""Reads what the sanitizers left: AddressSanitizer's logs, and the flags the measured objects were compiled with."""

import re
from collections.abc import Collection, Mapping
from pathlib import Path

_ERROR = re.compile(r"ERROR: AddressSanitizer: (?P<kind>.*?)(?: on |$)")
_FRAME = re.compile(r"\s*#\d+ 0x[0-9a-f]+ in .* (?P<path>\S+?):(?P<line>\d+)(?::\d+)?")
_SANITIZE = re.compile(r"(?:^|\s)-fsanitize=(\S+)")
_RECOVER = "-fno-sanitize-recover=all"


def _tracked(path: str, root: Path, tracked: Collection[str]) -> str | None:
    """Name a frame's file as the repository does.

    Args:
        path: The path as the report wrote it.
        root: The repository's root.
        tracked: The repository's tracked files.

    Returns:
        The repository-relative path when the path is absolute, lies under the root and is tracked, else None.
    """
    if not path.startswith("/"):
        return None
    try:
        relative = Path(path).resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None
    return relative if relative in tracked else None


def _line(text: str, root: Path, tracked: Collection[str]) -> str | None:
    """Read one report as a line: where it happened and what it was.

    Args:
        text: The log's text.
        root: The repository's root.
        tracked: The repository's tracked files.

    Returns:
        `<location>: AddressSanitizer: <kind>`, the location being the first frame of the report's own stack that is
        in a tracked file, else its first frame as written, and `AddressSanitizer: <kind>` alone for a report with no
        frame; None when the text holds no report.
    """
    lines = text.splitlines()
    start = next((at for at, line in enumerate(lines) if _ERROR.search(line)), None)
    if start is None:
        return None
    kind = _ERROR.search(lines[start])
    assert kind is not None
    frames: list[tuple[str, str]] = []
    for line in lines[start + 1 :]:
        found = _FRAME.fullmatch(line)
        if found:
            frames.append((found["path"], found["line"]))
        elif frames and not line.strip().startswith("#"):
            break
    named = next(((name, number) for path, number in frames if (name := _tracked(path, root, tracked))), None)
    place = named or (frames[0] if frames else None)
    where = f"{place[0]}:{place[1]}: " if place else ""
    return f"{where}AddressSanitizer: {kind['kind']}"


def _no_report(text: str) -> str:
    """Read a log that holds no report as a line.

    Args:
        text: The log's text.

    Returns:
        `an AddressSanitizer log holds no report: <its last non-blank line, as written>`, or the words alone when the
        log has no non-blank line.
    """
    last = next((line for line in reversed(text.splitlines()) if line.strip()), None)
    base = "an AddressSanitizer log holds no report"
    return base if last is None else f"{base}: {last}"


def reports(directory: Path, root: Path, tracked: Collection[str]) -> tuple[str, ...]:
    """Read each AddressSanitizer log the run wrote.

    Args:
        directory: The directory the logs were written to, as `asan.<pid>` files.
        root: The repository's root.
        tracked: The repository's tracked files.

    Returns:
        One line for each log, in the order of the files' names; a log holding no report reads
        `an AddressSanitizer log holds no report: <its last non-blank line>`, or without the colon and line when it has
        none.
    """
    found: list[str] = []
    for path in sorted(directory.glob("asan.*"), key=lambda each: each.name):
        text = path.read_text(encoding="utf-8", errors="replace")
        found.append(_line(text, root, tracked) or _no_report(text))
    return tuple(found)


def unsanitized(producers: Mapping[str, str]) -> tuple[str, ...]:
    """Name each source whose compile did not carry the sanitizers the measured build must.

    Args:
        producers: Each product source's repository-relative path and the `DW_AT_producer` string of its unit.

    Returns:
        `<source>: built without the sanitizers` for each producer that does not name `-fsanitize=` with both `address`
        and `undefined`, or does not name `-fno-sanitize-recover=all`, in path order.
    """
    lines = []
    for source in sorted(producers):
        producer = producers[source]
        kinds = {kind for named in _SANITIZE.findall(producer) for kind in named.split(",")}
        if not {"address", "undefined"} <= kinds or _RECOVER not in producer.split():
            lines.append(f"{source}: built without the sanitizers")
    return tuple(lines)
