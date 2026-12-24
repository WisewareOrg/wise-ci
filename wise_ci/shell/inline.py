"""SH-7's read of the shell in one recipe or step body: only plain commands may be written inline."""

from collections.abc import Mapping
from typing import Any, cast

from wise_ci._commands import Body

PIPES = frozenset({"|", "|&"})
CONDITIONS = frozenset({"IfClause", "CaseClause", "TestClause", "ArithmCmd"})
LOOPS = frozenset({"ForClause", "WhileClause"})
PLAIN_PARTS = frozenset({"Lit", "SglQuoted"})


def _plain_word(word: Mapping[str, Any]) -> bool:
    """Say whether a word is a literal, a quoted literal or a double-quoted run of literals.

    Args:
        word: One word of the tree.

    Returns:
        True when no part of the word expands.
    """
    return all(
        part["Type"] in PLAIN_PARTS
        or (part["Type"] == "DblQuoted" and all(inner["Type"] == "Lit" for inner in part.get("Parts", [])))
        for part in word["Parts"]
    )


def _command_form(statement: Mapping[str, Any]) -> str | None:
    """Judge a simple command and the redirections of its statement.

    Args:
        statement: A statement whose command is a `CallExpr`.

    Returns:
        `a variable` when it assigns, or a word or a redirection's word is not plain, else None.
    """
    command = statement["Cmd"]
    words = list(command.get("Args", []))
    for redirection in statement.get("Redirs", []):
        words.append(redirection["Word"])
        if redirection.get("Hdoc"):
            words.append(redirection["Hdoc"])
    if command.get("Assigns") or not all(_plain_word(word) for word in words):
        return "a variable"
    return None


def _form(statement: Mapping[str, Any]) -> str | None:
    """Name what makes a statement not a plain command.

    Args:
        statement: One statement of the tree.

    Returns:
        The form that failed, None for a plain command or two joined by `&&`.
    """
    if statement.get("Negated") or statement.get("Background"):
        return "an operator other than &&"
    command = statement["Cmd"]
    kind = command["Type"]
    if kind == "CallExpr":
        return _command_form(statement)
    if kind in {"DeclClause", "LetClause"}:
        return "a variable"
    if kind == "BinaryCmd":
        if command["Op"] in PIPES:
            return "a pipe"
        if command["Op"] != "&&":
            return "an operator other than &&"
        return _form(command["X"]) or _form(command["Y"])
    if kind in CONDITIONS:
        return "a condition"
    if kind in LOOPS:
        return "a loop"
    return "not a plain command"


def failures(body: Body) -> tuple[tuple[int, str], ...]:
    """List the statements of a body that are not plain commands.

    Args:
        body: One recipe or step body with its shfmt tree.

    Returns:
        Each failing statement's repository line and the form that failed; a shebang recipe fails once, at its line.
    """
    if body.shebang:
        return ((body.line, "a shebang recipe"),)
    statements = cast("list[Mapping[str, Any]]", body.tree.get("Stmts", []))
    found = []
    previous_end = None
    for statement in statements:
        start = statement["Pos"]["Line"]
        form = _form(statement) or ("a second command" if start == previous_end else None)
        if form is not None:
            found.append((body.line + start - 1, form))
        previous_end = statement["End"]["Line"]
    return tuple(found)
