"""No ADR is more than one rev past the rev its number has on the repository's default branch.

See check-adrs/README.md; the rule is `docs/decisions/README.md`'s, the transport ADR 0003 rev 1's.

The default branch is fetched from `origin` (`git fetch origin HEAD`, which the remote resolves to
its default branch) and its ADR heads are read from `FETCH_HEAD`. A fetch that fails is not skipped:
git's own message is written to stderr and the run crashes.

A default-branch ADR counts only when it is a blob named like an ADR and carries exactly one head
rev; its number has no rev there otherwise, and the working-tree ADR is judged against 0. A
working-tree ADR `check_adr_revs` cannot read is left to that stage.
"""

import subprocess
import sys
from pathlib import Path

from .check_adr_revs import ADR_FILE, HEAD_REV, current_revs

DECISIONS = "docs/decisions/"


def git(root, *args, check=True):
    """A git call in `root`, output captured as bytes."""
    return subprocess.run(["git", *args], cwd=root, capture_output=True, check=check)


def fetch_default_branch(root):
    """Fetch the remote's default branch into FETCH_HEAD, at depth 1 only if the clone is shallow."""
    shallow = git(root, "rev-parse", "--is-shallow-repository").stdout.strip() == b"true"
    command = ["fetch", "-q", *(["--depth=1"] if shallow else []), "origin", "HEAD"]
    fetched = git(root, *command, check=False)
    if fetched.returncode != 0:
        sys.stderr.write(fetched.stderr.decode(errors="replace"))
        raise subprocess.CalledProcessError(
            fetched.returncode, ["git", *command], fetched.stdout, fetched.stderr
        )


def default_branch_revs(root):
    """The head rev of each ADR number on the default branch, and how many ADR files were read.
    A number carried by two files, or by a file without exactly one head rev, has no entry."""
    listing = git(root, "ls-tree", "-z", "FETCH_HEAD", DECISIONS).stdout
    revs, carriers, read = {}, {}, 0
    for entry in listing.split(b"\0"):
        if not entry:
            continue
        meta, _, path = entry.decode().partition("\t")
        _, kind, sha = meta.split()
        match = ADR_FILE.match(path.removeprefix(DECISIONS))
        if kind != "blob" or not match:
            continue
        read += 1
        number = match.group(1)
        carriers[number] = carriers.get(number, 0) + 1
        text = git(root, "cat-file", "blob", sha).stdout.decode("utf-8-sig", errors="replace")
        heads = HEAD_REV.findall(text)
        if len(heads) == 1:
            revs[number] = int(heads[0])
    return {n: rev for n, rev in revs.items() if carriers[n] == 1}, read


def main(root: Path) -> int:
    cwd = Path.cwd()
    decisions = cwd / "docs" / "decisions"

    fetch_default_branch(cwd)
    released, read = default_branch_revs(cwd)
    revs, _ = current_revs(decisions, [])

    names = {}
    if decisions.exists():
        for path in sorted(decisions.iterdir()):
            match = ADR_FILE.match(path.name)
            if match:
                names.setdefault(match.group(1), path.name)

    problems = []
    for number, rev in sorted(revs.items()):
        default_rev = released.get(number, 0)
        if rev <= default_rev + 1:
            continue
        path = f"{DECISIONS}{names[number]}"
        if default_rev:
            problems.append(f"{path} is at rev {rev}, but the default branch is at rev {default_rev}")
        else:
            problems.append(
                f"{path} is at rev {rev}, but no rev of it is readable on the default branch"
            )
    if problems:
        print(f"check_adr_release: {len(problems)} problem(s):", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        return 1
    print(f"{read} ADR(s) read from the default branch; every ADR at most one rev past its release")
    return 0
