"""The Prettier floor: one root `.prettierrc.json` equal as data to the shipped one, and no other configuration."""

import json
import re
from pathlib import Path, PurePosixPath

from wise_ci._toolchain import tracked

SHIPPED = Path(__file__).with_name("prettier-floor.json")
ROOT_FILE = ".prettierrc.json"
_FORM = re.compile(r"\.prettierrc(\..+)?|prettier\.config\..+")
_BESIDES = "a Prettier configuration besides the root .prettierrc.json"


def _has_prettier_key(root: Path, path: str) -> bool:
    """Tell whether a tracked `package.json` holds a `prettier` key.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.

    Returns:
        True when the file parses as a JSON object with the key.
    """
    try:
        document = json.loads((root / path).read_bytes().decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return False
    return isinstance(document, dict) and "prettier" in document


def failures(root: Path) -> tuple[str, ...]:
    """Find what keeps the repository from holding exactly the shipped Prettier configuration.

    Args:
        root: The repository's root.

    Returns:
        One line for a root `.prettierrc.json` that is missing, is not valid JSON or differs from the shipped floor, and
        one for each other Prettier configuration form (`.prettierrc`, `.prettierrc.*`, `prettier.config.*`, or a
        `prettier` key of a `package.json`), in path order.
    """
    paths = sorted(tracked(root))
    lines: dict[str, str] = {}
    if ROOT_FILE not in paths:
        lines[ROOT_FILE] = f"{ROOT_FILE}: missing at the repository root"
    else:
        try:
            held = json.loads((root / ROOT_FILE).read_bytes().decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            lines[ROOT_FILE] = f"{ROOT_FILE}: not valid JSON"
        else:
            if held != json.loads(SHIPPED.read_text(encoding="utf-8")):
                lines[ROOT_FILE] = f"{ROOT_FILE}: differs from the shipped Prettier floor"
    for path in paths:
        name = PurePosixPath(path).name
        if path != ROOT_FILE and (_FORM.fullmatch(name) or (name == "package.json" and _has_prettier_key(root, path))):
            lines[path] = f"{path}: {_BESIDES}"
    return tuple(lines[path] for path in sorted(lines))
