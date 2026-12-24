"""The pin readers LANG-3's parts share: mise's files, `.tool-versions` and mise's own names."""

import configparser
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

from wise_ci import _commands, _mise, _workflows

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
_CONDA_COMPILERS = frozenset(
    f"{name}{suffix}" for name in ("gcc", "gxx", "clang", "clangxx") for suffix in ("", "_linux-64")
)
_PRESET_FILES = frozenset({"CMakePresets.json", "CMakeUserPresets.json"})
_CMAKE_COMPILER = re.compile(r"CMAKE_[A-Z]+_COMPILER")
_CMAKE_SET = re.compile(r"^[ \t]*set[ \t]*\([ \t]*(CMAKE_[A-Za-z]+_COMPILER)\b([^)\n]*)", re.IGNORECASE | re.MULTILINE)
_MAKE_COMPILER = re.compile(
    r"^[ \t]*(?:override[ \t]+|export[ \t]+)?(CC|CXX)[ \t]*(?:::?=|:::=|\?=|\+=|!=|=)[ \t]*(.*?)[ \t]*$", re.MULTILINE
)
_MAKEFILES = frozenset({"Makefile", "makefile", "GNUmakefile"})
_BAZEL_COMPILER = re.compile(r"--\w+=(CC|CXX)=(\S*)")
_CMAKE_FLAG = re.compile(r"(CMAKE_[A-Z]+_COMPILER|CMAKE_TOOLCHAIN_FILE)(:[A-Z]+)?=")
_INI_HEADERS = r"^[[:space:]]*\[(binaries|settings)\][[:space:]]*$"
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
    lines.extend(second_pin(pin) for pin in [*ordered, *others] if pin is not chosen)
    return tuple(lines)


def second_pin(pin: Pin) -> str:
    """Write the line a part prints for a pin that is not the one.

    Args:
        pin: The pin.

    Returns:
        `<path>: <name> <value>: a second pin`, without the value and its space when the value is empty.
    """
    value = f" {pin.value}" if pin.value else ""
    return f"{pin.path}: {pin.name}{value}: a second pin"


_GO_WRAPPER = re.compile(r"go\d+\.\d+(\.\d+)?((rc|beta)\d+)?")
_CONDA_NAME = re.compile(r"[^ =<>!~\[]*")
_UV_ATTACHED = re.compile(r"-p\d")
# The value-taking options of `uv run`, `uv tool run` and uv itself at uv 0.14.0 (`uv help run`, `uv help tool run`).
UV_VALUE_OPTIONS = frozenset(
    {
        "--allow-insecure-host",
        "--build-constraints",
        "--cache-dir",
        "--color",
        "--config-file",
        "--config-setting",
        "--config-settings-package",
        "--constraints",
        "--default-index",
        "--directory",
        "--env-file",
        "--exclude-newer",
        "--exclude-newer-package",
        "--extra",
        "--extra-index-url",
        "--find-links",
        "--fork-strategy",
        "--from",
        "--group",
        "--index",
        "--index-strategy",
        "--index-url",
        "--keyring-provider",
        "--link-mode",
        "--no-binary-package",
        "--no-build-isolation-package",
        "--no-build-package",
        "--no-editable-package",
        "--no-extra",
        "--no-group",
        "--no-sources-package",
        "--only-group",
        "--overrides",
        "--package",
        "--prerelease",
        "--prerelease-package",
        "--project",
        "--python",
        "--python-platform",
        "--refresh-package",
        "--reinstall-package",
        "--resolution",
        "--tls-ca-store",
        "--torch-backend",
        "--upgrade-group",
        "--upgrade-package",
        "--with",
        "--with-editable",
        "--with-requirements",
        "-C",
        "-P",
        "-b",
        "-c",
        "-f",
        "-i",
        "-p",
        "-w",
    }
)


def _scalar(value: object) -> str:
    """Read the version text of a parsed value.

    Args:
        value: A parsed TOML, YAML or JSON value.

    Returns:
        A table's `version`, else `str()` of the value.
    """
    if isinstance(value, dict):
        return str(value.get("version", ""))
    return str(value)


def _variable_pin(language: Language, path: str, name: str, value: str | None) -> list[Pin]:
    """Judge one environment variable of a file or a command.

    Args:
        language: The language.
        path: The tracked file.
        name: The variable.
        value: Its value, None when it is not a literal.

    Returns:
        The pin when the variable is one the language's other managers read, else none.
    """
    text = "" if value is None or "${{" in value else value
    for pattern, pinned in _ENVIRONMENT[language].items():
        if re.fullmatch(pattern, name) and pinned(text):
            return [Pin(path, name, text)]
    return []


