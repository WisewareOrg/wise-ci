"""Reads the advisories a repository records in `wise-ci.toml` for pip-audit's ignore option."""

import sys
import tomllib
from pathlib import Path
from typing import Any

FIELDS = ("advisory", "package", "reason")


def recorded(config: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Read the `[[advisory]]` entries of a parsed `wise-ci.toml`.

    Args:
        config: The parsed file.

    Returns:
        The advisories of the entries that hold every field, and one message for each field an entry lacks, which is a
        field that is absent, not a string or blank, and one for an advisory holding whitespace.
    """
    entries = config.get("advisory", [])
    if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
        return [], ["wise-ci.toml: `advisory` is not an array of tables, `[[advisory]]`"]
    advisories: list[str] = []
    refused: list[str] = []
    for number, entry in enumerate(entries, 1):
        lacking = [field for field in FIELDS if not isinstance(entry.get(field), str) or not entry[field].strip()]
        refused += [
            f"wise-ci.toml: `[[advisory]]` entry {number} ({entry.get('advisory') or 'unnamed'}) has no `{field}`"
            for field in lacking
        ]
        if not lacking and any(character.isspace() for character in entry["advisory"]):
            refused.append(
                f"wise-ci.toml: `[[advisory]]` entry {number} ({entry['advisory']!r}) names more than one id"
            )
        elif not lacking:
            advisories.append(entry["advisory"])
    return advisories, refused


def main() -> int:
    """Print each recorded advisory on a line, from the `wise-ci.toml` of the working directory.

    Returns:
        0, or 1 after naming on stderr each field a record lacks.
    """
    path = Path("wise-ci.toml")
    advisories, refused = recorded(tomllib.loads(path.read_text()) if path.is_file() else {})
    for message in refused:
        print(message, file=sys.stderr)
    if refused:
        return 1
    for advisory in advisories:
        print(advisory)
    return 0
