"""The one JUnit reader: the cases of a report, each with its outcome."""

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Literal, NamedTuple

NOT_READ = "not judged: the JUnit report is missing, does not parse or holds no test case"
_OUTCOMES: dict[str, Literal["failed", "error", "skipped"]] = {
    "failure": "failed",
    "error": "error",
    "skipped": "skipped",
}


class Case(NamedTuple):
    """One `<testcase>` of a report.

    Attributes:
        name: The `classname` and `name` joined by `::` when both are written, else the `name`.
        outcome: What the case's first `<failure>`, `<error>` or `<skipped>` child says, else `passed`.
        file: The `file` attribute, which GoogleTest writes and CTest and pytest do not, or None.
    """

    name: str
    outcome: Literal["passed", "failed", "error", "skipped"]
    file: str | None


def _parse(path: Path) -> ET.Element | None:
    """Parse a report.

    Args:
        path: The report.

    Returns:
        The root element, or None when the file is missing or does not parse.
    """
    try:
        return ET.parse(path).getroot()  # noqa: S314 -- a report the check's own tool wrote, in a temporary directory
    except (OSError, ET.ParseError):
        return None


def read(path: Path) -> tuple[Case, ...] | None:
    """Read the cases of a JUnit report, each `<testcase>` under any depth of `<testsuites>` and `<testsuite>`.

    Args:
        path: The report.

    Returns:
        The cases in document order, or None when the file is missing, does not parse or holds no `<testcase>`.
    """
    root = _parse(path)
    if root is None:
        return None
    cases = tuple(_case(element) for element in root.iter("testcase"))
    return cases or None


def property(path: Path, name: str) -> str | None:
    """Read a testsuite property of a JUnit report.

    Args:
        path: The report.
        name: The property's name.

    Returns:
        The value of the first `<property>` of that name, or None when there is none or the file is missing or does
        not parse.
    """
    root = _parse(path)
    if root is None:
        return None
    return next((item.get("value") for item in root.iter("property") if item.get("name") == name), None)


def _case(element: ET.Element) -> Case:
    """Read one `<testcase>`.

    Args:
        element: The element.

    Returns:
        The case.
    """
    classname = element.get("classname")
    name = element.get("name", "")
    outcome = next((_OUTCOMES[child.tag] for child in element if child.tag in _OUTCOMES), "passed")
    return Case(f"{classname}::{name}" if classname and name else name, outcome, element.get("file"))
