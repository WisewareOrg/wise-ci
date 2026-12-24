"""Reads the repository's `wise-ci.toml`: the only code that opens it."""

import subprocess
import sys
import tomllib
from enum import StrEnum
from pathlib import Path
from typing import NamedTuple

FILE = "wise-ci.toml"
NO_SYSTEM = "not judged: wise-ci.toml states no [tests] system, which this check requires (README § Versioning)"


class ConfigError(Exception):
    """The repository's `wise-ci.toml` is not valid; the message names the line or the key at fault."""


class Ecosystem(StrEnum):
    """The closed set of ecosystems an audit record may name, each as OSV spells it.

    Attributes:
        PYPI: Python packages.
        GO: Go modules.
        NPM: npm packages.
        GIT: Git-hosted sources, as OSV spells them.
    """

    PYPI = "PyPI"
    GO = "Go"
    NPM = "npm"
    GIT = "GIT"


class Record(NamedTuple):
    """One `[[audit.not-exploitable]]` entry.

    Attributes:
        ecosystem: The ecosystem whose audit the record is for.
        id: The advisory ID, or one of its aliases.
        package: The affected package.
        reason: Why the vulnerable code path cannot be reached.
    """

    ecosystem: Ecosystem
    id: str
    package: str
    reason: str


class Config(NamedTuple):
    """The repository's `wise-ci.toml`, read.

    Attributes:
        system: The `[tests] system` locations, `()` when stated empty, or None when absent.
        product_code: The `[tests] product-code` locations, `()` when absent.
        prepare: The `[environment] prepare` argv, or None when absent.
        not_exploitable: The `[[audit.not-exploitable]]` records, `()` when absent.
        cpp_compile_commands: The `[cpp] compile-commands` paths, or None when absent.
        cpp_test: The `[cpp] test` argv, or None when absent.
        cpp_junit: The `[cpp] junit` path, or None when absent.
    """

    system: tuple[str, ...] | None
    product_code: tuple[str, ...]
    prepare: tuple[str, ...] | None
    not_exploitable: tuple[Record, ...]
    cpp_compile_commands: tuple[str, ...] | None
    cpp_test: tuple[str, ...] | None
    cpp_junit: str | None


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


def _strings(table: dict[str, object], key: str, section: str) -> tuple[str, ...] | None:
    """Take a list of strings out of a table.

    Args:
        table: The table holding it.
        key: The key.
        section: The table's name, for the message.

    Returns:
        The strings, or None when the key is absent.

    Raises:
        ConfigError: When the value is not a list of strings.
    """
    value = table.get(key)
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ConfigError(f"[{section}] {key} must be a list of strings")
    return tuple(value)


def _string(table: dict[str, object], key: str, section: str) -> str | None:
    """Take a string out of a table.

    Args:
        table: The table holding it.
        key: The key.
        section: The table's name, for the message.

    Returns:
        The string, or None when the key is absent.

    Raises:
        ConfigError: When the value is not a string.
    """
    value = table.get(key)
    if value is not None and not isinstance(value, str):
        raise ConfigError(f"[{section}] {key} must be a string")
    return value


def _records(audit: dict[str, object]) -> tuple[Record, ...]:
    """Read the `[[audit.not-exploitable]]` entries.

    Args:
        audit: The `[audit]` table.

    Returns:
        The records, in file order.

    Raises:
        ConfigError: When the value is not an array of tables, an entry holds an unknown key or lacks one, a value
            is not a string, or the ecosystem is not one of the closed set.
    """
    entries = audit.get("not-exploitable", [])
    if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
        raise ConfigError("[audit] not-exploitable must be an array of tables")
    records = []
    for entry in entries:
        for name in entry:
            if name not in Record._fields:
                raise ConfigError(f"unknown key {name!r} in [[audit.not-exploitable]]")
        for name in Record._fields:
            if name not in entry:
                raise ConfigError(f"[[audit.not-exploitable]] lacks the key {name!r}")
            if not isinstance(entry[name], str):
                raise ConfigError(f"[[audit.not-exploitable]] {name} must be a string")
        try:
            ecosystem = Ecosystem(entry["ecosystem"])
        except ValueError as error:
            allowed = ", ".join(repr(member.value) for member in Ecosystem)
            raise ConfigError(
                f"[[audit.not-exploitable]] ecosystem {entry['ecosystem']!r} is not one of {allowed}"
            ) from error
        records.append(Record(ecosystem, entry["id"], entry["package"], entry["reason"]))
    return tuple(records)


def read(root: Path) -> Config | None:
    """Read the repository's `wise-ci.toml`.

    Args:
        root: The repository's root.

    Returns:
        The configuration, or None when no `wise-ci.toml` is tracked at the root.

    Raises:
        ConfigError: When the file does not decode or parse, holds an unknown table or key, a value of the wrong
            type or an empty `prepare`, `[cpp] test` or `[cpp] compile-commands`.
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
        if name not in ("audit", "cpp", "environment", "tests"):
            raise ConfigError(f"unknown key {name!r}")
    environment = _table(data, "environment", {"prepare"})
    tests = _table(data, "tests", {"system", "product-code"})
    audit = _table(data, "audit", {"not-exploitable"})
    cpp = _table(data, "cpp", {"compile-commands", "test", "junit"})
    prepare = _strings(environment, "prepare", "environment")
    if prepare is not None and not prepare:
        raise ConfigError("[environment] prepare must not be empty")
    compile_commands = _strings(cpp, "compile-commands", "cpp")
    test = _strings(cpp, "test", "cpp")
    for key, value in (("compile-commands", compile_commands), ("test", test)):
        if value is not None and not value:
            raise ConfigError(f"[cpp] {key} must not be empty")
    return Config(
        _strings(tests, "system", "tests"),
        _strings(tests, "product-code", "tests") or (),
        prepare,
        _records(audit),
        compile_commands,
        test,
        _string(cpp, "junit", "cpp"),
    )


def load(root: Path, check: str) -> Config | None:
    """Read the repository's `wise-ci.toml` for a check, which ends not judged when the file is not valid.

    Args:
        root: The repository's root.
        check: The check's name, for the line it prints.

    Returns:
        What `read` returns.
    """
    from wise_ci._runner import Verdict  # here, since `_runner` imports this module

    try:
        return read(root)
    except ConfigError:
        print(f"{check}: {FILE} is not valid; its row in the table names the cause", file=sys.stderr)
        sys.exit(Verdict.NOT_JUDGED)
