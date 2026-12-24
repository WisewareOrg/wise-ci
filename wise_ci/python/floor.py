"""Judges `python`'s floor (PY-1 to PY-5, LANG-6): a repository's `[tool.ruff]` equals the shipped table."""

import json
import re
import tomllib
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import Any

from wise_ci import _toolchain

FLOOR = Path(__file__).with_name("ruff-floor.toml")
PYPROJECT = "pyproject.toml"
STRAY_FILES = ("ruff.toml", ".ruff.toml")
MIN_PYTHON = (3, 12)
_LOWER_BOUND = re.compile(r"(?:>=|==|~=)\s*(\d+)\.(\d+)")
_SETS = ("lint.select", "lint.ignore")
_PASTE = f"{PYPROJECT}: [tool.ruff] must equal wise-ci's python/ruff-floor.toml; paste that file's table"


def _walk(shipped: Mapping[str, Any], repository: Mapping[str, Any], prefix: str) -> list[str]:
    """Name the keys under one table that differ.

    Args:
        shipped: The shipped table.
        repository: The repository's table at the same place.
        prefix: The dotted path of both, with its trailing dot, empty at `[tool.ruff]`.

    Returns:
        The differing dotted keys.
    """
    found: list[str] = []
    for key in set(shipped) | set(repository):
        dotted = f"{prefix}{key}"
        if not prefix and key == "src":
            continue
        if key not in shipped or key not in repository:
            found.append(dotted)
            continue
        ours, theirs = shipped[key], repository[key]
        if isinstance(ours, Mapping) and isinstance(theirs, Mapping):
            found.extend(_walk(ours, theirs, f"{dotted}."))
        elif dotted in _SETS and isinstance(ours, list) and isinstance(theirs, list):
            if {repr(item) for item in ours} != {repr(item) for item in theirs}:
                found.append(dotted)
        elif ours != theirs:
            found.append(dotted)
    return found


def differences(shipped: Mapping[str, Any], repository: Mapping[str, Any]) -> tuple[str, ...]:
    """Name the keys of a repository's `[tool.ruff]` that differ from the shipped table.

    `src` is excepted at the top level; `lint.select` and `lint.ignore` compare as sets, every other list in order.

    Args:
        shipped: The shipped `[tool.ruff]` table.
        repository: The repository's `[tool.ruff]` table, empty when it has none.

    Returns:
        The dotted keys that differ, relative to `[tool.ruff]`, sorted.
    """
    return tuple(sorted(_walk(shipped, repository, "")))


def _requires_python(project: object) -> list[str]:
    """Check the `requires-python` lower bound.

    Args:
        project: The parsed `[project]` table, or what stands in its place.

    Returns:
        The problem line, or nothing when the lower bound is at least the minimum.
    """
    floor = ".".join(map(str, MIN_PYTHON))
    if not isinstance(project, dict) or "requires-python" not in project:
        return [f"{PYPROJECT}: [project] requires-python: missing, lower bound must be >= {floor}"]
    spec = project["requires-python"]
    match = _LOWER_BOUND.search(spec) if isinstance(spec, str) else None
    if match is None or (int(match[1]), int(match[2])) < MIN_PYTHON:
        return [f"{PYPROJECT}: [project] requires-python: lower bound must be >= {floor}, found {json.dumps(spec)}"]
    return []


def problems(root: Path) -> tuple[str, ...]:
    """List what the repository's ruff configuration gets wrong against the floor.

    Args:
        root: The repository's root.

    Returns:
        One line per failure, empty when the part passes.
    """
    path = root / PYPROJECT
    if not path.is_file():
        return (f"{PYPROJECT}: missing at the repository root",)
    try:
        document = tomllib.loads(path.read_bytes().decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        return (f"{PYPROJECT}: not valid TOML: {error}",)
    shipped = tomllib.loads(FLOOR.read_text(encoding="utf-8"))["tool"]["ruff"]
    tool = document.get("tool", {})
    ruff = tool.get("ruff", {}) if isinstance(tool, dict) else {}
    found = [f"{PYPROJECT}: [tool.ruff] {key}: differs from the floor" for key in differences(shipped, ruff)]
    if found:
        found.append(_PASTE)
    tracked = _toolchain.tracked(root)
    stray: list[tuple[str, str]] = []
    for name in tracked:
        base = PurePosixPath(name).name
        if base in STRAY_FILES:
            stray.append((name, f"{name}: not allowed by the floor"))
        elif base == PYPROJECT and name != PYPROJECT:
            try:
                nested = tomllib.loads((root / name).read_bytes().decode("utf-8")).get("tool", {})
            except (UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
                stray.append((name, f"{name}: not valid TOML: {error}"))
                continue
            if "ruff" in nested:
                stray.append((name, f"{name}: [tool.ruff] not allowed by the floor"))
    found.extend(line for _, line in sorted(stray))
    found.extend(_requires_python(document.get("project")))
    return tuple(found)
