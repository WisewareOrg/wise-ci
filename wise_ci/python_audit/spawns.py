"""Reads the commands a tracked Python file spawns with a literal `subprocess`, `os` or `asyncio` call."""

import ast
from pathlib import Path
from typing import NamedTuple

from wise_ci import _commands, _text
from wise_ci._commands import Command
from wise_ci.python.file_set import file_set


class Launch(NamedTuple):
    """Where a spawning function holds its command.

    Attributes:
        position: The index of the positional argument that holds the command.
        keyword: The keyword argument that holds it when no positional argument does, or None.
        spread: Whether the positional arguments themselves are the command's words.
    """

    position: int
    keyword: str | None
    spread: bool


_SUBPROCESS = Launch(0, "args", False)
_LAUNCHES = {
    "subprocess.run": _SUBPROCESS,
    "subprocess.call": _SUBPROCESS,
    "subprocess.check_call": _SUBPROCESS,
    "subprocess.check_output": _SUBPROCESS,
    "subprocess.Popen": _SUBPROCESS,
    "os.system": Launch(0, None, False),
    "os.posix_spawn": Launch(1, None, False),
    "os.posix_spawnp": Launch(1, None, False),
    "asyncio.create_subprocess_shell": Launch(0, None, False),
    "asyncio.create_subprocess_exec": Launch(0, None, True),
}


def _bindings(tree: ast.AST) -> dict[str, str]:
    """Find the qualified names a file's imports bind.

    Args:
        tree: The file's syntax tree.

    Returns:
        Each local name mapped to the dotted name it stands for.
    """
    bound: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound[alias.asname or alias.name.split(".")[0]] = (
                    alias.name if alias.asname else alias.name.split(".")[0]
                )
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                bound[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return bound


def _launch(call: ast.Call, bound: dict[str, str]) -> Launch | None:
    """Find where a call holds its command when it spawns one.

    Args:
        call: The call.
        bound: The qualified names the file's imports bind.

    Returns:
        The call's launch form, None when the call is not a spawning function.
    """
    function = call.func
    if isinstance(function, ast.Name):
        name = bound.get(function.id)
    elif isinstance(function, ast.Attribute) and isinstance(function.value, ast.Name):
        module = bound.get(function.value.id)
        name = None if module is None else f"{module}.{function.attr}"
    else:
        return None
    return _LAUNCHES.get(name) if name else None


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


def _read(path: str, call: ast.Call, launch: Launch) -> tuple[Command, ...]:
    """Read the commands of one spawning call.

    Args:
        path: The file's repository-relative path.
        call: The call.
        launch: Where the call holds its command.

    Returns:
        The commands its command argument names, none when that argument is neither a list or tuple of string
        constants nor one string constant.
    """
    if launch.spread:
        elements: list[ast.expr] | None = call.args
    else:
        found = call.args[launch.position] if len(call.args) > launch.position else None
        for keyword in call.keywords:
            if found is None and launch.keyword is not None and keyword.arg == launch.keyword:
                found = keyword.value
        if isinstance(found, ast.List | ast.Tuple):
            elements = found.elts
        elif isinstance(found, ast.Constant) and isinstance(found.value, str):
            return _commands.parse(found.value, path=path, line=call.lineno, kind="script")
        else:
            elements = None
    if not elements:
        return ()
    words = tuple(_word(element, place == 0) for place, element in enumerate(elements))
    return (Command(path, call.lineno, "script", words, ()),)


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
        bound = _bindings(tree)
        calls = sorted(
            (node for node in ast.walk(tree) if isinstance(node, ast.Call)),
            key=lambda node: (node.lineno, node.col_offset),
        )
        for call in calls:
            launch = _launch(call, bound)
            if launch is not None:
                found.extend(_read(path, call, launch))
    return tuple(found)
