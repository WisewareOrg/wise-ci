"""Reads the repository's `wise-ci.toml`."""

import tomllib
from pathlib import Path


def stated(dotted: str, optional: bool = False, root: Path = Path()) -> list[str]:
    """Read the strings `wise-ci.toml` states under a dotted key.

    Args:
        dotted: The table and key, such as `cpp.test`.
        optional: Whether an absent or empty key is no strings rather than an error.
        root: The directory holding `wise-ci.toml`.

    Returns:
        The strings, one for a string value.

    Raises:
        KeyError: The file or the key is absent or empty, unless optional, or the value is not a string or a list of
            strings.
    """
    path = root / "wise-ci.toml"
    value = tomllib.loads(path.read_text()) if path.is_file() else {}
    try:
        for part in dotted.split("."):
            value = value[part]
    except KeyError:
        if optional:
            return []
        raise KeyError(dotted) from None
    strings = [value] if isinstance(value, str) else value
    if not isinstance(strings, list) or not all(isinstance(each, str) for each in strings):
        raise KeyError(dotted)
    if not strings and not optional:
        raise KeyError(dotted)
    return strings
