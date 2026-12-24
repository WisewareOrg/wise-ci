"""COD-3's read of ShellCheck's `disable` directives: each names a code and carries a reason."""

import re

_DISABLE = re.compile(r"#\s*shellcheck\s+(?:\S+\s+)*?disable=([^\s#]*)(?P<rest>.*)$")
_REASON = re.compile(r"^\s*#\s*\S")
_VALUE = re.compile(r"(?<=disable=)[^\s#]*")
NO_CODE = "SC9999"


def unexplained(text: str) -> tuple[int, ...]:
    """List the `# shellcheck disable=` directives that name no code or carry no reason.

    Args:
        text: A script's text.

    Returns:
        The 1-based lines whose directive names no code, names `all`, or has no text after a second `#`.
    """
    lines = []
    for number, line in enumerate(text.splitlines(), start=1):
        found = _DISABLE.search(line)
        if found is None:
            continue
        codes = [code for code in found.group(1).split(",") if code]
        if not codes or "all" in codes or _REASON.match(found.group("rest")) is None:
            lines.append(number)
    return tuple(lines)


def disables(text: str) -> tuple[tuple[int, tuple[str, ...]], ...]:
    """List the `# shellcheck disable=` directives of a text with the codes each names.

    Args:
        text: A script's text.

    Returns:
        Each directive's 1-based line and its codes in order, `()` where it names none.
    """
    found = []
    for number, line in enumerate(text.splitlines(), start=1):
        directive = _DISABLE.search(line)
        if directive is not None:
            found.append((number, tuple(code for code in directive.group(1).split(",") if code)))
    return tuple(found)


def blanked(text: str) -> str:
    """Make a text whose `# shellcheck disable=` directives suppress nothing, every line kept where it was.

    Args:
        text: A script's text.

    Returns:
        The text with each directive's codes replaced by a code no finding has.
    """
    return "\n".join(_VALUE.sub(NO_CODE, line) if _DISABLE.search(line) else line for line in text.split("\n"))
