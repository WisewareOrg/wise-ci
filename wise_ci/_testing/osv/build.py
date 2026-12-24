"""Make the zlib bundle beside this file: `python -m wise_ci._testing.osv.build`; never shipped.

Needs the network once: a bare clone of madler/zlib, then a bundle of the tag. The bundle is checked afterwards: its
one head is the tag, and a clone of it checks out that commit.
"""

import subprocess
import tempfile
from pathlib import Path

from wise_ci._testing.osv import BUNDLE, COMMIT, TAG

URL = "https://github.com/madler/zlib.git"


def git(*argv: str, cwd: Path | None = None) -> str:
    """Run git, failing loud.

    Args:
        *argv: The arguments after `git`.
        cwd: The directory to run in.

    Returns:
        The command's standard output.
    """
    return subprocess.run(["git", *argv], cwd=cwd, capture_output=True, text=True, check=True).stdout


def build(out: Path) -> None:
    """Write the bundle of the tag with its whole history, and check it.

    Args:
        out: The bundle's path.

    Raises:
        AssertionError: When the bundle holds more than the tag, or a clone of it is not at the tag's commit.
    """
    with tempfile.TemporaryDirectory() as scratch:
        bare = Path(scratch) / "zlib.git"
        git("clone", "--bare", "--quiet", URL, str(bare))
        git("bundle", "create", "--quiet", str(out), TAG, cwd=bare)
        heads = git("bundle", "list-heads", str(out)).split()
        assert heads[1:] == [f"refs/tags/{TAG}"], f"the bundle's heads are {heads}, expected the tag {TAG} alone"
        clone = Path(scratch) / "clone"
        git("clone", "--quiet", str(out), str(clone))
        git("checkout", "--quiet", TAG, cwd=clone)
        head = git("rev-parse", "HEAD", cwd=clone).strip()
        assert head == COMMIT, f"a clone of the bundle is at {head}, expected {COMMIT}"


if __name__ == "__main__":
    build(BUNDLE)
