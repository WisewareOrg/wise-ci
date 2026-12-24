"""The clang-format floor: one root `.clang-format` equal to the shipped file, and no other."""

from pathlib import Path, PurePosixPath

import yaml

from wise_ci._toolchain import tracked

SHIPPED = Path(__file__).with_name("clang-format-floor.yml")
ROOT_FILE = ".clang-format"
_NAMES = frozenset({".clang-format", "_clang-format"})


def failures(root: Path) -> tuple[str, ...]:
    """Find what keeps the repository from holding exactly the shipped clang-format configuration.

    Args:
        root: The repository's root.

    Returns:
        One line for a missing root `.clang-format`, a root file that is not valid YAML or differs from the shipped floor,
        and one for each other tracked `.clang-format` or `_clang-format`, in path order.
    """
    paths = sorted(tracked(root))
    lines: dict[str, str] = {}
    if ROOT_FILE not in paths:
        lines[ROOT_FILE] = f"{ROOT_FILE}: missing at the repository root"
    else:
        try:
            held = yaml.safe_load((root / ROOT_FILE).read_bytes().decode("utf-8"))
        except (UnicodeDecodeError, yaml.YAMLError):
            lines[ROOT_FILE] = f"{ROOT_FILE}: not valid YAML"
        else:
            if held != yaml.safe_load(SHIPPED.read_text(encoding="utf-8")):
                lines[ROOT_FILE] = f"{ROOT_FILE}: differs from the shipped clang-format floor"
    for path in paths:
        if path != ROOT_FILE and PurePosixPath(path).name in _NAMES:
            lines[path] = f"{path}: a clang-format file besides the root {ROOT_FILE}"
    return tuple(lines[path] for path in sorted(lines))
