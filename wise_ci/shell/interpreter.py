"""The two predicates of the `interpreter` part: SH-2's interpreters and SH-11's first line."""

JUDGED = frozenset({"bash", "sh"})
FIRST_LINE = "#!/usr/bin/env bash"


def judged(interpreter: str) -> bool:
    """Say whether an interpreter is one a shell script may name.

    Args:
        interpreter: The shebang's interpreter, a basename.

    Returns:
        True for `bash` and `sh`.
    """
    return interpreter in JUDGED


def first_line_ok(line: str) -> bool:
    """Say whether an executable bash script's first line meets SH-11.

    Args:
        line: The first line as written.

    Returns:
        True when the line is exactly `#!/usr/bin/env bash`.
    """
    return line == FIRST_LINE