def _toml_environment(root: Path, path: str, language: Language) -> list[Pin]:
    """Read the top-level `[env]` keys of one mise TOML file.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.
        language: The language.

    Returns:
        A pin per variable the language's other managers read; a `_`-prefixed directive key is skipped.

    Raises:
        Unreadable: When the file is not UTF-8 TOML.
    """
    environment = _toml_document(root, path).get("env", {})
    items = environment.items() if isinstance(environment, dict) else []
    return [
        pin
        for key, value in items
        if not key.startswith("_")
        for pin in _variable_pin(language, path, key, _scalar(value))
    ]


def _actions_environment(root: Path, path: str, language: Language) -> list[Pin]:
    """Read every `env:` mapping of one workflow or action: the file's, each job's and each step's.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.
        language: The language.

    Returns:
        A pin per variable the language's other managers read.

    Raises:
        Unreadable: When the file does not load.
    """
    document = _workflows.load(root, path)
    if document is None:
        raise Unreadable(path, _DOES_NOT_PARSE)
    jobs = document.get("jobs")
    holders: list[object] = [document]
    if isinstance(jobs, dict):
        holders.extend(jobs.values())
    holders.extend(_workflows.steps(document))
    pins: list[Pin] = []
    for holder in holders:
        environment = holder.get("env") if isinstance(holder, dict) else None
        if isinstance(environment, dict):
            pins.extend(
                pin for key, value in environment.items() for pin in _variable_pin(language, path, str(key), str(value))
            )
    return pins


def _uv_own_options(words: Sequence[str | None]) -> list[str | None]:
    """Take the words a `uv run` or `uvx` command spends on uv's own options.

    Args:
        words: The words after the subcommand.

    Returns:
        The words before `--` or before the first word that neither starts with `-` nor follows a value option.
    """
    own: list[str | None] = []
    index = 0
    while index < len(words):
        word = words[index]
        if word is None or word == "--" or not word.startswith("-"):
            break
        own.append(word)
        if word in UV_VALUE_OPTIONS and index + 1 < len(words):
            index += 1
            own.append(words[index])
        index += 1
    return own


def _uv_python_flags(words: Sequence[str | None]) -> list[tuple[str, str]]:
    """Find the `--python` and `-p` flags among words.

    Args:
        words: The words to read.

    Returns:
        Each flag, less any attached value, with its value.
    """
    found: list[tuple[str, str]] = []
    index = 0
    while index < len(words):
        word = words[index]
        index += 1
        if word in {"--python", "-p"}:
            following = words[index] if index < len(words) else None
            found.append((word, following or ""))
            index += 1
        elif word is not None and word.startswith(("--python=", "-p=")):
            name, _, value = word.partition("=")
            found.append((name, value))
        elif word is not None and _UV_ATTACHED.match(word):
            found.append(("-p", word[2:]))
    return found


def _uv_flags(words: Sequence[str | None]) -> list[tuple[str, str]]:
    """Find the interpreter flags of one `uv` or `uvx` command.

    Args:
        words: The command's words.

    Returns:
        The flags among uv's own options for `uv run`, `uv tool run` and `uvx`, among every word for any other
        subcommand.
    """
    if not words or words[0] not in {"uv", "uvx"}:
        return []
    rest = words[1:]
    if words[0] == "uvx":
        return _uv_python_flags(_uv_own_options(rest))
    index = 0
    while index < len(rest) and rest[index] is not None and (rest[index] or "").startswith("-"):
        index += 2 if rest[index] in UV_VALUE_OPTIONS else 1
    after = rest[index + 1 :]
    if index < len(rest) and rest[index] == "run":
        return _uv_python_flags(_uv_own_options(after))
    if index < len(rest) and rest[index] == "tool" and len(after) > 0 and after[0] == "run":
        return _uv_python_flags(_uv_own_options(after[1:]))
    return _uv_python_flags(rest)


