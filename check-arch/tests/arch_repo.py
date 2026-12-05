"""Builds the git repositories check-arch's model-half tests and workflow jobs run against.

`GIT_ENV` shuts the machine's own git configuration out and fixes an identity (docs/TESTING.md
"Real dependencies where possible"); `git(root, *args)` runs git with it.

`MINIMAL_MODEL` is a two-element LikeC4 model with one view, `index`; `ARCHITECTURE` is a
`docs/ARCHITECTURE.md` with one marker pair naming that view's artifact, `generated/index.mmd`.

`make_repo(directory, seeds=())` runs `git init` at `directory`, writes the model and the document,
commits those sources so `HEAD` exists, runs the model stage once and ignores its result (it
regenerates `generated/` and the document's region, and its diff fails against the commit that has
neither), commits what it wrote, then applies each named seed. No Mermaid text is written by hand:
the pinned LikeC4 writes it, so a LikeC4 bump moves the baseline with it.

`SEEDS` maps each defect's name to a function over a built repository's root. Each seed commits
its defect, so the stage's own rewrite of `generated/` and the document cannot undo it, and
each raises when its defect did not land:
  - `stale-artifact`: a committed `generated/index.mmd` edited away from what the model generates.
  - `uncommitted-artifact`: `generated/index.mmd` left in the worktree and removed from `HEAD`.
  - `orphan`: a committed `generated/stale.mmd` that no view generates.
  - `stale-doc`: a committed hand edit inside the document's marker region.
"""

import os
import subprocess
from collections.abc import Callable, Iterable
from pathlib import Path
from unittest import mock

from check_arch import check_arch_model

GIT_ENV = {
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "check-arch tests",
    "GIT_AUTHOR_EMAIL": "check-arch-tests@wise-ci.invalid",
    "GIT_COMMITTER_NAME": "check-arch tests",
    "GIT_COMMITTER_EMAIL": "check-arch-tests@wise-ci.invalid",
}

MODEL_FILE = "docs/architecture/model/model.likec4"
ARTIFACT = "docs/architecture/generated/index.mmd"
DOCUMENT = "docs/ARCHITECTURE.md"

MINIMAL_MODEL = """\
specification {
  element system
}
model {
  a = system 'A'
  b = system 'B'
  a -> b 'uses'
}
views {
  view index {
    include *
  }
}
"""

ARCHITECTURE = """\
# Architecture

<!-- arch-export:begin generated/index.mmd -->
<!-- arch-export:end generated/index.mmd -->
"""


def git(root: Path, *args: str) -> str:
    """Run git in `root` under `GIT_ENV` and return its stdout; a failure raises."""
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        env={**os.environ, **GIT_ENV},
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def _commit(root: Path, message: str) -> None:
    git(root, "add", "-A", "--", "docs")
    git(root, "commit", "-q", "-m", message)


def _stale_artifact(root: Path) -> None:
    artifact = root / ARTIFACT
    artifact.write_text(artifact.read_text() + "%% hand edit\n")
    _commit(root, "stale artifact")
    assert "hand edit" in git(root, "show", f"HEAD:{ARTIFACT}"), "stale-artifact did not land"


def _uncommitted_artifact(root: Path) -> None:
    git(root, "rm", "-q", "--cached", ARTIFACT)
    git(root, "commit", "-q", "-m", "artifact never committed")
    assert (root / ARTIFACT).exists(), "uncommitted-artifact removed the file from the worktree"
    assert ARTIFACT not in git(root, "ls-files").splitlines(), "uncommitted-artifact did not land"


def _orphan(root: Path) -> None:
    (root / "docs/architecture/generated/stale.mmd").write_text("graph TB\n")
    _commit(root, "orphan artifact")
    assert "docs/architecture/generated/stale.mmd" in git(root, "ls-files").splitlines(), (
        "orphan did not land"
    )


def _stale_doc(root: Path) -> None:
    document = root / DOCUMENT
    text = document.read_text()
    edited = text.replace("```mermaid\n", "```mermaid\n%% hand edit\n", 1)
    assert edited != text, "stale-doc found no mermaid fence to edit"
    document.write_text(edited)
    _commit(root, "stale document")


SEEDS: dict[str, Callable[[Path], None]] = {
    "stale-artifact": _stale_artifact,
    "uncommitted-artifact": _uncommitted_artifact,
    "orphan": _orphan,
    "stale-doc": _stale_doc,
}


def make_repo(directory: Path, seeds: Iterable[str] = ()) -> None:
    """Build the clean fixture repository at `directory`, then apply `seeds` in order."""
    (directory / MODEL_FILE).parent.mkdir(parents=True)
    (directory / MODEL_FILE).write_text(MINIMAL_MODEL)
    (directory / DOCUMENT).write_text(ARCHITECTURE)
    git(directory, "init", "-q", "-b", "main")
    _commit(directory, "sources")
    with mock.patch.dict(os.environ, GIT_ENV):
        check_arch_model.main(directory)
    _commit(directory, "generated")
    for seed in seeds:
        SEEDS[seed](directory)
