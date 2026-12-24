"""SH-5's read of a file's first command, over shfmt's tree."""

from collections.abc import Mapping
from typing import Any, cast

SET_LINES = {"bash": ("set", "-euo", "pipefail"), "sh": ("set", "-eu")}


def _literal(word: Mapping[str, Any]) -> str | None:
    """Read a word that is one literal part.

    Args:
        word: One word of a `CallExpr`.

    Returns:
        The literal, or None for a word of more than one part or of another type.
    """
    parts = word["Parts"]
    if len(parts) != 1 or parts[0]["Type"] != "Lit":
        return None
    return parts[0]["Value"]


def meets(tree: Mapping[str, object], dialect: str) -> bool:
    """Say whether a file's first top-level command is its dialect's `set` line.

    Args:
        tree: The file's `shfmt --to-json` document.
        dialect: `bash`, which needs `set -euo pipefail`, or `sh`, which needs `set -eu`.

    Returns:
        True when the first top-level statement is a call whose words are the dialect's line, each a single literal.
    """
    statements = cast("list[Any]", tree.get("Stmts", []))
    if not statements:
        return False
    command = statements[0].get("Cmd")
    if command is None or command["Type"] != "CallExpr" or command.get("Assigns"):
        return False
    return tuple(_literal(word) for word in command["Args"]) == SET_LINES[dialect]
