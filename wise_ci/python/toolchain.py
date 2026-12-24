"""Judges `python`'s toolchain rule (LANG-3): one exact interpreter pin in a root `.python-version`, no other."""

import re
from pathlib import Path, PurePosixPath

from wise_ci import _shebang, _toolchain
from wise_ci.python.file_set import file_set

PIN_FILE = ".python-version"
SHEBANG_PREFIX = "#!/usr/bin/env "
_EXACT = re.compile(r"\d+\.\d+\.\d+")


def _is_one_exact_pin(text: str) -> bool:
    """Say whether a `.python-version` holds one `X.Y.Z` line, beside comments and blank lines.

    Args:
        text: The file's content.

    Returns:
        True when exactly one line is neither blank nor a comment, and it is `X.Y.Z`.
    """
    lines = [line.strip() for line in text.splitlines()]
    kept = [line for line in lines if line and not line.startswith("#")]
    return len(kept) == 1 and _EXACT.fullmatch(kept[0]) is not None


def problems(root: Path) -> tuple[str, ...]:
    """List what the repository's interpreter pin gets wrong.

    Args:
        root: The repository's root.

    Returns:
        One line per failure, empty when the part passes.

    Raises:
        Unreadable: When a file a pin reader needs cannot be read, so the part is not judged.
    """
    tracked = _toolchain.tracked(root)
    found: list[str] = []
    if PIN_FILE not in tracked:
        found.append(f"no {PIN_FILE} at the root")
    elif not _is_one_exact_pin((root / PIN_FILE).read_bytes().decode("utf-8", errors="replace")):
        found.append(f"{PIN_FILE}: not one X.Y.Z line")
    found.extend(
        f"{path}: a {PIN_FILE} below the root"
        for path in tracked
        if path != PIN_FILE and PurePosixPath(path).name == PIN_FILE
    )
    others = (
        *_toolchain.mise_pins(root, {"core:python"}),
        *_toolchain.image_pins(root, "python"),
        *_toolchain.setup_pins(root, "actions/setup-python", {"python-version", "python-version-file"}),
        *_toolchain.setup_pins(root, "astral-sh/setup-uv", {"python-version"}),
        *_toolchain.managers(root, "python"),
    )
    found.extend(_toolchain.second_pin(pin) for pin in others)
    for path in sorted(file_set(root)):
        found_line = _shebang.read(root / path)
        if found_line is not None and not found_line.line.startswith(SHEBANG_PREFIX):
            found.append(f"{path}: first line is not #!/usr/bin/env followed by a space: {found_line.line}")
    return tuple(found)
