"""Reads govulncheck's JSON stream into findings."""

import json
from typing import Any

from wise_ci._audit import Finding


def _objects(report: bytes) -> list[dict[str, Any]]:
    """Split govulncheck's stream into its JSON objects.

    Args:
        report: The stream's bytes, one pretty-printed JSON object after another.

    Returns:
        The objects in stream order.

    Raises:
        ValueError: When the bytes are not a run of JSON objects.
    """
    text = report.decode()
    decoder = json.JSONDecoder()
    objects = []
    place = 0
    while True:
        while place < len(text) and text[place].isspace():
            place += 1
        if place >= len(text):
            return objects
        document, place = decoder.raw_decode(text, place)
        if not isinstance(document, dict):
            raise ValueError("a stream object is not an object")
        objects.append(document)


def findings(report: bytes, where: str) -> tuple[Finding, ...] | None:
    """Read the findings of a govulncheck stream.

    Every class of finding (module, package and function) is a finding.

    Args:
        report: The stream's bytes.
        where: The module's `go.mod` the stream was made for.

    Returns:
        One finding for each `finding` object, in stream order, its package the module of its first trace frame and
        its ID and aliases from the `osv` object of that ID; None when the stream does not parse or holds no `config`
        object.
    """
    try:
        objects = _objects(report)
        if not any("config" in each for each in objects):
            return None
        osvs = {each["osv"]["id"]: each["osv"] for each in objects if "osv" in each}
        return tuple(
            Finding(
                where,
                each["finding"]["trace"][0]["module"],
                each["finding"]["osv"],
                frozenset(osvs[each["finding"]["osv"]].get("aliases", [])),
            )
            for each in objects
            if "finding" in each
        )
    except (ValueError, KeyError, TypeError, IndexError):
        return None
