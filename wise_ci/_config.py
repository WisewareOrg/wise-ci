"""Reads the repository's `wise-ci.toml`: the only code that opens it."""

import subprocess
import tomllib
from pathlib import Path
from typing import NamedTuple

FILE = "wise-ci.toml"


class ConfigError(Exception):
    """The repository's `wise-ci.toml` is not valid; the message names the line or the key at fault."""


class Config(NamedTuple):
    """The repository's `wise-ci.toml`, read.

    Attributes:
        prepare: The `[environment] prepare` argv, or None when absent.
    """

    prepare: tuple[str, ...] | None


def _tracked(root: Path) -> bool:
    """Say whether `wise-ci.toml` is tracked at the repository's root.

    Args:
        root: The repository's root.

    Returns:
        True when git lists the file.
    """
    done = subprocess.run(["git", "ls-files", "--", FILE], cwd=root, check=True, stdout=subprocess.PIPE, text=True)
    return bool(done.stdout.strip())


def _table(parent: dict[str, object], key: str, allowed: set[str]) -> dict[str, object]:
    """Take a table out of its parent, refusing a value that is not a table and any key it may not hold.

    Args:
        parent: The table holding it.
        key: The table's name.
        allowed: The keys the table may hold.

    Returns:
        The table, empty when absent.

    Raises:
        ConfigError: When the value is not a table or holds an unknown key.
    """
    value = parent.get(key, {})
    if not isinstance(value, dict):
        raise ConfigError(f"{key} must be a table")
    for name in value:
        if name not in allowed:
            raise ConfigError(f"unknown key {name!r} in [{key}]")
    return value


def read(root: Path) -> Config | None:
    """Read the repository's `wise-ci.toml`.

    Args:
        root: The repository's root.

    Returns:
        The configuration, or None when no `wise-ci.toml` is tracked at the root.

    Raises:
        ConfigError: When the file does not decode or parse, holds an unknown table or key, a value of the wrong
            type or an empty `prepare`.
    """
    if not _tracked(root):
        return None
    try:
        data = tomllib.loads((root / FILE).read_bytes().decode("utf-8"))
    except UnicodeDecodeError as error:
        raise ConfigError(f"{FILE} is not UTF-8: {error}") from error
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"{FILE} does not parse: {error}") from error
    for name in data:
        if name != "environment":
            raise ConfigError(f"unknown key {name!r}")
    environment = _table(data, "environment", {"prepare"})
    prepare = environment.get("prepare")
    if prepare is None:
        return Config(None)
    if not isinstance(prepare, list) or not all(isinstance(item, str) for item in prepare):
        raise ConfigError("[environment] prepare must be a list of strings")
    if not prepare:
        raise ConfigError("[environment] prepare must not be empty")
    return Config(tuple(prepare))
