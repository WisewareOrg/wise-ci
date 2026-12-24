"""Reads Doxygen's XML for the declarations in tracked headers that carry no description (CXX-5)."""

import xml.etree.ElementTree as ET
from collections.abc import Collection, Iterator
from pathlib import Path

_UNDOCUMENTED = " is undocumented (CXX-5)"
_SKIPPED_COMPOUNDS = frozenset({"file", "dir"})


def undocumented(xml: Path, headers: Collection[str]) -> tuple[str, ...]:
    """Find the compounds, members and enumerators with neither a brief nor a detailed description.

    Args:
        xml: Doxygen's XML output directory, whose `index.xml` lists the compound files.
        headers: The tracked headers, repository-relative, whose declarations are judged.

    Returns:
        One `<file>:<line>: <name> is undocumented (CXX-5)` line per distinct file, line and name, sorted by them.
    """
    found: set[tuple[str, int, str]] = set()
    for compound in _compounds(xml):
        found.update(entry for entry in _declarations(compound) if entry[0] in headers)
    return tuple(f"{file}:{line}: {name}{_UNDOCUMENTED}" for file, line, name in sorted(found))


def _compounds(xml: Path) -> Iterator[ET.Element]:
    """Read each compound file the index lists.

    Args:
        xml: Doxygen's XML output directory.

    Yields:
        ET.Element: Each `<compounddef>`.
    """
    index = ET.parse(xml / "index.xml").getroot()  # noqa: S314 -- Doxygen's own output, in a temporary directory
    for listed in index.iter("compound"):
        document = ET.parse(xml / f"{listed.get('refid')}.xml").getroot()  # noqa: S314 -- as above
        yield from document.iter("compounddef")


def _declarations(compound: ET.Element) -> Iterator[tuple[str, int, str]]:
    """Find the undocumented declarations of one compound.

    Args:
        compound: A `<compounddef>`.

    Yields:
        tuple[str, int, str]: The file, line and name of each compound, member or enumerator with no description.
    """
    kind = compound.get("kind")
    scope = (compound.findtext("compoundname") or "").strip()
    if kind not in _SKIPPED_COMPOUNDS:
        yield from _entry(compound, scope)
    prefix = "" if kind == "file" else f"{scope}::"
    for member in compound.iter("memberdef"):
        name = f"{prefix}{(member.findtext('name') or '').strip()}"
        yield from _entry(member, name)
        if member.get("kind") == "enum":
            for value in member.findall("enumvalue"):
                value_name = f"{name}::{(value.findtext('name') or '').strip()}"
                yield from _entry(value, value_name, located=member)


def _entry(element: ET.Element, name: str, located: ET.Element | None = None) -> Iterator[tuple[str, int, str]]:
    """Name an element when it is located in a file at a line and describes nothing.

    Args:
        element: A `<compounddef>`, `<memberdef>` or `<enumvalue>`.
        name: The name to report it by.
        located: The element whose `<location>` stands for this one, when it has none of its own.

    Yields:
        tuple[str, int, str]: The file, line and name, or nothing when the element is described or has no line.
    """
    location = (located if located is not None else element).find("location")
    if location is None or location.get("line") is None:
        return
    descriptions = (element.find(tag) for tag in ("briefdescription", "detaileddescription"))
    if any("".join(found.itertext()).strip() for found in descriptions if found is not None):
        return
    yield location.get("file") or "", int(location.get("line") or 0), name
