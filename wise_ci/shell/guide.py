"""SH-1's decidable rules and the Google shell style guide's, read from a file's shfmt tree."""

import re
from collections.abc import Iterator, Mapping
from typing import Any, cast

FUNCTION_NAME = re.compile(r"^[a-z][a-z0-9_]*(::[a-z][a-z0-9_]*)*$")
CONSTANT_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")
TODO_WORD = re.compile(r"\btodo\b(?P<after>.?)", re.IGNORECASE)
TODO_FORM = re.compile(r"TODO\([^()\s]+\):")
INCLUDES = frozenset({"set", "source", ".", "shopt", "unset", "load", "readonly", "export"})
SEALING = frozenset({"readonly", "export"})
DECLARING = frozenset({"declare", "typeset"})
LOOPS = frozenset({"ForClause", "WhileClause"})
FUNCTIONS = frozenset({"FuncDecl", "TestDecl"})
MAIN_CALL = 'main "$@"'

Problem = tuple[int, str]


def _nodes(node: object) -> Iterator[Mapping[str, Any]]:
    """Walk a tree's every object.

    Args:
        node: A part of shfmt's document.

    Yields:
        Mapping[str, Any]: Each object under the node, the node itself included, in document order.
    """
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _nodes(value)
    elif isinstance(node, list):
        for item in node:
            yield from _nodes(item)


def _outside_functions(node: object) -> Iterator[Mapping[str, Any]]:
    """Walk a tree's every object that is not inside a function or a bats test.

    Args:
        node: A part of shfmt's document.

    Yields:
        Mapping[str, Any]: Each object under the node, the node itself included, in document order.
    """
    if isinstance(node, dict):
        if node.get("Type") in FUNCTIONS:
            return
        yield node
        for value in node.values():
            yield from _outside_functions(value)
    elif isinstance(node, list):
        for item in node:
            yield from _outside_functions(item)


def _line(node: Mapping[str, Any]) -> int:
    """Give the line a node starts on.

    Args:
        node: A node with a `Pos`.

    Returns:
        The 1-based line.
    """
    return node["Pos"]["Line"]


def _literal(word: Mapping[str, Any]) -> str | None:
    """Read a word that is one literal part.

    Args:
        word: One word.

    Returns:
        The literal, or None for a word of another form.
    """
    parts = word["Parts"]
    return parts[0]["Value"] if len(parts) == 1 and parts[0]["Type"] == "Lit" else None


def _leading_literal(word: Mapping[str, Any]) -> str:
    """Read the literal a word starts with, up to what it expands or quotes.

    Args:
        word: One word.

    Returns:
        The first part's value when it is a literal, else the empty string.
    """
    first = word["Parts"][0]
    return first["Value"] if first["Type"] == "Lit" else ""


def _first_word(command: Mapping[str, Any]) -> str | None:
    """Read a call's command word.

    Args:
        command: A `CallExpr`.

    Returns:
        The word if it is one literal, else None.
    """
    return _literal(command["Args"][0]) if command.get("Args") else None


def _names(problems: list[Problem], functions: list[Mapping[str, Any]]) -> None:
    """Add the function names outside the pattern.

    Args:
        problems: The list to add to.
        functions: Every `FuncDecl`.
    """
    for function in functions:
        name = function["Name"]["Value"]
        if not FUNCTION_NAME.match(name):
            problems.append((_line(function), f"function {name}: name is not lower case with _ or :: (SH-1)"))


def _main(problems: list[Problem], top: list[Mapping[str, Any]], text: str) -> None:
    """Add the problems with `main`'s place and its call.

    Args:
        problems: The list to add to.
        top: The commands of the top-level statements.
        text: The file's text.
    """
    if any(command["Type"] == "TestDecl" for command in top):
        return
    functions = [command for command in top if command["Type"] == "FuncDecl"]
    if all(function["Name"]["Value"] == "main" for function in functions):
        return
    for place, function in enumerate(functions):
        if function["Name"]["Value"] == "main" and place != len(functions) - 1:
            problems.append((_line(function), "main is not the last function defined (SH-1)"))
    lines = text.split("\n")
    last = max(
        (number for number, line in enumerate(lines, start=1) if line.strip() and not line.lstrip().startswith("#")),
        default=None,
    )
    if last is not None and lines[last - 1].strip() != MAIN_CALL:
        problems.append((last, f"last line that is not a comment is not {MAIN_CALL} (SH-1)"))


def _banned(problems: list[Problem], tree: Mapping[str, Any]) -> None:
    """Add each `eval` and `alias`.

    Args:
        problems: The list to add to.
        tree: The file's document.
    """
    for node in _nodes(tree):
        if node.get("Type") == "CallExpr" and _first_word(node) in {"eval", "alias"}:
            problems.append((_line(node), f"{_first_word(node)} is used (SH-1)"))


