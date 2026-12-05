"""Builds the git repositories the check-arch tests and workflow jobs run against, for both stages.

`GIT_ENV` shuts the machine's own git configuration out and fixes an identity (docs/TESTING.md
"Real dependencies where possible"); `git(root, *args)` runs git with it.

`MINIMAL_MODEL` is a two-element LikeC4 model with one view, `index`, and two declared tags: one
applied to the first element and one to the relationship, each naming an item `write_tree` writes
(a clean trace run needs both). The first element carries three links: a directory inside the model
directory (`notes`, which `make_repo` writes), a file outside it (`docs/ARCHITECTURE.md`), and an
`https://` URL; `ARCHITECTURE` is a `docs/ARCHITECTURE.md` with one marker pair
naming that view's artifact, `generated/index.mmd`.

`make_repo(directory, seeds=())` runs `git init` at `directory`, writes the model and the document,
commits those sources so `HEAD` exists, runs the model stage once and ignores its result (it
regenerates `generated/` and the document's region, and its diff fails against the commit that has
neither), commits what it wrote, then applies each named seed. No Mermaid text is written by hand:
the pinned LikeC4 writes it, so a LikeC4 bump moves the baseline with it.

`write_item(root, tier, uid, status="accepted", active=True, **extra)` writes one requirement item
under `docs/requirements/<tier>/`; `make_repo` builds the minimal tree with it (`write_tree`).

`SEEDS` maps each defect's name to a function over a built repository's root; each seed commits its
defect, so the stage's own rewrite of `generated/` and the document cannot undo it, and raises when
its defect did not land.
"""

import json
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
    # Background maintenance after a commit races with copying the repository.
    "GIT_CONFIG_COUNT": "2",
    "GIT_CONFIG_KEY_0": "maintenance.auto",
    "GIT_CONFIG_VALUE_0": "false",
    "GIT_CONFIG_KEY_1": "gc.auto",
    "GIT_CONFIG_VALUE_1": "0",
}

MODEL_FILE = "docs/architecture/model/model.likec4"
ARTIFACT = "docs/architecture/generated/index.mmd"
DOCUMENT = "docs/ARCHITECTURE.md"

MINIMAL_MODEL = """\
specification {
  element system
  tag SYS001
  tag SRS001
}
model {
  a = system 'A' {
    #SYS001
    link ./notes
    link ../../ARCHITECTURE.md
    link https://example.com/a
  }
  b = system 'B'
  a -> b 'uses' {
    #SRS001
  }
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


REQUIREMENTS = "docs/requirements"


def write_item(
    root: Path, tier: str, uid: str, status: str = "accepted", active: bool = True, **extra: object
) -> Path:
    """Write `<root>/docs/requirements/<tier>/<uid>.yml` and return its path; `tier` is the
    directory name (`sys`, `srs`, `tst`). Values are written as JSON, which is valid YAML."""
    path = root / REQUIREMENTS / tier / f"{uid}.yml"
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = {"active": active, "status": status, **extra}
    path.write_text("".join(f"{key}: {json.dumps(value)}\n" for key, value in fields.items()))
    return path


def write_tree(root: Path) -> None:
    """The minimal tree: SYS001 and SRS001 (tagged in `MINIMAL_MODEL`) and TST001 (untagged, and
    outside the population), all accepted and active."""
    write_item(root, "sys", "SYS001", header="The system")
    write_item(root, "srs", "SRS001", header="The relationship")
    write_item(root, "tst", "TST001", header="The test")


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


# A committed generated/index.mmd edited away from what the model generates.
def _stale_artifact(root: Path) -> None:
    artifact = root / ARTIFACT
    artifact.write_text(artifact.read_text() + "%% hand edit\n")
    _commit(root, "stale artifact")
    assert "hand edit" in git(root, "show", f"HEAD:{ARTIFACT}"), "stale-artifact did not land"


# generated/index.mmd left in the worktree and removed from HEAD.
def _uncommitted_artifact(root: Path) -> None:
    git(root, "rm", "-q", "--cached", ARTIFACT)
    git(root, "commit", "-q", "-m", "artifact never committed")
    assert (root / ARTIFACT).exists(), "uncommitted-artifact removed the file from the worktree"
    assert ARTIFACT not in git(root, "ls-files").splitlines(), "uncommitted-artifact did not land"


# A committed generated/stale.mmd that no view generates.
def _orphan(root: Path) -> None:
    (root / "docs/architecture/generated/stale.mmd").write_text("graph TB\n")
    _commit(root, "orphan artifact")
    assert "docs/architecture/generated/stale.mmd" in git(root, "ls-files").splitlines(), (
        "orphan did not land"
    )


# A committed hand edit inside the document's marker region.
def _stale_doc(root: Path) -> None:
    document = root / DOCUMENT
    text = document.read_text()
    edited = text.replace("```mermaid\n", "```mermaid\n%% hand edit\n", 1)
    assert edited != text, "stale-doc found no mermaid fence to edit"
    document.write_text(edited)
    _commit(root, "stale document")


# A committed tag, SYS999, declared and applied, that names no item in the requirements tree.
def _trace(root: Path) -> None:
    model = root / MODEL_FILE
    text = model.read_text()
    edited = text.replace("  tag SRS001\n", "  tag SRS001\n  tag SYS999\n").replace(
        "b = system 'B'\n", "b = system 'B' {\n    #SYS999\n  }\n"
    )
    assert edited.count("SYS999") == 2, "trace found nowhere to put the tag"
    model.write_text(edited)
    _commit(root, "tag naming no item")
    assert "#SYS999" in git(root, "show", f"HEAD:{MODEL_FILE}"), "trace did not land"


# A committed link, on the first element, to a path that does not exist.
def _link(root: Path) -> None:
    model = root / MODEL_FILE
    text = model.read_text()
    edited = text.replace("    #SYS001\n", "    #SYS001\n    link ./missing\n", 1)
    assert edited != text, "link found nowhere to put the link"
    model.write_text(edited)
    _commit(root, "link to a missing path")
    assert "link ./missing" in git(root, "show", f"HEAD:{MODEL_FILE}"), "link did not land"
    assert not (root / "docs/architecture/model/missing").exists(), "link target exists"


SEEDS: dict[str, Callable[[Path], None]] = {
    "stale-artifact": _stale_artifact,
    "uncommitted-artifact": _uncommitted_artifact,
    "orphan": _orphan,
    "stale-doc": _stale_doc,
    "trace": _trace,
    "link": _link,
}


def make_repo(directory: Path, seeds: Iterable[str] = ()) -> None:
    """Build the clean fixture repository at `directory`, then apply `seeds` in order."""
    (directory / MODEL_FILE).parent.mkdir(parents=True)
    (directory / MODEL_FILE).write_text(MINIMAL_MODEL)
    (directory / "docs/architecture/model/notes").mkdir()
    (directory / "docs/architecture/model/notes/README.md").write_text("Notes the model links to.\n")
    (directory / DOCUMENT).write_text(ARCHITECTURE)
    write_tree(directory)
    git(directory, "init", "-q", "-b", "main")
    _commit(directory, "sources")
    with mock.patch.dict(os.environ, GIT_ENV):
        check_arch_model.main(directory)
    _commit(directory, "generated")
    for seed in seeds:
        SEEDS[seed](directory)
