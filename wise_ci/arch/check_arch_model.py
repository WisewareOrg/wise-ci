"""The model stage: validate, regenerate, splice, and diff against `HEAD`.

The README's § The model half states the steps.
"""

import contextlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .likec4 import run, validate

NAME = __name__.split(".")[1]

_MARKER = re.compile(r"<!-- arch-export:(begin|end) (\S+) -->")
_FENCE = re.compile(r"^\s*```", re.MULTILINE)


def _fail(message: str) -> int:
    """Print an `arch:` failure message to stderr.

    Args:
        message: The failure message.

    Returns:
        1, the failing exit status.
    """
    print(f"{NAME}: {message}", file=sys.stderr)
    return 1


def splice(root: Path) -> int:
    """Rewrite each `arch-export` marker pair in `docs/ARCHITECTURE.md` from its artifact.

    Prints a failure to stderr and returns 1; writes only on change.

    Args:
        root: The repository root.

    Returns:
        0 on success, 1 on failure.
    """
    target = root / "docs" / "ARCHITECTURE.md"
    artifact_root = root / "docs" / "architecture"
    if not target.exists():
        return _fail("docs/ARCHITECTURE.md not found")
    text = target.read_text(encoding="utf-8")
    markers = list(_MARKER.finditer(text))

    if not markers:
        return _fail("no arch-export markers found in docs/ARCHITECTURE.md")
    if len(markers) % 2 != 0:
        return _fail("odd number of arch-export markers — an unpaired begin or end")

    out = ""
    cursor = 0
    for begin, end in zip(markers[::2], markers[1::2], strict=True):
        begin_kind, name = begin.groups()
        end_kind, end_name = end.groups()
        if begin_kind != "begin" or end_kind != "end" or name != end_name:
            return _fail(f"malformed marker pair: '{begin_kind} {name}' followed by '{end_kind} {end_name}'")
        artifact = os.path.normpath(artifact_root / name)
        if not artifact.startswith(str(artifact_root) + os.sep):
            return _fail(f"{name}: escapes docs/architecture/")
        if not os.path.exists(artifact):
            return _fail(f"{name}: no such generated artifact under docs/architecture/")
        if not os.path.realpath(artifact).startswith(os.path.realpath(artifact_root) + os.sep):
            return _fail(f"{name}: resolves outside docs/architecture/ through a symlink")
        if not os.path.isfile(artifact):
            return _fail(f"{name}: is not a regular file")
        body = Path(artifact).read_text(encoding="utf-8")
        if _FENCE.search(body):
            return _fail(f"{name}: contains a ``` fence marker, which would break the generated fence")
        out += text[cursor : begin.end()] + "\n\n```mermaid\n" + body + "```\n\n"
        cursor = end.start()
    out += text[cursor:]

    if out != text:
        target.write_bytes(out.encode("utf-8"))
    print(
        f"{NAME}: Spliced {len(markers) // 2} generated diagram(s) into docs/ARCHITECTURE.md"
        f"{' (already current)' if out == text else ''}.",
        flush=True,
    )
    return 0


def main(root: Path) -> int:
    """Run the model stage over the repository at `root`.

    Args:
        root: The repository root.

    Returns:
        0 when the model validates, the generated diagrams are spliced, and `git diff` against `HEAD` is empty;
        else 1.
    """
    model = root / "docs" / "architecture" / "model"
    generated = root / "docs" / "architecture" / "generated"
    if not validate(model):
        return 1
    with contextlib.suppress(FileNotFoundError):
        shutil.rmtree(generated)
    run("codegen", "mermaid", str(model), "-o", str(generated))
    if splice(root) != 0:
        return 1
    subprocess.run(["git", "add", "--intent-to-add", "--", "docs/architecture/"], cwd=root, check=True)
    diff = subprocess.run(
        ["git", "diff", "--exit-code", "HEAD", "--", "docs/architecture/", "docs/ARCHITECTURE.md"],
        cwd=root,
    )
    return 1 if diff.returncode != 0 else 0