def _comments(tree: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Collect every comment of the file.

    Args:
        tree: The file's document.

    Returns:
        The comments, each with its `Text` and `Pos`.
    """
    return [comment for node in _nodes(tree) for key in ("Comments", "Last") for comment in node.get(key, [])]


def _bad_todo(text: str) -> bool:
    """Say whether a comment holds a `TODO` that does not name an identifier.

    Args:
        text: The comment's text.

    Returns:
        True when it holds `TODO` not followed by `(<identifier>):`, or `todo` in another case followed by `(` or `:`.
    """
    for found in TODO_WORD.finditer(text):
        if found.group(0)[: len("todo")] == "TODO":
            if TODO_FORM.match(text, found.start()) is None:
                return True
        elif found.group("after") in {"(", ":"}:
            return True
    return False


def _header_and_todos(problems: list[Problem], tree: Mapping[str, Any]) -> None:
    """Add the missing header and each `TODO` with no identifier.

    Args:
        problems: The list to add to.
        tree: The file's document.
    """
    comments = _comments(tree)
    statements = tree.get("Stmts", [])
    first = _line(statements[0]) if statements else None
    header = [
        comment
        for comment in comments
        if not (comment["Text"].startswith("!") and _line(comment) == 1) and (first is None or _line(comment) < first)
    ]
    if not header:
        problems.append((1, "no header comment (SH-1)"))
    problems.extend(
        (_line(comment), "TODO is not of the form TODO(<identifier>): (Google shell §4.4)")
        for comment in comments
        if _bad_todo(comment["Text"])
    )


def _before_first(problems: list[Problem], statements: list[Mapping[str, Any]], first: int) -> None:
    """Add the commands and loops before the first function.

    Args:
        problems: The list to add to.
        statements: The top-level statements.
        first: The index of the first function in them.
    """
    for statement in statements[:first]:
        command = statement["Cmd"]
        simple = command["Type"] == "CallExpr" and command.get("Args") and _first_word(command) not in INCLUDES
        if simple or command["Type"] in LOOPS:
            problems.append((_line(statement), "a command or loop before the first function (Google shell §8.6)"))


def _between(problems: list[Problem], statements: list[Mapping[str, Any]], first: int, last: int) -> None:
    """Add the statements between the first and the last function.

    Args:
        problems: The list to add to.
        statements: The top-level statements.
        first: The index of the first function in them.
        last: The index of the last function in them.
    """
    problems.extend(
        (_line(statement), "a statement between functions (Google shell §8.6)")
        for statement in statements[first + 1 : last]
        if statement["Cmd"]["Type"] not in FUNCTIONS
    )


def _declared(command: Mapping[str, Any]) -> tuple[bool, bool, list[str]] | None:
    """Read a declaration, which shfmt gives as a `DeclClause` in bash and as a plain call in POSIX.

    Args:
        command: An object of the document.

    Returns:
        None when the object is no declaration; else whether it makes readonly names, whether it exports them, and
        the names it declares, none for `export -f` and `declare -p`.
    """
    if command.get("Type") == "DeclClause":
        variant = command["Variant"]["Value"]
        arguments = command.get("Args", [])
        flags = "".join(_literal(argument["Value"]) or "" for argument in arguments if "Name" not in argument)
        names = [argument["Name"]["Value"] for argument in arguments if "Name" in argument]
    elif command.get("Type") == "CallExpr" and _first_word(command) in SEALING | DECLARING:
        variant = cast("str", _first_word(command))
        words = [_leading_literal(word) for word in command["Args"][1:]]
        flags = "".join(word for word in words if word.startswith("-"))
        names = [word.partition("=")[0] for word in words if not word.startswith("-")]
    else:
        return None
    if "f" in flags or "p" in flags:
        return False, False, []
    readonly = variant == "readonly" or (variant in DECLARING and "r" in flags)
    exported = variant == "export" or (variant in DECLARING and "x" in flags)
    return readonly, exported, names


def _constants(problems: list[Problem], tree: Mapping[str, Any], first_line: int | None) -> None:
    """Add the constants and globals that break §8.3.

    Args:
        problems: The list to add to.
        tree: The file's document.
        first_line: The line of the first function, or None when the file defines none.
    """
    outside = list(_outside_functions(tree.get("Stmts", [])))
    outside_ids = {id(node) for node in outside}
    sealed = set()
    for node in outside:
        declaration = _declared(node)
        if declaration is not None:
            sealed.update(declaration[2] if declaration[0] or declaration[1] else [])
    for node in _nodes(tree):
        declaration = _declared(node)
        if declaration is None:
            continue
        readonly, exported, names = declaration
        here = id(node) in outside_ids
        for name in names if exported or (readonly and here) else []:
            if not CONSTANT_NAME.match(name):
                problems.append(
                    (_line(node), f"{name}: constant or exported name is not upper case (Google shell §8.3)")
                )
            if here and first_line is not None and _line(node) > first_line:
                problems.append(
                    (_line(node), f"{name}: constant declared below the first function (Google shell §8.3)")
                )
    reported = set()
    for node in outside:
        command = node.get("Cmd")
        if command is None or command["Type"] != "CallExpr" or command.get("Args"):
            continue
        for assign in command.get("Assigns", []):
            name = assign["Name"]["Value"]
            if CONSTANT_NAME.match(name) and name not in sealed and name not in reported:
                reported.add(name)
                problems.append((_line(node), f"{name}: global never made readonly or exported (Google shell §8.3)"))


def problems(tree: Mapping[str, object], text: str) -> tuple[Problem, ...]:
    """List a shell file's breaches of the guide's decidable rules.

    Args:
        tree: The file's `shfmt --to-json` document.
        text: The file's text.

    Returns:
        Each problem's line and message, in line order.
    """
    document = cast("Mapping[str, Any]", tree)
    statements = document.get("Stmts", [])
    top = [statement["Cmd"] for statement in statements]
    places = [place for place, command in enumerate(top) if command["Type"] in FUNCTIONS]
    found: list[Problem] = []
    _names(found, [node for node in _nodes(document) if node.get("Type") == "FuncDecl"])
    _main(found, top, text)
    _banned(found, document)
    _header_and_todos(found, document)
    if places:
        _before_first(found, statements, places[0])
        _between(found, statements, places[0], places[-1])
    _constants(found, document, _line(statements[places[0]]) if places else None)
    return tuple(sorted(found, key=lambda problem: problem[0]))
