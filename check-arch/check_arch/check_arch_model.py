"""The model stage: validates the architecture model, regenerates its Mermaid diagrams, splices
them into `docs/ARCHITECTURE.md`, and fails on any difference between `HEAD` and the worktree under
`docs/architecture/` and in that document. Running it rewrites those files in the worktree.

Clearing `generated/`, `--intent-to-add` and `HEAD` each catch exactly one defect: an orphaned
artifact, an uncommitted artifact, and a stale or hand-edited one.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .likec4 import run, validate

_MARKER = re.compile(r"<!-- arch-export:(begin|end) (\S+) -->")
_FENCE = re.compile(r"^\s*```", re.MULTILINE)


def _fail(message: str) -> int:
    print(f"check-arch: {message}", file=sys.stderr)
    return 1


def splice(root: Path) -> int:
    """Rewrite each `arch-export` marker pair in `docs/ARCHITECTURE.md` from its artifact.

    Prints the failure to stderr and returns 1 on a missing document, no markers, an odd count, a
    malformed pair, or an artifact that escapes `docs/architecture/`, is missing, resolves outside
    it through a symlink, is not a regular file, or contains a fence marker. Writes only on change.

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
    markers = [(m.group(1), m.group(2), m.start(), m.end()) for m in _MARKER.finditer(text)]

    if not markers:
        return _fail("no arch-export markers found in docs/ARCHITECTURE.md")
    if len(markers) % 2 != 0:
        return _fail("odd number of arch-export markers — an unpaired begin or end")

    out = ""
    cursor = 0
    for begin, end in zip(markers[::2], markers[1::2], strict=True):
        begin_kind, name, _, begin_end = begin
        end_kind, end_name, end_start, _ = end
        if begin_kind != "begin" or end_kind != "end" or name != end_name:
            return _fail(
                f"malformed marker pair: '{begin_kind} {name}' followed by '{end_kind} {end_name}'"
            )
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
        if not body.endswith("\n"):
            body += "\n"
        if _FENCE.search(body):
            return _fail(f"{name}: contains a ``` fence marker, which would break the generated fence")
        out += text[cursor:begin_end] + "\n\n```mermaid\n" + body + "```\n\n"
        cursor = end_start
    out += text[cursor:]

    if out != text:
        target.write_bytes(out.encode("utf-8"))
    print(
        f"check-arch: Spliced {len(markers) // 2} generated diagram(s) into docs/ARCHITECTURE.md"
        f"{' (already current)' if out == text else ''}."
    )
    return 0


def main(root: Path) -> int:
    """Run the model stage over the repository at `root`; return 0 when it passes, else 1."""
    model = root / "docs" / "architecture" / "model"
    generated = root / "docs" / "architecture" / "generated"
    if not validate(model):
        return 1
    shutil.rmtree(generated, ignore_errors=True)
    run("codegen", "mermaid", str(model), "-o", str(generated))
    if splice(root) != 0:
        return 1
    subprocess.run(
        ["git", "add", "--intent-to-add", "--", "docs/architecture/"], cwd=root, check=True
    )
    diff = subprocess.run(
        ["git", "diff", "--exit-code", "HEAD", "--", "docs/architecture/", "docs/ARCHITECTURE.md"],
        cwd=root,
    )
    return 1 if diff.returncode != 0 else 0
