"""What a command does to a Python project's lock: changing it, installing development packages, installing it."""

import posixpath
import re
from collections.abc import Collection
from typing import NamedTuple

from wise_ci._commands import Command

_UPGRADES = frozenset({"--upgrade", "-U", "--upgrade-package", "-P"})
_INSTALLERS = (
    ("pip", "install"),
    ("pip3", "install"),
    ("python", "-m", "pip", "install"),
    ("python3", "-m", "pip", "install"),
    ("uv", "pip", "install"),
)
_VALUE_OPTIONS = frozenset({"-r", "--requirement"})
_EDITABLE = frozenset({"-e", "--editable"})
_NAME_END = re.compile(r"[@\[;=<>~!\s]")
_NORMALISE = re.compile(r"[-_.]+")


class Project(NamedTuple):
    """One uv project.

    Attributes:
        directory: Its directory, repository-relative, `.` for the root.
        name: Its `[project] name`.
    """

    directory: str
    name: str


def _option(word: str | None) -> str | None:
    """Name an option word without its `=value`.

    Args:
        word: The word.

    Returns:
        The word up to its first `=`, or None when the word is not a literal.
    """
    return None if word is None else word.split("=", 1)[0]


def changes_lock(command: Command) -> bool:
    """Tell whether a command rewrites the lock: `uv lock` without `--check`, `uv add`, `uv remove` or any upgrade.

    Args:
        command: The command.

    Returns:
        True when its first word is `uv` and the command locks without `--check`, adds, removes or holds an upgrade
        option; a first word that is not a literal passes.
    """
    words = command.words
    if not words or words[0] != "uv":
        return False
    if any(_option(word) in _UPGRADES for word in words[1:]):
        return True
    subcommand = words[1] if len(words) > 1 else None
    return subcommand in ("add", "remove") or (subcommand == "lock" and "--check" not in words)


def installs_dev(command: Command) -> bool:
    """Tell whether a container line installs the development dependencies: `uv sync` without `--no-dev`.

    Args:
        command: The command.

    Returns:
        True for a command of kind `run` that begins `uv sync` and holds no `--no-dev`.
    """
    return command.kind == "run" and command.words[:2] == ("uv", "sync") and "--no-dev" not in command.words


def _targets(words: tuple[str | None, ...]) -> list[str | None] | None:
    """Pick the install targets out of a command's words.

    Args:
        words: The command's words.

    Returns:
        The words after `install` that are neither an option nor an option's value, an editable option's value among
        them, or None when the command is no install by `pip` or `uv pip`.
    """
    for installer in _INSTALLERS:
        if words[: len(installer)] == installer:
            rest = words[len(installer) :]
            break
    else:
        return None
    targets: list[str | None] = []
    skip = False
    editable = False
    for word in rest:
        if skip:
            skip = False
        elif editable:
            targets.append(word)
            editable = False
        elif word is not None and word.startswith("-"):
            name, separator, value = word.partition("=")
            if name in _EDITABLE and separator:
                targets.append(value)
            elif name in _EDITABLE:
                editable = True
            elif name in _VALUE_OPTIONS and not separator:
                skip = True
        else:
            targets.append(word)
    return targets


def _names(target: str, directories: Collection[str], projects: Collection[Project]) -> bool:
    """Tell whether one target names a project.

    Args:
        target: The target, a literal word.
        directories: The directories a path target is resolved from, repository-relative.
        projects: The tracked uv projects.

    Returns:
        True when the target is a path, with its extras dropped, that resolves to a project's directory, or a requirement
        whose name, normalised as PEP 503 does, is a project's name.
    """
    if target in (".", "..") or target.startswith(("./", "../")):
        path = target.split("[", 1)[0]
        return any(
            posixpath.normpath(posixpath.join(base, path)) == project.directory
            for base in directories
            for project in projects
        )
    name = _NORMALISE.sub("-", _NAME_END.split(target, 1)[0]).lower()
    return any(_NORMALISE.sub("-", project.name).lower() == name for project in projects)


def installs_project(command: Command, projects: Collection[Project]) -> bool:
    """Tell whether a command installs a tracked uv project with `pip` or `uv pip`, bypassing its lock.

    Args:
        command: The command, of any kind.
        projects: The tracked uv projects.

    Returns:
        True when the command is an install by `pip`, `pip3`, `python -m pip` or `uv pip` and one of its targets is a
        project: a path from the command's directory (the repository root; for a script also the script's own directory)
        that resolves to a project's directory, a requirement naming a project, or a word that is not a literal.
    """
    targets = _targets(command.words)
    if targets is None:
        return False
    directories = (".", posixpath.dirname(command.path) or ".") if command.kind == "script" else (".",)
    return any(target is None or _names(target, directories, projects) for target in targets)