def _command_pins(language: Language, command: _commands.Command) -> list[Pin]:
    """Read the pins one command holds.

    Args:
        language: The language.
        command: The command.

    Returns:
        A pin per assignment of a variable the language's other managers read, and per interpreter flag or wrapper.
    """
    pins = [pin for name, value in command.assigns for pin in _variable_pin(language, command.path, name, value)]
    words = command.words
    if language == "python":
        pins.extend(Pin(command.path, flag, value) for flag, value in _uv_flags(words))
    elif language == "go" and words and words[0] is not None:
        if _GO_WRAPPER.fullmatch(words[0]):
            pins.append(Pin(command.path, words[0], ""))
        elif words[0] == "go" and len(words) > 1 and words[1] in {"install", "run", "get"}:
            wrapper = next((word for word in words[2:] if word and word.startswith("golang.org/dl/")), None)
            if wrapper is not None:
                pins.append(Pin(command.path, wrapper, ""))
    elif language == "cpp":
        pins.extend(_cmake_flag_pins(command))
    return pins


def _cmake_flag_pins(command: _commands.Command) -> list[Pin]:
    """Read the CMake compiler and toolchain flags one command holds.

    Args:
        command: The command.

    Returns:
        A pin per `-DCMAKE_<LANG>_COMPILER=`, `-DCMAKE_TOOLCHAIN_FILE=`, `-D` followed by such a word, `--toolchain` and
        `--toolchain=` word, named by the flag word to its `=` and valued by the text after it, or by the next word of a
        detached `--toolchain`.
    """
    pins: list[Pin] = []
    words = command.words
    for index, word in enumerate(words):
        following = words[index + 1] if index + 1 < len(words) else None
        if word == "--toolchain":
            pins.append(Pin(command.path, word, following or ""))
        elif word is not None and word.startswith("--toolchain="):
            pins.append(Pin(command.path, "--toolchain", word.partition("=")[2]))
        elif word is not None and word.startswith("-D"):
            text = following if word == "-D" else word
            flag = _CMAKE_FLAG.match(text.removeprefix("-D")) if text is not None else None
            if text is not None and flag is not None:
                offset = len(text) - len(text.removeprefix("-D"))
                pins.append(Pin(command.path, text[: offset + flag.end() - 1], text[offset + flag.end() :]))
    return pins


def _dependency_pins(root: Path, path: str, names: Collection[str]) -> list[Pin]:
    """Read the conda dependencies of one environment file that name one of the packages.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.
        names: The package names.

    Returns:
        A pin per dependency, named by the package and valued by the rest of its spec, stripped.

    Raises:
        Unreadable: When the file does not load.
    """
    dependencies = _file_yaml(root, path).get("dependencies")
    pins = []
    for dependency in dependencies if isinstance(dependencies, list) else []:
        if isinstance(dependency, str):
            name = _CONDA_NAME.match(dependency.strip())
            if name is not None and name.group() in names:
                pins.append(Pin(path, name.group(), dependency.strip()[name.end() :].strip()))
    return pins


def _file_yaml(root: Path, path: str) -> Mapping[str, object]:
    """Load one tracked YAML file.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.

    Returns:
        The mapping the file holds.

    Raises:
        Unreadable: When the file does not load.
    """
    document = _workflows.load(root, path)
    if document is None:
        raise Unreadable(path, _DOES_NOT_PARSE)
    return document


