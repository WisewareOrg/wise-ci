"""The pin readers LANG-3's parts share: mise's files, `.tool-versions` and mise's own names."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import tomllib
from collections.abc import Callable, Collection, Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Literal, NamedTuple

from wise_ci import _mise, _workflows

_EXACT = re.compile(r"\d+\.\d+\.\d+")
_STRING = r'"(?:[^"\\]|\\.)*"'
_COMMENTS = re.compile(rf"({_STRING})|//[^\n]*|/\*.*?\*/", re.DOTALL)
_TRAILING_COMMAS = re.compile(rf"({_STRING})|,(\s*[}}\]])")
MISE_TOML = (
    "mise.toml",
    "mise.*.toml",
    ".mise.toml",
    ".mise.*.toml",
    "mise/config.toml",
    "mise/config.*.toml",
    ".mise/config.toml",
    ".mise/config.*.toml",
    "mise/conf.d/[!.]*.toml",
    ".mise/conf.d/[!.]*.toml",
)
TOOL_VERSIONS = ".tool-versions"
FILE_NAME_VARIABLES = (
    "MISE_OVERRIDE_CONFIG_FILENAMES",
    "MISE_DEFAULT_CONFIG_FILENAME",
    "MISE_DEFAULT_TOOL_VERSIONS_FILENAME",
    "MISE_CONFIG_FILE",
)
Language = Literal["python", "go", "node", "bash", "cpp"]


def _any(_value: str) -> bool:
    """Judge a variable whatever its value.

    Args:
        _value: The value.

    Returns:
        True.
    """
    return True


def _not_local(value: str) -> bool:
    """Judge a `GOTOOLCHAIN` value: only the literal `local` is no other manager's pin.

    Args:
        value: The value.

    Returns:
        Whether it is anything but `local`.
    """
    return value != "local"


_ENVIRONMENT: dict[Language, dict[str, Callable[[str], bool]]] = {
    "python": {"UV_PYTHON": _any},
    "go": {"GOTOOLCHAIN": _not_local, "GOROOT": _any},
    "node": {},
    "bash": {},
    "cpp": {"CC": _any, "CXX": _any, "CMAKE_[A-Z]+_COMPILER": _any},
}
_NOT_IN_REGISTRY = "not found in mise tool registry"
_DOES_NOT_PARSE = "does not parse"
_CONFIG_DIRECTORY = ".config/"


class Pin(NamedTuple):
    """One version a file pins.

    Attributes:
        path: The tracked file's repository-relative path.
        name: The tool as the file writes it, never its backend.
        value: The version as the file writes it.
    """

    path: str
    name: str
    value: str


class Unreadable(Exception):  # noqa: N818 -- the name is the interface the design and the tests fix
    """A file or a tool a reader needs cannot be read, so the part is not judged.

    Attributes:
        path: The file, or None when no file is at fault.
        why: The cause.
    """

    path: str | None
    why: str

    def __init__(self, path: str | None, why: str) -> None:
        """Hold the file and the cause.

        Args:
            path: The file, or None when no file is at fault.
            why: The cause.
        """
        super().__init__(path, why)
        self.path = path
        self.why = why

    def __str__(self) -> str:
        """Print the line a part shows.

        Returns:
            `not judged: <path>: <why>`, or `not judged: <why>` with no file.
        """
        return f"not judged: {self.why}" if self.path is None else f"not judged: {self.path}: {self.why}"


def _is_mise_toml(path: str) -> bool:
    """Say whether mise reads a path as a TOML configuration file, at any depth.

    Args:
        path: A repository-relative path.

    Returns:
        True when the path's tail matches one of `MISE_TOML`.
    """
    return any(PurePosixPath(path).match(pattern) for pattern in MISE_TOML)


def is_root(path: str) -> bool:
    """Say whether a path is a mise TOML file at the repository root.

    Args:
        path: A repository-relative path.

    Returns:
        True when, less one leading `.config/`, the whole path matches one of `MISE_TOML`.
    """
    return any(PurePosixPath(path.removeprefix(_CONFIG_DIRECTORY)).full_match(pattern) for pattern in MISE_TOML)


def backend(key: str) -> str:
    """Name the backend mise gives a `[tools]` key, from a directory no repository file is read from.

    Args:
        key: A `[tools]` key or a `.tool-versions` tool.

    Returns:
        The backend mise prints, or the key itself when mise's registry does not know it.

    Raises:
        Unreadable: With no file, when `mise` is not on `PATH` or answers other than a backend or a registry miss.
    """
    environment = _mise.environment()
    mise = shutil.which("mise", path=environment.get("PATH"))
    if mise is None:
        raise Unreadable(None, "mise is not on PATH")
    with tempfile.TemporaryDirectory() as directory:
        result = subprocess.run(
            [mise, "tool", key, "--backend"],
            capture_output=True,
            text=True,
            env=environment,
            cwd=directory,
            check=False,
        )
    if result.returncode != 0:
        if _NOT_IN_REGISTRY in (result.stderr or ""):
            return key
        raise Unreadable(None, f"mise tool {key} --backend exited {result.returncode}")
    return (result.stdout or "").strip()


def tracked(root: Path) -> list[str]:
    """List the tracked paths.

    Args:
        root: The repository's root.

    Returns:
        Every tracked repository-relative path, in `git ls-files` order.
    """
    listing = subprocess.run(["git", "ls-files", "-z"], cwd=root, check=True, stdout=subprocess.PIPE).stdout
    return [os.fsdecode(name) for name in listing.split(b"\0") if name]


def _check_file_name_variables(root: Path) -> None:
    """Refuse the read when a tracked file names a variable that moves mise's files.

    The directory of the running `wise_ci` package is left out when it lies inside the root, so wise-ci's own tree,
    whose code names the variables it searches for, is not refused for it.

    Args:
        root: The repository's root.

    Raises:
        Unreadable: Naming the first tracked file that names one of the variables.
    """
    resolved = root.resolve()
    own = Path(__file__).resolve().parent
    leave_out = [f":(exclude){own.relative_to(resolved).as_posix()}"] if own.is_relative_to(resolved) else []
    for variable in FILE_NAME_VARIABLES:
        found = subprocess.run(
            ["git", "grep", "-l", "-F", "-e", variable, "--", ".", *leave_out],
            cwd=root,
            check=False,
            stdout=subprocess.PIPE,
        ).stdout
        names = [os.fsdecode(name) for name in found.splitlines()]
        if names:
            why = f"names {variable}, so mise may read a pin from a file no reader sees"
            raise Unreadable(names[0], why)


def _versions(value: object) -> list[str]:
    """List the versions one `[tools]` entry holds.

    Args:
        value: The entry's parsed value.

    Returns:
        One text per string, one per list element, a table's `version`, or `str()` of any other form.
    """
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [version for element in value for version in _versions(element)]
    if isinstance(value, dict) and "version" in value:
        return _versions(value["version"])
    return [str(value)]


def _toml_document(root: Path, path: str) -> dict[str, object]:
    """Read one mise TOML file.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.

    Returns:
        The parsed document.

    Raises:
        Unreadable: When the file is not UTF-8 TOML.
    """
    try:
        return tomllib.loads((root / path).read_bytes().decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise Unreadable(path, _DOES_NOT_PARSE) from error


def _toml_pins(root: Path, path: str) -> list[Pin]:
    """Read every `[tools]` entry of one mise TOML file.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.

    Returns:
        A pin per version per entry.

    Raises:
        Unreadable: When the file is not UTF-8 TOML.
    """
    tools = _toml_document(root, path).get("tools", {})
    if not isinstance(tools, dict):
        raise Unreadable(path, _DOES_NOT_PARSE)
    return [Pin(path, key, version) for key, value in tools.items() for version in _versions(value)]


def _tool_versions_pins(root: Path, path: str) -> list[Pin]:
    """Read every line of one `.tool-versions` file as mise does.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.

    Returns:
        A pin per version per line.

    Raises:
        Unreadable: When the file is not UTF-8.
    """
    try:
        text = (root / path).read_bytes().decode("utf-8").removeprefix("﻿")
    except UnicodeDecodeError as error:
        raise Unreadable(path, _DOES_NOT_PARSE) from error
    pins: list[Pin] = []
    for line in text.splitlines():
        words = line.split("#", 1)[0].split()
        if words:
            pins.extend(Pin(path, words[0].removesuffix(":"), version) for version in words[1:])
    return pins


def mise_pins(root: Path, names: Collection[str]) -> tuple[Pin, ...]:
    """Read every pin naming one of the backends, in every tracked mise file and `.tool-versions`.

    Args:
        root: The repository's root.
        names: The backends, and the bare keys no registry entry covers, the pins must name.

    Returns:
        The pins, in path order.

    Raises:
        Unreadable: When a tracked file names a variable that moves mise's files, or a file cannot be read.
    """
    _check_file_name_variables(root)
    pins: list[Pin] = []
    for path in sorted(tracked(root)):
        if _is_mise_toml(path):
            pins.extend(_toml_pins(root, path))
        elif PurePosixPath(path).name == TOOL_VERSIONS:
            pins.extend(_tool_versions_pins(root, path))
    resolved: dict[str, str] = {}
    chosen: list[Pin] = []
    for pin in pins:
        if pin.name not in resolved:
            resolved[pin.name] = backend(pin.name)
        if resolved[pin.name] in names:
            chosen.append(pin)
    return tuple(chosen)


def one_pin(pins: Sequence[Pin], others: Sequence[Pin], names: Collection[str]) -> tuple[str, ...]:
    """Judge that a language's toolchain is pinned once, to an exact version, in a root mise file.

    Args:
        pins: What `mise_pins` returned.
        others: Every other reader's pins, each a second pin.
        names: The backends and keys the language's pin is named by.

    Returns:
        One line for each failure, none when the part passes: the missing pin or the pin that is not `X.Y.Z`,
        then every second pin.
    """
    ordered = sorted(pins, key=lambda pin: pin.path)
    chosen = next((pin for pin in ordered if is_root(pin.path)), None)
    lines = [f"no pin of {', '.join(sorted(names))} in a root mise file"] if chosen is None else []
    if chosen is not None and not _EXACT.fullmatch(chosen.value):
        lines.append(f"{chosen.path}: {chosen.name} {chosen.value}: not an exact X.Y.Z")
    lines.extend(
        f"{pin.path}: {pin.name} {pin.value}: a second pin" for pin in [*ordered, *others] if pin is not chosen
    )
    return tuple(lines)


def _mise_environment(root: Path, variables: Mapping[str, Callable[[str], bool]]) -> list[Pin]:
    """Read the top-level `[env]` keys of every tracked mise TOML file that name a version manager.

    Args:
        root: The repository's root.
        variables: Each judged variable's pattern, mapped to whether its value is a pin.

    Returns:
        A pin per matching key, its value as `str()` of the parsed value.

    Raises:
        Unreadable: When a mise TOML file is not UTF-8 TOML.
    """
    pins: list[Pin] = []
    for path in sorted(tracked(root)):
        if not _is_mise_toml(path):
            continue
        environment = _toml_document(root, path).get("env", {})
        if isinstance(environment, dict):
            for key, value in environment.items():
                if key.startswith("_"):
                    continue
                if any(re.fullmatch(name, key) and pinned(str(value)) for name, pinned in variables.items()):
                    pins.append(Pin(path, key, str(value)))
    return pins


def managers(root: Path, language: Language) -> tuple[Pin, ...]:
    """Read every other manager's pin of one language, each a second pin.

    Args:
        root: The repository's root.
        language: The language.

    Returns:
        The pins of the forms read so far: the language's variables in a mise file's `[env]`.

    Raises:
        Unreadable: When a mise TOML file is not UTF-8 TOML.
    """
    return tuple(sorted(_mise_environment(root, _ENVIRONMENT[language])))


def setup_pins(root: Path, action: str, keys: Collection[str]) -> tuple[Pin, ...]:
    """Read every input of a setup action that selects a version, in every file whose steps can name one.

    Args:
        root: The repository's root.
        action: The action, as `owner/name`.
        keys: The inputs that select a version.

    Returns:
        A pin for each of the keys a step using the action holds, whatever its value, named by the key.

    Raises:
        Unreadable: When a step file does not load.
    """
    pins = []
    for path in _workflows.step_files(root):
        document = _workflows.load(root, path)
        if document is None:
            raise Unreadable(path, _DOES_NOT_PARSE)
        for step in _workflows.steps(document):
            uses, inputs = step.get("uses"), step.get("with")
            if isinstance(uses, str) and uses.startswith(f"{action}@") and isinstance(inputs, dict):
                pins.extend(Pin(path, key, str(inputs[key])) for key in inputs if key in keys)
    return tuple(pins)


def jsonc(text: str) -> object:
    """Parse JSON with comments and trailing commas, as the devcontainer specification reads it.

    Args:
        text: The text.

    Returns:
        The parsed value.
    """
    without_comments = _COMMENTS.sub(lambda found: found[1] or "", text)
    return json.loads(_TRAILING_COMMAS.sub(lambda found: found[1] or found[2], without_comments))
