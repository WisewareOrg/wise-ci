"""LANG-6's count for shell: one plus each decision a function holds, read from shfmt's tree."""

from collections.abc import Iterator, Mapping
from typing import Any, cast

LOOPS = frozenset({"ForClause", "WhileClause"})
LOGICAL = frozenset({"&&", "||"})
LIMIT = 15


def _own(node: object) -> Iterator[Mapping[str, Any]]:
    """Walk the objects of a function body that belong to it alone.

    Args:
        node: A part of shfmt's document.

    Yields:
        Mapping[str, Any]: Each object under the node, the node included, not entering a nested function.
    """
    if isinstance(node, dict):
        if node.get("Type") == "FuncDecl":
            return
        yield node
        for value in node.values():
            yield from _own(value)
    elif isinstance(node, list):
        for item in node:
            yield from _own(item)


def _decisions(node: Mapping[str, Any]) -> int:
    """Count the decisions one object adds.

    Args:
        node: An object of the document.

    Returns:
        How many of `if`, `elif`, loops, case items, `&&` and `||` the object itself is.
    """
    kind = node.get("Type")
    elif_clause = 1 if isinstance(node.get("Else"), dict) and node["Else"].get("Cond") else 0
    if kind == "IfClause":
        return 1 + elif_clause
    if kind in LOOPS:
        return 1
    if kind == "CaseClause":
        return len(node["Items"])
    if kind == "BinaryCmd" and node["Op"] in LOGICAL:
        return 1
    return elif_clause


def count(function: Mapping[str, object]) -> int:
    """Count one function's complexity.

    Args:
        function: A `FuncDecl` node of shfmt's document.

    Returns:
        1 plus each `if`, `elif`, `for`, `while`, `until`, `case` item, `&&` and `||` in its body, a nested function's
        decisions not included.
    """
    return 1 + sum(_decisions(node) for node in _own(function.get("Body")))


def counts(tree: Mapping[str, object]) -> tuple[tuple[str, int, int], ...]:
    """Count every function of a file.

    Args:
        tree: The file's `shfmt --to-json` document.

    Returns:
        Each function's name, line and count, a nested function after the one holding it, in source order.
    """
    functions = _functions(tree)
    return tuple((function["Name"]["Value"], function["Pos"]["Line"], count(function)) for function in functions)


def _functions(node: object) -> Iterator[Mapping[str, Any]]:
    """Walk a document for its `FuncDecl` nodes.

    Args:
        node: A part of shfmt's document.

    Yields:
        Mapping[str, Any]: Each function at any depth, in source order.
    """
    if isinstance(node, dict):
        if node.get("Type") == "FuncDecl":
            yield cast("Mapping[str, Any]", node)
        for value in node.values():
            yield from _functions(value)
    elif isinstance(node, list):
        for item in node:
            yield from _functions(item)