def _feature_pins(root: Path, path: str, feature: str) -> list[Pin]:
    """Read the devcontainer features of one file whose id names the feature.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.
        feature: The feature's name, the last segment of its id before `:`.

    Returns:
        A pin per feature, named by its key and valued by its `version` option.

    Raises:
        Unreadable: When the file does not parse.
    """
    try:
        document = jsonc((root / path).read_bytes().decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise Unreadable(path, _DOES_NOT_PARSE) from error
    features = document.get("features") if isinstance(document, dict) else None
    return [
        Pin(path, key, _scalar(options.get("version", "")) if isinstance(options, dict) else "")
        for key, options in (features.items() if isinstance(features, dict) else [])
        if key.split(":")[0].rsplit("/", 1)[-1] == feature
    ]


def _node_file_pins(root: Path, path: str) -> list[Pin]:
    """Read the Node pins one tracked file holds as another manager's file.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.

    Returns:
        A pin named `volta.node` or `volta.extends` for each of those keys of a `package.json`, and a pin named `node` for
        the `node` key of a `.prototools`; none for any other file.

    Raises:
        Unreadable: When a `package.json` does not parse.
    """
    name = PurePosixPath(path).name
    if name == ".prototools":
        document = _toml_document(root, path)
        return [Pin(path, "node", _scalar(document["node"]))] if "node" in document else []
    if name != "package.json":
        return []
    try:
        package = json.loads((root / path).read_bytes().decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise Unreadable(path, _DOES_NOT_PARSE) from error
    volta = package.get("volta") if isinstance(package, dict) else None
    return [
        Pin(path, f"volta.{key}", _scalar(volta[key]))
        for key in ("node", "extends")
        if isinstance(volta, dict) and key in volta
    ]


def _text(root: Path, path: str) -> str:
    """Read one tracked file as UTF-8 text.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.

    Returns:
        The text.

    Raises:
        Unreadable: When the file does not decode.
    """
    try:
        return (root / path).read_bytes().decode("utf-8")
    except UnicodeDecodeError as error:
        raise Unreadable(path, _DOES_NOT_PARSE) from error


def _preset_pins(root: Path, path: str) -> list[Pin]:
    """Read the compiler and toolchain settings of one CMake presets file's configure presets.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.

    Returns:
        A pin per `cacheVariables` key naming `CMAKE_<LANG>_COMPILER`, valued by its string or its `value`, and per
        `toolchainFile`.

    Raises:
        Unreadable: When the file does not parse.
    """
    try:
        document = json.loads(_text(root, path))
    except ValueError as error:
        raise Unreadable(path, _DOES_NOT_PARSE) from error
    presets = document.get("configurePresets") if isinstance(document, dict) else None
    pins: list[Pin] = []
    for preset in presets if isinstance(presets, list) else []:
        variables = preset.get("cacheVariables") if isinstance(preset, dict) else None
        for key, value in variables.items() if isinstance(variables, dict) else []:
            if _CMAKE_COMPILER.fullmatch(key):
                pins.append(Pin(path, key, str(value.get("value", "")) if isinstance(value, dict) else str(value)))
        if isinstance(preset, dict) and "toolchainFile" in preset:
            pins.append(Pin(path, "toolchainFile", str(preset["toolchainFile"])))
    return pins


def _cpp_file_pins(root: Path, path: str) -> list[Pin]:
    """Read the C and C++ compiler pins one tracked file holds as another manager's file.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.

    Returns:
        The pins of a conda environment, a CMake presets, `CMakeLists.txt` or `*.cmake` file, a Makefile or `*.mk`
        file and a `.bazelrc`; none for any other file.

    Raises:
        Unreadable: When a file that holds such a pin does not parse.
    """
    name = PurePosixPath(path).name
    if name in {"environment.yml", "environment.yaml"}:
        return _dependency_pins(root, path, _CONDA_COMPILERS)
    if name in _PRESET_FILES:
        return _preset_pins(root, path)
    if name == "CMakeLists.txt" or name.endswith(".cmake"):
        return [Pin(path, match[1], (match[2].split() or [""])[0]) for match in _CMAKE_SET.finditer(_text(root, path))]
    if name in _MAKEFILES or name.endswith(".mk"):
        return [Pin(path, match[1], match[2]) for match in _MAKE_COMPILER.finditer(_text(root, path))]
    if name.endswith(".bazelrc"):
        return [Pin(path, match[1], match[2]) for match in _BAZEL_COMPILER.finditer(_text(root, path))]
    return []


def _ini_pins(root: Path) -> list[Pin]:
    """Read the compiler keys of every tracked file holding a Meson `[binaries]` or a Conan `[settings]` section.

    Args:
        root: The repository's root.

    Returns:
        A pin per `c` or `cpp` key of a `[binaries]` section and per `compiler` or `compiler.` key of a `[settings]`
        section, valued as `configparser` reads it with no interpolation.

    Raises:
        Unreadable: When such a file does not parse.
        CalledProcessError: When `git grep` fails.
    """
    listing = subprocess.run(["git", "grep", "-lzIE", _INI_HEADERS], cwd=root, check=False, stdout=subprocess.PIPE)
    if listing.returncode != 1:
        listing.check_returncode()
    pins: list[Pin] = []
    for path in sorted(os.fsdecode(name) for name in listing.stdout.split(b"\0") if name):
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.optionxform = str  # ty: ignore[invalid-assignment] -- configparser's documented way to keep a key's case
        try:
            parser.read_string(_text(root, path))
        except configparser.Error as error:
            raise Unreadable(path, _DOES_NOT_PARSE) from error
        if parser.has_section("binaries"):
            pins.extend(Pin(path, key, value) for key, value in parser.items("binaries") if key in {"c", "cpp"})
        if parser.has_section("settings"):
            pins.extend(
                Pin(path, key, value)
                for key, value in parser.items("settings")
                if key == "compiler" or key.startswith("compiler.")
            )
    return pins


def _dockerfile_environment(root: Path, path: str) -> list[Pin]:
    """Read the `ENV` instructions of one Dockerfile for the C and C++ compiler variables.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.

    Returns:
        A pin per `NAME=value` pair and per legacy `NAME value` instruction naming a variable the language reads.

    Raises:
        Unreadable: When the file does not decode.
    """
    pins: list[Pin] = []
    for words in _instructions(_text(root, path)):
        if words[0].upper() != "ENV" or len(words) < 2:
            continue
        if "=" in words[1]:
            pairs = [word.partition("=") for word in words[1:] if "=" in word]
            pins.extend(pin for name, _, value in pairs for pin in _variable_pin("cpp", path, name, value))
        else:
            pins.extend(_variable_pin("cpp", path, words[1], " ".join(words[2:])))
    return pins


def _file_pins(root: Path, path: str, language: Language) -> list[Pin]:
    """Read the pins one tracked file holds as another manager's file.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.
        language: The language.

    Returns:
        The pins; none when the path is no file of the language's other managers.

    Raises:
        Unreadable: When a file that holds such a pin does not parse.
    """
    name = PurePosixPath(path).name
    feature = {"python": "python", "go": "go", "node": "node"}.get(language)
    if _DEVCONTAINER.fullmatch(path) and feature is not None:
        return _feature_pins(root, path, feature)
    if language == "node":
        return _node_file_pins(root, path)
    if language == "cpp":
        return _cpp_file_pins(root, path)
    if language != "python":
        return []
    if name == "Pipfile":
        requires = _toml_document(root, path).get("requires")
        keys = ("python_version", "python_full_version")
        return [
            Pin(path, key, _scalar(requires[key])) for key in keys if isinstance(requires, dict) and key in requires
        ]
    if name == "runtime.txt":
        return [Pin(path, name, (root / path).read_text(encoding="utf-8", errors="replace").strip())]
    if name in {"environment.yml", "environment.yaml"}:
        return _dependency_pins(root, path, {"python"})
    if name == "pyproject.toml":
        tool = _toml_document(root, path).get("tool")
        tables = [tool.get(manager) for manager in ("poetry", "pixi")] if isinstance(tool, dict) else []
        dependencies = [table.get("dependencies") for table in tables if isinstance(table, dict)]
        return [
            Pin(path, "python", _scalar(table["python"]))
            for table in dependencies
            if isinstance(table, dict) and "python" in table
        ]
    if name == ".prototools":
        document = _toml_document(root, path)
        return [Pin(path, "python", _scalar(document["python"]))] if "python" in document else []
    return []


def managers(root: Path, language: Language) -> tuple[Pin, ...]:
    """Read every other manager's pin of one language, each a second pin.

    Args:
        root: The repository's root.
        language: The language.

    Returns:
        The pins of the forms read so far, sorted, equal pins kept: another manager's files, the language's
        variables in a mise file's `[env]`, an Actions `env:` and a command, and its commands' interpreter flags.

    Raises:
        Unreadable: When a file that holds such a pin does not parse, or a body a command is read from is `Unparsed`.
    """
    step_files = set(_workflows.step_files(root))
    pins: list[Pin] = []
    for path in sorted(tracked(root)):
        if _is_mise_toml(path):
            pins.extend(_toml_environment(root, path, language))
        if path in step_files:
            pins.extend(_actions_environment(root, path, language))
        pins.extend(_file_pins(root, path, language))
        if language == "cpp" and _commands.is_dockerfile(path):
            pins.extend(_dockerfile_environment(root, path))
    if language == "cpp":
        pins.extend(_ini_pins(root))
    try:
        commands = _commands.commands(root)
        justfiles = _commands.justfiles(root) if language == "bash" else ()
    except _commands.Unparsed as error:
        raise Unreadable(f"{error.path}:{error.line}", _DOES_NOT_PARSE) from error
    for command in commands:
        if command.kind != "script":
            pins.extend(_command_pins(language, command))
    pins.extend(
        Pin(justfile.path, "set shell", "")
        for justfile in justfiles
        if justfile.shell and "/" in justfile.shell[0] and PurePosixPath(justfile.shell[0]).name == "bash"
    )
    return tuple(sorted(pins))


Place = Literal["from", "copy-from", "compose", "container", "services", "devcontainer"]
_PYTHON_PART = re.compile(r"python(\d+(\.\d+)*)?")
_VARIABLE = re.compile(r"\$\{(\w+)\}|\$(\w+)")
_COMPOSE = re.compile(r"(docker-)?compose(\.[^/]+)?\.ya?ml")
_DEVCONTAINER = re.compile(r"\.devcontainer\.json|\.devcontainer/([^/]+/)?devcontainer\.json")
_EXPRESSION = "names an image through an expression"
_ALL_PLACES: frozenset[Place] = frozenset({"from", "copy-from", "compose", "container", "services", "devcontainer"})
_FIVE_PLACES = _ALL_PLACES - {"services"}
_FOUR_PLACES = _FIVE_PLACES - {"copy-from"}
_THREE_PLACES: frozenset[Place] = frozenset({"compose", "container", "devcontainer"})


def _is_python(name: str, tag: str) -> bool:
    """Judge whether a reference names Python, by its name or by a `python` part of its tag.

    Args:
        name: The normalised name.
        tag: The tag.

    Returns:
        Whether the image is Python's.
    """
    return name in {"python", "devcontainers/python"} or any(_PYTHON_PART.fullmatch(part) for part in tag.split("-"))


def _named(*names: str) -> Callable[[str, str], bool]:
    """Build the judgement that a reference names one of the images.

    Args:
        *names: The normalised names.

    Returns:
        The judgement over a normalised name and a tag.
    """
    return lambda name, _tag: name in names


_IMAGES: dict[Language, tuple[tuple[Callable[[str, str], bool], frozenset[Place]], ...]] = {
    "python": ((_is_python, _ALL_PLACES),),
    "go": ((_named("golang"), _FIVE_PLACES),),
    "node": ((_named("node"), _FIVE_PLACES),),
    "bash": ((_named("bash"), _FOUR_PLACES),),
    "cpp": ((_named("gcc"), _FOUR_PLACES), (_named("devcontainers/cpp"), _THREE_PLACES)),
}


def _split(reference: str) -> tuple[str, str]:
    """Split a reference into its name as written and its tag, else its digest.

    Args:
        reference: The image reference.

    Returns:
        The name less its tag and digest, and the tag, else the digest, else the empty text.
    """
    head, _, digest = reference.partition("@")
    separator = head.rfind(":")
    if separator > head.rfind("/"):
        return head[:separator], head[separator + 1 :] or digest
    return head, digest


def _normalised(name: str) -> str:
    """Drop a leading registry host and then a leading `library/`.

    Args:
        name: The name as written.

    Returns:
        The name the language's images are matched against.
    """
    host, slash, rest = name.partition("/")
    if slash and ("." in host or ":" in host or host == "localhost"):
        name = rest
    return name.removeprefix("library/")


def _instructions(text: str) -> list[list[str]]:
    """Split a Dockerfile into its instructions, each as its words.

    Args:
        text: The Dockerfile's text.

    Returns:
        A line joins the next while it ends in a backslash; a line whose first non-blank character is `#` is skipped.
    """
    instructions: list[list[str]] = []
    pending = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        continued = stripped.endswith("\\")
        pending += f"{stripped.removesuffix(chr(92))} "
        if not continued:
            if pending.split():
                instructions.append(pending.split())
            pending = ""
    if pending.split():
        instructions.append(pending.split())
    return instructions


def _dockerfile_references(path: str, text: str) -> list[tuple[str, Place]]:
    """Read the image references of one Dockerfile.

    Args:
        path: The file's repository-relative path.
        text: The file's text.

    Returns:
        Each `FROM` image, resolved through the `ARG` defaults declared before the first `FROM`, and each `--from=`
        image of a `COPY` or `ADD`, in file order.

    Raises:
        Unreadable: When a `FROM` names a variable with no default.
    """
    arguments: dict[str, str | None] = {}
    stages: set[str] = set()
    found: list[tuple[str, Place]] = []
    seen_from = False
    for words in _instructions(text):
        instruction = words[0].upper()
        if instruction == "ARG" and not seen_from:
            name, equals, default = words[1].partition("=") if len(words) > 1 else ("", "", "")
            arguments[name] = default if equals else None
        elif instruction == "FROM":
            seen_from = True
            image = next((word for word in words[1:] if not word.startswith("--")), None)
            if image is None:
                continue
            if "$" in _split(image)[0]:
                image = _VARIABLE.sub(lambda match: _argument(path, arguments, match), image)
            found.append((image, "from"))
            lowered = [word.lower() for word in words]
            if "as" in lowered[:-1]:
                stages.add(lowered[lowered.index("as") + 1])
        elif instruction in {"COPY", "ADD"}:
            for word in words[1:]:
                source = word.removeprefix("--from=") if word.startswith("--from=") else None
                if source is not None and not source.isdigit() and source.lower() not in stages:
                    found.append((source, "copy-from"))
    return found


def _argument(path: str, arguments: dict[str, str | None], match: re.Match[str]) -> str:
    """Resolve one variable of a `FROM` through the `ARG` defaults.

    Args:
        path: The Dockerfile's path.
        arguments: Each `ARG` declared before the first `FROM`, with its default or None.
        match: The variable's match.

    Returns:
        The default.

    Raises:
        Unreadable: When the variable has no default.
    """
    name = match.group(1) or match.group(2)
    default = arguments.get(name)
    if default is None:
        raise Unreadable(path, f"FROM names ${{{name}}}, which has no default")
    return default


def _load(root: Path, path: str) -> Mapping[str, object]:
    """Load one tracked YAML file.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.

    Returns:
        The mapping the file holds.

    Raises:
        Unreadable: When the file does not load.
    """
    document = _workflows.load(root, path)
    if document is None:
        raise Unreadable(path, _DOES_NOT_PARSE)
    return document


def _images_of(value: object) -> list[str]:
    """Read the image a workflow `container` or a service names.

    Args:
        value: A string, or a mapping holding `image`.

    Returns:
        The image, when there is one.
    """
    image = value.get("image") if isinstance(value, dict) else value
    return [str(image)] if isinstance(image, str) else []


def _file_references(root: Path, path: str) -> list[tuple[str, Place]]:
    """Read the image references of one tracked file that is not a Dockerfile.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.

    Returns:
        The references of the file's place, in file order.

    Raises:
        Unreadable: When the file does not parse, or an Actions image field is an expression.
    """
    name = PurePosixPath(path).name
    if _DEVCONTAINER.fullmatch(path):
        try:
            document = jsonc((root / path).read_bytes().decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as error:
            raise Unreadable(path, _DOES_NOT_PARSE) from error
        return [(image, "devcontainer") for image in _images_of(document)]
    if _COMPOSE.fullmatch(name):
        services = _load(root, path).get("services")
        values = services.values() if isinstance(services, dict) else []
        return [(image, "compose") for service in values for image in _images_of(service)]
    jobs = _load(root, path).get("jobs")
    found: list[tuple[str, Place]] = []
    for job in jobs.values() if isinstance(jobs, dict) else []:
        if not isinstance(job, dict):
            continue
        services = job.get("services")
        values = services.values() if isinstance(services, dict) else []
        found.extend((image, "container") for image in _images_of(job.get("container")))
        found.extend((image, "services") for service in values for image in _images_of(service))
    if any("${{" in image for image, _ in found):
        raise Unreadable(path, _EXPRESSION)
    return found


def image_pins(root: Path, language: Language) -> tuple[Pin, ...]:
    """Read every image reference naming one of the language's images, in each place the language reads.

    Args:
        root: The repository's root.
        language: The language.

    Returns:
        A pin per reference, in path order: its name as written less its tag and digest, and its tag, else its digest,
        else the empty text.

    Raises:
        Unreadable: When a file that holds image references does not read.
    """
    workflows = set(_workflows.workflows(root))
    pins: list[Pin] = []
    for path in sorted(tracked(root)):
        name = PurePosixPath(path).name
        if _commands.is_dockerfile(path):
            try:
                text = (root / path).read_bytes().decode("utf-8")
            except UnicodeDecodeError as error:
                raise Unreadable(path, _DOES_NOT_PARSE) from error
            references = _dockerfile_references(path, text)
        elif path in workflows or _COMPOSE.fullmatch(name) or _DEVCONTAINER.fullmatch(path):
            references = _file_references(root, path)
        else:
            continue
        for reference, place in references:
            image, value = _split(reference)
            normalised = _normalised(image)
            if any(place in places and matches(normalised, value) for matches, places in _IMAGES[language]):
                pins.append(Pin(path, image, value))
    return tuple(pins)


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
