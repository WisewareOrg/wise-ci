"""The second Node pins a repository's own files hold, which LANG-3 fails beside the root pin."""

from pathlib import Path, PurePosixPath

from wise_ci._toolchain import Pin, tracked

_VERSION_FILES = frozenset({".nvmrc", ".node-version"})


def own_pins(root: Path) -> tuple[Pin, ...]:
    """Read every second Node pin the repository's own files hold.

    Args:
        root: The repository's root.

    Returns:
        A pin for each tracked `.nvmrc` and `.node-version`, named by the file's base name, its first line the value.
    """
    pins: list[Pin] = []
    for path in sorted(tracked(root)):
        name = PurePosixPath(path).name
        if name in _VERSION_FILES:
            text = (root / path).read_text(encoding="utf-8", errors="replace")
            pins.append(Pin(path, name, text.splitlines()[0].strip() if text.strip() else ""))
    return tuple(pins)
