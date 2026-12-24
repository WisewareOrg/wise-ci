"""No ADR is more than one rev past the rev its number has on the repository's default branch.

See README.md; the rule is `docs/decisions/README.md`'s.
"""

import subprocess
import sys
from pathlib import Path

from .check_adr_revs import ADR_FILE, HEAD_REV, current_revs

DECISIONS = "docs/decisions/"


def git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    """Run a git command in `root`, capturing its output as bytes.

    Args:
        root: The directory git runs in.
        *args: The arguments passed to the command.

    Returns:
        The completed process.
    """
    return subprocess.run(["git", *args], cwd=root, capture_output=True, check=True)


def fetch_default_branch(root: Path) -> None:
    """Fetch the remote's default branch into FETCH_HEAD.

    Args:
        root: The directory git runs in.

    Raises:
        subprocess.CalledProcessError: When the fetch fails, after git's stderr is written out.
    """
    try:
        git(root, "fetch", "-q", "origin", "HEAD")
    except subprocess.CalledProcessError as error:
        sys.stderr.write(error.stderr.decode(errors="replace"))
        raise


def default_branch_revs(root: Path) -> tuple[dict[str, int], int]:
    """The head rev of each ADR number on the default branch, and how many ADR files were read.

    A number carried by two files, or by a file without exactly one head rev, has no entry.

    Args:
        root: The directory git runs in.

    Returns:
        Each ADR number's head rev, and how many ADR files were read.
    """
    listing = git(root, "ls-tree", "-z", "FETCH_HEAD", DECISIONS).stdout
    revs, carriers, files_read = {}, {}, 0
    for entry in listing.split(b"\0"):
        if not entry:
            continue
        meta, _, path = entry.decode().partition("\t")
        _, kind, sha = meta.split()
        match = ADR_FILE.match(path.removeprefix(DECISIONS))
        if kind != "blob" or not match:
            continue
        files_read += 1
        number = match.group(1)
        carriers[number] = carriers.get(number, 0) + 1
        text = git(root, "cat-file", "blob", sha).stdout.decode("utf-8-sig", errors="replace")
        heads = HEAD_REV.findall(text)
        if len(heads) == 1:
            revs[number] = int(heads[0])
    return {n: rev for n, rev in revs.items() if carriers[n] == 1}, files_read


def main(root: Path) -> int:
    """Fail when an ADR is more than one rev past its rev on the default branch.

    Args:
        root: The repository root; unused, since the check reads the working directory.

    Returns:
        1 if any ADR is too far ahead, else 0.
    """
    cwd = Path.cwd()
    decisions = cwd / "docs" / "decisions"

    fetch_default_branch(cwd)
    released, files_read = default_branch_revs(cwd)
    revs, _ = current_revs(decisions, [])

    carriers = {}
    for path in sorted(decisions.iterdir()):
        match = ADR_FILE.match(path.name)
        if match:
            carriers.setdefault(match.group(1), []).append(path.name)

    problems = []
    for number, rev in sorted(revs.items()):
        if len(carriers[number]) > 1:
            continue
        default_rev = released.get(number, 0)
        if rev <= default_rev + 1:
            continue
        path = f"{DECISIONS}{carriers[number][0]}"
        if default_rev:
            problems.append(f"{path} is at rev {rev}, but the default branch is at rev {default_rev}")
        else:
            problems.append(f"{path} is at rev {rev}, but no rev of it is readable on the default branch")
    if problems:
        print(f"check_adr_release: {len(problems)} problem(s):", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        return 1
    print(f"{files_read} ADR(s) read from the default branch; every ADR at most one rev past its release")
    return 0
