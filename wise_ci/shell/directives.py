"""COD-3's read of ShellCheck's `disable` directives: each names a code and carries a reason."""

import re

_DISABLE = re.compile(r"#\s*shellcheck\s+(?:\S+\s+)*?disable=([^\s#]*)(?P<rest>.*)$")
_REASON = re.compile(r"^\s*#\s*\S")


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
