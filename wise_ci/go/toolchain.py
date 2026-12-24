"""The second Go pins a repository's own files hold, which LANG-3 fails beside the root pin."""

import json
import subprocess
from pathlib import Path, PurePosixPath

from wise_ci._toolchain import Pin, Unreadable, tracked
from wise_ci.go import environment

_VERSION_FILE = ".go-version"
_MODULE_FILE = "go.mod"
_WORK_FILE = "go.work"


def _module_toolchain(root: Path, path: str) -> str:
    """Read the `Toolchain` of one `go.mod`.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.

    Returns:
        The toolchain the file names, or the empty text.

    Raises:
        Unreadable: When `go` is not on `PATH` or cannot read the file.
    """
    try:
        done = subprocess.run(
            ["go", "mod", "edit", "-json", path],
            cwd=root,
            env=environment.child_env(),
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError as error:
        raise Unreadable(None, "go is not on PATH") from error
    if done.returncode != 0:
        lines = [line for line in done.stderr.splitlines() if line.strip()]
        reason = f"go mod edit -json exited {done.returncode}"
        raise Unreadable(path, f"{reason}: {lines[-1]}" if lines else reason)
    return str(json.loads(done.stdout).get("Toolchain", ""))


def _work_toolchains(root: Path, path: str) -> list[str]:
    """Read the `toolchain` lines of one `go.work`, as text.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.

    Returns:
        The word after `toolchain` on each line whose first word, outside a `//` comment, is `toolchain`.

    Raises:
        Unreadable: When the file is not UTF-8.
    """
    try:
        text = (root / path).read_bytes().decode("utf-8")
    except UnicodeDecodeError as error:
        raise Unreadable(path, "does not parse") from error
    found = []
    for line in text.splitlines():
        words = line.split("//", 1)[0].split()
        if len(words) > 1 and words[0] == "toolchain":
            found.append(words[1])
    return found


def own_pins(root: Path) -> tuple[Pin, ...]:
    """Read every second Go pin the repository's own files hold.

    Args:
        root: The repository's root.

    Returns:
        A pin for each tracked `.go-version`, its first line the value, and for the `Toolchain` of each tracked
        `go.mod` and each `toolchain` line of a tracked `go.work`.

    Raises:
        Unreadable: When `go` cannot read a `go.mod`, or a `go.work` is not UTF-8.
    """
    pins: list[Pin] = []
    for path in sorted(tracked(root)):
        name = PurePosixPath(path).name
        if name == _VERSION_FILE:
            text = (root / path).read_text(encoding="utf-8", errors="replace")
            pins.append(Pin(path, name, text.splitlines()[0].strip() if text.strip() else ""))
        elif name == _MODULE_FILE:
            value = _module_toolchain(root, path)
            if value:
                pins.append(Pin(path, "toolchain", value))
        elif name == _WORK_FILE:
            pins.extend(Pin(path, "toolchain", value) for value in _work_toolchains(root, path))
    return tuple(pins)
