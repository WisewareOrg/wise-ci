"""Reads which commands install a Node project's packages by something other than `npm ci` (TS-7)."""

from wise_ci._commands import Command

_SUBCOMMANDS = {
    "npm": frozenset({"install", "i", "add"}),
    "yarn": frozenset({"install", "add"}),
    "pnpm": frozenset({"install", "i", "add"}),
    "bun": frozenset({"install", "add"}),
}


def fails(command: Command) -> bool:
    """Tell whether a command installs packages other than by `npm ci`.

    Args:
        command: The command.

    Returns:
        True when its first words are `npm`, `yarn`, `pnpm` or `bun` with an install subcommand, or `yarn` alone. A first
        word that is not a literal passes, since which manager a variable names is not in the tree.
    """
    manager = command.words[0] if command.words else None
    if manager not in _SUBCOMMANDS:
        return False
    if manager == "yarn" and len(command.words) == 1:
        return True
    return len(command.words) > 1 and command.words[1] in _SUBCOMMANDS[manager]
