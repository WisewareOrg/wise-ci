"""The EditorConfig floor shfmt reads, and the flags `format` derives from it."""

from pathlib import Path

from editorconfig import get_properties

FLOOR: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("indent_style", "space", ()),
    ("indent_size", "2", ("-i", "2")),
    ("switch_case_indent", "true", ("-ci",)),
    ("binary_next_line", "true", ("-bn",)),
)
IGNORE = "ignore"


def flags() -> tuple[str, ...]:
    """Give the shfmt flags the floor stands for.

    Returns:
        Each entry's flags, in the floor's order.
    """
    return tuple(flag for _name, _value, entry_flags in FLOOR for flag in entry_flags)


def missing(root: Path, path: str) -> tuple[str, ...]:
    """List the lines a file's EditorConfig properties lack to meet the floor.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.

    Returns:
        The line to write for each floor property the file does not resolve to the floor's value, in the floor's
        order, then `ignore = false` when the file resolves `ignore = true`.
    """
    properties = get_properties(str(root / path))
    lines = [f"{name} = {value}" for name, value, _flags in FLOOR if properties.get(name) != value]
    if properties.get(IGNORE, "").lower() == "true":
        lines.append(f"{IGNORE} = false")
    return tuple(lines)
