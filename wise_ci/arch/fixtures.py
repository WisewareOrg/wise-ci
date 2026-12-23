"""The valid repository `arch` judges `passed`, and the committed defects seeded over it; never shipped."""

from collections.abc import Callable
from string import Template
from typing import NamedTuple

from wise_ci._testing import requirements_tree
from wise_ci._testing.repo import FixtureRepo
from wise_ci.arch import check_arch_model

MODEL_DIR = "docs/architecture/model"
MODEL_FILE = f"{MODEL_DIR}/model.likec4"
GENERATED = "docs/architecture/generated"
ARTIFACT = f"{GENERATED}/index.mmd"
DOCUMENT = "docs/ARCHITECTURE.md"
REQUIREMENTS = requirements_tree.REQUIREMENTS

# Two elements, one relationship and one view `index`; the tree's SYS item on the first element and its SRS item on the
# relationship. The first element links a directory inside the model directory, a file outside it and an `https://`
# URL.
MINIMAL_MODEL = Template(
    """\
specification {
  element system
  tag $sys
  tag $srs
}
model {
  a = system 'A' {
    #$sys
    link ./notes
    link ../../ARCHITECTURE.md
    link https://example.com/a
  }
  b = system 'B'
  a -> b 'uses' {
    #$srs
  }
}
views {
  view index {
    include *
  }
}
"""
).substitute(sys=requirements_tree.SYS_UID, srs=requirements_tree.SRS_UID)

ARCHITECTURE = """\
# Architecture

<!-- arch-export:begin generated/index.mmd -->
<!-- arch-export:end generated/index.mmd -->
"""


def build_valid(repo: FixtureRepo) -> None:
    """Write the model, its notes, the document and the requirements tree, then generate the artifacts and splice.

    The model stage runs in-process, so the caller's `os.environ` must already be the repository's environment and the
    warm LikeC4 install must exist. Its verdict is not read: with nothing committed it cannot compare with `HEAD`, and
    the files it writes are what is wanted.

    Args:
        repo: The repository to write into.
    """
    repo.write(MODEL_FILE, MINIMAL_MODEL)
    repo.write(f"{MODEL_DIR}/notes/README.md", "Notes the model links to.\n")
    repo.write(DOCUMENT, ARCHITECTURE)
    requirements_tree.build(repo)
    check_arch_model.main(repo.root)
    assert (repo.root / ARTIFACT).is_file(), "the model stage wrote no generated artifact"
    assert "```mermaid" in (repo.root / DOCUMENT).read_text(), "the model stage left the document's region empty"
    repo.track("docs/architecture")
    repo.track(DOCUMENT)


def committed(repo: FixtureRepo, path: str) -> str:
    """Read a file as `HEAD` holds it.

    Args:
        repo: The repository.
        path: The file's path under the root.

    Returns:
        The committed text.
    """
    return repo.run("git", "show", f"HEAD:{path}")


def _stale_artifact(repo: FixtureRepo) -> None:
    """Seed: a committed hand edit to `generated/index.mmd`.

    Args:
        repo: The repository to seed.
    """
    repo.write(ARTIFACT, (repo.root / ARTIFACT).read_text() + "%% hand edit\n")
    repo.commit()
    assert "hand edit" in committed(repo, ARTIFACT), "stale-artifact did not land"


def _uncommitted_artifact(repo: FixtureRepo) -> None:
    """Seed: `generated/index.mmd` left in the worktree and removed from `HEAD`.

    Args:
        repo: The repository to seed.
    """
    repo.run("git", "rm", "-q", "--cached", ARTIFACT)
    repo.commit()
    assert (repo.root / ARTIFACT).exists(), "uncommitted-artifact removed the worktree file"
    assert ARTIFACT not in repo.run("git", "ls-files").splitlines(), "uncommitted-artifact did not land"


def _orphan(repo: FixtureRepo) -> None:
    """Seed: a committed `generated/stale.mmd` that no view generates.

    Args:
        repo: The repository to seed.
    """
    repo.write(f"{GENERATED}/stale.mmd", "graph TB\n")
    repo.commit()
    assert f"{GENERATED}/stale.mmd" in repo.run("git", "ls-files").splitlines(), "orphan did not land"


def edit(repo: FixtureRepo, path: str, old: str, new: str, commit: bool = True) -> None:
    """Replace the first `old` in a file, committed or left unstaged.

    Args:
        repo: The repository to edit.
        path: The file's path under the root.
        old: The text to replace; it must occur.
        new: The text to put in its place.
        commit: Whether to commit the edit; otherwise the file is left modified and unstaged.
    """
    text = (repo.root / path).read_text()
    edited = text.replace(old, new, 1)
    assert edited != text, f"{path} has no {old!r} to edit"
    repo.write(path, edited, tracked=commit)
    if commit:
        repo.commit()


def hand_edit_region(repo: FixtureRepo, commit: bool = True) -> None:
    """Edit the document's marker region by hand.

    Args:
        repo: The repository to edit.
        commit: Whether to commit the edit.
    """
    edit(repo, DOCUMENT, "```mermaid\n", "```mermaid\n%% hand edit\n", commit)


def undefined_target(repo: FixtureRepo) -> None:
    """Make the model reference an undefined relationship target, unstaged.

    Args:
        repo: The repository to edit.
    """
    edit(repo, MODEL_FILE, "a -> b", "a -> missing", commit=False)


def _stale_doc(repo: FixtureRepo) -> None:
    """Seed: a committed hand edit inside the document's marker region.

    Args:
        repo: The repository to seed.
    """
    hand_edit_region(repo)
    assert "hand edit" in committed(repo, DOCUMENT), "stale-doc did not land"


def _trace(repo: FixtureRepo) -> None:
    """Seed: a committed tag, `SYS999`, declared and applied, that names no item in the requirements tree.

    Args:
        repo: The repository to seed.
    """
    tag = f"  tag {requirements_tree.SRS_UID}\n"
    edit(repo, MODEL_FILE, tag, f"{tag}  tag SYS999\n", commit=False)
    edit(repo, MODEL_FILE, "b = system 'B'\n", "b = system 'B' {\n    #SYS999\n  }\n")
    assert "#SYS999" in committed(repo, MODEL_FILE), "trace did not land"


def _link(repo: FixtureRepo) -> None:
    """Seed: a committed link, on the first element, to a path that does not exist.

    Args:
        repo: The repository to seed.
    """
    anchor = f"    #{requirements_tree.SYS_UID}\n"
    edit(repo, MODEL_FILE, anchor, f"{anchor}    link ./missing\n")
    assert "link ./missing" in committed(repo, MODEL_FILE), "link did not land"
    assert not (repo.root / MODEL_DIR / "missing").exists(), "link target exists"


SEEDS: dict[str, Callable[[FixtureRepo], None]] = {
    "stale-artifact": _stale_artifact,
    "uncommitted-artifact": _uncommitted_artifact,
    "orphan": _orphan,
    "stale-doc": _stale_doc,
    "trace": _trace,
    "link": _link,
}


class Outcome(NamedTuple):
    """What a stage's `main` or a `splice` returned and printed.

    Attributes:
        code: The return value.
        out: The captured stdout.
        err: The captured stderr.
    """

    code: int
    out: str
    err: str
