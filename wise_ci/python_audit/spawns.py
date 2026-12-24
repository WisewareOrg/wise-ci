"""Reads the commands a tracked Python file spawns with a literal `subprocess` or `os.system` call."""

import ast
from pathlib import Path

from wise_ci import _commands, _text
from wise_ci._commands import Command
from wise_ci.python.file_set import file_set

_SPAWNING = frozenset({"run", "call", "check_call", "check_output", "Popen"})


def _subprocess_names(tree: ast.AST) -> frozenset[str]:
    """Find the spawning names a file binds with `from subprocess import`.

    Args:
        tree: The file's syntax tree.

    Returns:
        The local names that stand for a spawning `subprocess` function.
    """
    return frozenset(
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "subprocess"
        for alias in node.names
        if alias.name in _SPAWNING
    )


def _spawns(call: ast.Call, names: frozenset[str]) -> bool:
    """Tell whether a call spawns a command.

    Args:
        call: The call.
        names: The local names bound by `from subprocess import`.

    Returns:
        True for `subprocess.<spawning function>`, `os.system` and a bound spawning name.
    """
    function = call.func
    if isinstance(function, ast.Name):
        return function.id in names
    if isinstance(function, ast.Attribute) and isinstance(function.value, ast.Name):
        if function.value.id == "subprocess":
            return function.attr in _SPAWNING
        return function.value.id == "os" and function.attr == "system"
    return False


def _word(element: ast.expr, leading: bool) -> str | None:
    """Read one element of an argument list.

    Args:
        element: The element.
        leading: Whether it is the list's first element.

    Returns:
        The string constant, `python` for a leading `sys.executable`, else None.
    """
    if isinstance(element, ast.Constant) and isinstance(element.value, str):
        return element.value
    is_executable = (
        isinstance(element, ast.Attribute)
        and isinstance(element.value, ast.Name)
        and (element.value.id, element.attr) == ("sys", "executable")
    )
    return "python" if leading and is_executable else None


def _read(path: str, call: ast.Call) -> tuple[Command, ...]:
    """Read the commands of one spawning call.

    Args:
        path: The file's repository-relative path.
        call: The call.

    Returns:
        The commands its first argument names, none when the argument is neither a list of string constants nor one
        string constant.
    """
    if not call.args:
        return ()
    first = call.args[0]
    if isinstance(first, ast.List):
        words = tuple(_word(element, place == 0) for place, element in enumerate(first.elts))
        return (Command(path, call.lineno, "script", words, ()),)
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        return _commands.parse(first.value, path=path, line=call.lineno, kind="script")
    return ()


def commands(root: Path) -> tuple[Command, ...]:
    """Read every literal spawn of the repository's tracked Python files.

    Args:
        root: The repository's root.

    Returns:
        The commands, kind `script`, each file in path order and each call in source order.

    Raises:
        Unparsed: When a string constant a call spawns is not shell text shfmt can read.
    """
    found: list[Command] = []
    for path in file_set(root):
        text = _text.decode(root / path)
        try:
            tree = ast.parse(text or "")
        except SyntaxError:
            continue
        names = _subprocess_names(tree)
        calls = sorted(
            (node for node in ast.walk(tree) if isinstance(node, ast.Call) and _spawns(node, names)),
            key=lambda node: (node.lineno, node.col_offset),
        )
        for call in calls:
            found.extend(_read(path, call))
    return tuple(found)
