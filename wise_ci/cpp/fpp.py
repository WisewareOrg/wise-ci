"""Reads `fpp-locate-defs` and judges the F´ style guide's FPP forms: Pascal case and the module directory structure."""

import re
from collections.abc import Sequence
from pathlib import PurePosixPath
from typing import NamedTuple

_LOCATE = re.compile(r'locate (.+?) (\S+) at "(.*)"')
_PASCAL = re.compile(r"[A-Z][A-Za-z0-9]*")
_JUDGED = frozenset({"component", "port", "type", "topology"})


class FppOutput(ValueError):  # noqa: N818 -- the design names it so
    """A line of `fpp-locate-defs` output of a shape the reader does not know.

    Attributes:
        line: The line, verbatim.
    """

    line: str

    def __init__(self, line: str) -> None:
        """Hold the line.

        Args:
            line: The line, verbatim.
        """
        super().__init__(f"fpp-locate-defs printed a line of another shape: {line}")
        self.line = line


class Definition(NamedTuple):
    """One definition `fpp-locate-defs` located.

    Attributes:
        kind: What it defines: `component`, `port`, `type`, `instance`, `constant`, `state machine` or another.
        name: The qualified name's segments.
        path: The file that holds it.
    """

    kind: str
    name: tuple[str, ...]
    path: PurePosixPath


def definitions(text: str) -> tuple[Definition, ...]:
    """Read the lines of `fpp-locate-defs`.

    Args:
        text: The tool's standard output.

    Returns:
        One definition per `locate <kind> <qualified name> at "<path>"` line, blank lines skipped.

    Raises:
        FppOutput: When a line that is not blank has another shape, with no partial result.
    """
    found: list[Definition] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        matched = _LOCATE.fullmatch(line)
        if matched is None:
            raise FppOutput(line)
        found.append(Definition(matched[1], tuple(matched[2].split(".")), PurePosixPath(matched[3])))
    return tuple(found)


def topologies(ast: str) -> frozenset[tuple[str, ...]]:
    """Read the qualified names of the topologies in the abstract syntax tree `fpp-syntax -a` prints.

    Args:
        ast: The tool's standard output for one file.

    Returns:
        Each `def topology`'s identifier, qualified by the `def module` identifiers it is indented under.
    """
    modules: list[tuple[int, str | None]] = []
    pending: tuple[int, tuple[str, ...]] | None = None
    found: set[tuple[str, ...]] = set()
    for line in ast.splitlines():
        text = line.strip()
        indent = len(line) - len(line.lstrip())
        if text.startswith("ident ") and pending is not None and indent == pending[0] + 2:
            found.add((*pending[1], text.removeprefix("ident ")))
            pending = None
            continue
        if text.startswith("ident ") and modules and modules[-1][1] is None and indent == modules[-1][0] + 2:
            modules[-1] = (modules[-1][0], text.removeprefix("ident "))
            continue
        if not text:
            continue
        while modules and modules[-1][0] >= indent:
            modules.pop()
        pending = None
        if text == "def module":
            modules.append((indent, None))
        elif text == "def topology":
            pending = (indent, tuple(name for _, name in modules if name is not None))
    return frozenset(found)


def _layout(definition: Definition) -> tuple[str, ...]:
    """Give the directories the guide places a definition's file in.

    Args:
        definition: A component, port, type or topology.

    Returns:
        The trailing directories of its file's path.
    """
    package, name = definition.name[0], definition.name[-1]
    if definition.kind == "port":
        return (package, "Ports", name)
    if definition.kind == "type":
        return (package, "Types", name)
    if definition.kind == "component":
        return (package, name)
    return ("Top",)


def failures(found: Sequence[Definition]) -> tuple[str, ...]:
    """Judge each component, port, type and topology against the guide's Pascal case and layout.

    Args:
        found: The definitions `fpp-locate-defs` gave.

    Returns:
        One line per failure, in definition order, each naming the file and the definition.
    """
    components = {definition.name for definition in found if definition.kind == "component"}
    lines: list[str] = []
    for definition in found:
        if definition.kind not in _JUDGED:
            continue
        dotted = ".".join(definition.name)
        subject = f"{definition.path}: {definition.kind} {dotted}"
        segments = definition.name[:-1] if definition.kind == "topology" else definition.name
        lines += [
            f'{subject}: "{segment}" is not Pascal case' for segment in segments if not _PASCAL.fullmatch(segment)
        ]
        if definition.kind == "type" and definition.name[:-1] in components:
            continue
        expected = _layout(definition)
        if definition.path.parent.parts[-len(expected) :] != expected:
            lines.append(f"{subject} is not in {'/'.join(expected)}/")
    return tuple(lines)
