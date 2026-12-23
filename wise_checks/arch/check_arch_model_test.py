"""Specifies the model stage (README § The model half).

The stage is `splice`, which rewrites each `arch-export` marker pair of docs/ARCHITECTURE.md from the generated artifact
it names, and `main`, which validates, regenerates `generated/` from a cleared directory, splices, then fails on any
difference from `HEAD` under docs/architecture/ and docs/ARCHITECTURE.md.

`splice` needs no node and no git. `main` runs in-process against the real LikeC4 and git, on a fresh copy of the valid
repository (`conftest.py`): a failing run leaves `--intent-to-add` entries in the index, so a copy is never reused.
"""

import os
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple, cast

import pytest

from wise_checks._testing.repo import FixtureRepo
from wise_checks.arch import check_arch_model, fixtures, likec4
from wise_checks.arch.fixtures import ARTIFACT, DOCUMENT, GENERATED, MODEL_FILE

SYMLINK_OUT = object()
DIRECTORY = object()

A = "generated/a.mmd"
B = "generated/b.mmd"


def begin(name: str) -> str:
    """Build a begin marker.

    Args:
        name: The artifact the marker names.

    Returns:
        The marker.
    """
    return f"<!-- arch-export:begin {name} -->"


def end(name: str) -> str:
    """Build an end marker.

    Args:
        name: The artifact the marker names.

    Returns:
        The marker.
    """
    return f"<!-- arch-export:end {name} -->"


def region(name: str) -> str:
    """Build an empty marker pair.

    Args:
        name: The artifact the pair names.

    Returns:
        The pair, newline-terminated.
    """
    return f"{begin(name)}\n{end(name)}\n"


def fenced(body: str) -> str:
    """Wrap an artifact in the fence the splice writes.

    Args:
        body: The artifact's content.

    Returns:
        The fenced block.
    """
    return f"\n\n```mermaid\n{body}```\n\n"


SPLICE_FAILURES = [
    pytest.param(
        "# Architecture\n\nno markers here\n",
        {},
        "no arch-export markers found in docs/ARCHITECTURE.md",
        id="A01 no markers",
    ),
    pytest.param(
        f"{begin(A)}\n",
        {A: "graph TB\n"},
        "odd number of arch-export markers — an unpaired begin or end",
        id="A02 odd number of markers",
    ),
    pytest.param(
        f"{end(A)}\n{begin(A)}\n",
        {A: "graph TB\n"},
        f"malformed marker pair: 'end {A}' followed by 'begin {A}'",
        id="A03 end before begin",
    ),
    pytest.param(
        f"{begin(A)}\n{end(B)}\n",
        {A: "graph TB\n", B: "graph TB\n"},
        f"malformed marker pair: 'begin {A}' followed by 'end {B}'",
        id="A04 a pair naming two artifacts",
    ),
    pytest.param(
        region("generated/missing.mmd"),
        {},
        "generated/missing.mmd: no such generated artifact under docs/architecture/",
        id="A05 artifact does not exist",
    ),
    pytest.param(
        region("../outside.mmd"),
        {"../outside.mmd": "graph TB\n"},
        "../outside.mmd: escapes docs/architecture/",
        id="A06 path above the artifact root",
    ),
    pytest.param(
        region("generated/link.mmd"),
        {"generated/link.mmd": SYMLINK_OUT},
        "generated/link.mmd: resolves outside docs/architecture/ through a symlink",
        id="A07 symlink out of the root",
    ),
    pytest.param(
        region(A),
        {A: "graph TB\n```\nnot a diagram\n"},
        f"{A}: contains a ``` fence marker, which would break the generated fence",
        id="A08 fence marker in the artifact",
    ),
    pytest.param(
        region("generated/dir.mmd"),
        {"generated/dir.mmd": DIRECTORY},
        "generated/dir.mmd: is not a regular file",
        id="P01 artifact is a directory",
    ),
    pytest.param(None, {}, "docs/ARCHITECTURE.md not found", id="P02 document is missing"),
]

SPLICE_PASSES = [
    pytest.param(
        f"# Title\n\n{begin(A)}\nhand-edited stale body\n{end(A)}\n\ntail\n",
        {A: "graph TB\n  A --> B\n"},
        f"# Title\n\n{begin(A)}{fenced('graph TB\n  A --> B\n')}{end(A)}\n\ntail\n",
        1,
        id="A09 a hand-edited region is rewritten from the artifact",
    ),
    pytest.param(
        f"{region(A)}between\n{region(B)}",
        {A: "graph TB\n  A\n", B: "graph LR\n  B\n"},
        f"{begin(A)}{fenced('graph TB\n  A\n')}{end(A)}\nbetween\n{begin(B)}{fenced('graph LR\n  B\n')}{end(B)}\n",
        2,
        id="A10 two pairs",
    ),
    pytest.param(
        region("generated/sub/deep.mmd"),
        {"generated/sub/deep.mmd": "graph TB\n  Deep\n"},
        f"{begin('generated/sub/deep.mmd')}{fenced('graph TB\n  Deep\n')}{end('generated/sub/deep.mmd')}\n",
        1,
        id="A11 artifact in a subdirectory",
    ),
    pytest.param(
        region(A),
        {A: 'graph TB\n  A["uses ```code``` here"]\n'},
        f"{begin(A)}{fenced('graph TB\n  A["uses ```code``` here"]\n')}{end(A)}\n",
        1,
        id="A12 backticks mid-line close no fence",
    ),
]


class Outcome(NamedTuple):
    """What `splice` returned and printed.

    Attributes:
        code: The return value.
        out: The captured stdout.
        err: The captured stderr.
    """

    code: int
    out: str
    err: str


class TestSplice:
    """Each case builds its own document and artifacts in a fixture repository under a tmp root."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        """Root a fixture repository at the test's temporary directory.

        Args:
            tmp_path: A fresh temporary directory.
            capsys: The pytest fixture capturing stdout and stderr.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        self.capsys = capsys

    def arrange(self, document: str | None, artifacts: dict[str, object]) -> None:
        """Write the document and the artifacts.

        Args:
            document: The text of docs/ARCHITECTURE.md, or None for no document.
            artifacts: The generated artifacts to write, keyed by path under docs/architecture/; SYMLINK_OUT
                and DIRECTORY mark a symlink and a directory.
        """
        if document is not None:
            self.repo.write(DOCUMENT, document, tracked=False)
        for name, body in artifacts.items():
            path = f"docs/architecture/{name}"
            if body is SYMLINK_OUT:
                self.repo.write("outside.mmd", "graph TB\n", tracked=False)
                (self.repo.root / path).parent.mkdir(parents=True, exist_ok=True)
                (self.repo.root / path).symlink_to(self.repo.root / "outside.mmd")
            elif body is DIRECTORY:
                (self.repo.root / path).mkdir(parents=True, exist_ok=True)
            else:
                self.repo.write(path, cast(str, body), tracked=False)

    def splice(self) -> Outcome:
        """Run `splice` and capture what it printed.

        Returns:
            The code and captured output.
        """
        code = check_arch_model.splice(self.repo.root)
        captured = self.capsys.readouterr()
        return Outcome(code, captured.out, captured.err)

    @pytest.mark.parametrize(("document", "artifacts", "message"), SPLICE_FAILURES)
    def test_a_defective_document_fails_with_its_message_and_is_left_untouched(
        self, document: str | None, artifacts: dict[str, object], message: str
    ) -> None:
        """A defective document fails with its message and is left untouched.

        Args:
            document: The text of docs/ARCHITECTURE.md, or None for no document.
            artifacts: The generated artifacts to write, keyed by path under docs/architecture/; SYMLINK_OUT
                and DIRECTORY mark a symlink and a directory.
            message: The failure message stderr must carry.
        """
        self.arrange(document, artifacts)

        result = self.splice()

        assert result.code == 1, f"splice returned {result.code}, expected 1 for: {message}"
        assert result.err == f"arch: {message}\n", f"stderr {result.err!r}, expected exactly the line for: {message}"
        assert result.out == "", f"stdout {result.out!r}, expected nothing on a failure"
        if document is not None:
            assert (self.repo.root / DOCUMENT).read_text() == document, "a failing splice wrote the document"

    @pytest.mark.parametrize(("document", "artifacts", "expected", "count"), SPLICE_PASSES)
    def test_a_well_formed_document_is_rewritten_from_its_artifacts(
        self, document: str, artifacts: dict[str, object], expected: str, count: int
    ) -> None:
        """A well formed document is rewritten from its artifacts.

        Args:
            document: The text of docs/ARCHITECTURE.md.
            artifacts: The generated artifacts to write, keyed by path under docs/architecture/.
            expected: The document after the splice.
            count: The number of diagrams the run reports splicing.
        """
        self.arrange(document, artifacts)

        result = self.splice()

        assert result.code == 0, f"splice returned {result.code}; stderr {result.err!r}"
        assert (self.repo.root / DOCUMENT).read_text() == expected, "the document is not the expected rewrite"
        assert result.out == f"arch: Spliced {count} generated diagram(s) into docs/ARCHITECTURE.md.\n", (
            f"stdout {result.out!r}"
        )

    def test_second_run_is_already_current(self) -> None:
        """A13: an already-spliced document is not rewritten."""
        self.arrange(region(A), {A: "graph TB\n  A\n"})
        self.splice()
        document = self.repo.root / DOCUMENT
        os.utime(document, ns=(1, 1))
        spliced = document.read_bytes()

        result = self.splice()

        assert result.code == 0, f"splice returned {result.code}; stderr {result.err!r}"
        assert "(already current)" in result.out, f"stdout {result.out!r} lacks already current"
        assert document.read_bytes() == spliced, "the second run changed the document"
        assert document.stat().st_mtime_ns == 1, "the second run rewrote an unchanged document"


class IndexState(NamedTuple):
    """The index as `git` reports it.

    Attributes:
        staged: The staged entries, from `git ls-files -s`.
        names: The names of staged changes, from `git diff --cached --name-only`.
    """

    staged: str
    names: str


def do_nothing(repo: FixtureRepo) -> None:
    """Leave the repository as it is.

    Args:
        repo: The copy of the valid repository.
    """


def hand_edit_the_region_uncommitted(repo: FixtureRepo) -> None:
    """Edit the document's region without staging or committing.

    Args:
        repo: The copy of the valid repository.
    """
    text = (repo.root / DOCUMENT).read_text()
    edited = text.replace("```mermaid\n", "```mermaid\n%% hand edit\n", 1)
    assert edited != text, "the document has no mermaid fence to edit"
    repo.write(DOCUMENT, edited, tracked=False)


def remove_generated_from_the_worktree(repo: FixtureRepo) -> None:
    """Delete generated/ from the worktree.

    Args:
        repo: The copy of the valid repository.
    """
    shutil.rmtree(repo.root / GENERATED)


def seeded(name: str) -> Callable[[FixtureRepo], None]:
    """Make a preparation applying a named seed.

    Args:
        name: The seed's name.

    Returns:
        The preparation.
    """
    return fixtures.SEEDS[name]


def remove_the_markers(repo: FixtureRepo) -> None:
    """Replace the document with one that has no markers, unstaged.

    Args:
        repo: The copy of the valid repository.
    """
    repo.write(DOCUMENT, "# Architecture\n\nno markers\n", tracked=False)


MODEL_STAGE_PASSES = [
    pytest.param(do_nothing, id="A17 an unseeded tree"),
    pytest.param(hand_edit_the_region_uncommitted, id="A18 an uncommitted region edit"),
    pytest.param(remove_generated_from_the_worktree, id="G01 no generated/ directory"),
]

MODEL_STAGE_FAILURES = [
    pytest.param(
        seeded("orphan"),
        "out",
        f"diff --git a/{GENERATED}/stale.mmd b/{GENERATED}/stale.mmd",
        id="A14 orphan artifact",
    ),
    pytest.param(
        seeded("uncommitted-artifact"),
        "out",
        f"diff --git a/{ARTIFACT} b/{ARTIFACT}",
        id="A15 artifact never committed",
    ),
    pytest.param(
        seeded("stale-artifact"),
        "out",
        f"diff --git a/{ARTIFACT} b/{ARTIFACT}",
        id="A16 hand-edited artifact",
    ),
    pytest.param(
        seeded("stale-doc"),
        "out",
        f"diff --git a/{DOCUMENT} b/{DOCUMENT}",
        id="P03 hand edit inside the document's region",
    ),
    pytest.param(
        remove_the_markers,
        "err",
        "arch: no arch-export markers found in docs/ARCHITECTURE.md\n",
        id="P04 document without markers",
    ),
]


class TestModelStage:
    """Runs the stage in-process against the real LikeC4, on a copy of the valid repository."""

    @pytest.fixture(autouse=True)
    def setup(self, baseline: FixtureRepo, tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
        """Copy the valid repository, so this case shares nothing with another.

        Args:
            baseline: The session's valid repository.
            tmp_path: A fresh temporary directory.
            capfd: The pytest fixture capturing file-descriptor output.
        """
        self.tmp_path = tmp_path
        self.repo = baseline.copy(tmp_path)
        self.capfd = capfd

    def index_state(self) -> IndexState:
        """Read the index.

        Returns:
            The staged entries and the staged names.
        """
        return IndexState(
            staged=self.repo.run("git", "ls-files", "-s"),
            names=self.repo.run("git", "diff", "--cached", "--name-only"),
        )

    @pytest.mark.parametrize("prepare", MODEL_STAGE_PASSES)
    def test_a_tree_matching_head_passes_and_leaves_the_index_as_found(
        self, prepare: Callable[[FixtureRepo], None]
    ) -> None:
        """A tree matching head passes and leaves the index as found.

        Args:
            prepare: Puts the repository into the state under test.
        """
        prepare(self.repo)
        before = self.index_state()

        code = check_arch_model.main(self.repo.root)

        assert code == 0, f"the stage returned {code}, expected 0"
        assert self.index_state() == before, "a passing run must leave the index as it found it"
        assert (self.repo.root / DOCUMENT).read_text() == fixtures.committed(self.repo, DOCUMENT), (
            "the document is not the committed one after the run"
        )

    @pytest.mark.parametrize(("prepare", "stream", "marker"), MODEL_STAGE_FAILURES)
    def test_a_defect_fails_the_stage_with_its_marker(
        self, prepare: Callable[[FixtureRepo], None], stream: str, marker: str
    ) -> None:
        """A defect fails the stage with its marker.

        Args:
            prepare: Puts the repository into the state under test.
            stream: Which stream carries the marker, `out` or `err`.
            marker: The text the stream must contain.
        """
        prepare(self.repo)

        code = check_arch_model.main(self.repo.root)

        captured = self.capfd.readouterr()
        text = captured.out if stream == "out" else captured.err
        assert code == 1, f"the stage returned {code}, expected 1"
        assert marker in text, f"{stream} lacks {marker!r}: {text!r}"

    def test_an_invalid_model_fails_before_generated_is_touched(self) -> None:
        """P05: validate rejects an undefined relationship target, and `generated/` is as it was."""
        model = (self.repo.root / MODEL_FILE).read_text().replace("a -> b", "a -> missing")
        self.repo.write(MODEL_FILE, model, tracked=False)
        self.repo.write(f"{GENERATED}/keep.mmd", "kept\n", tracked=False)
        generated = self.repo.root / GENERATED
        before = {path.name: path.read_bytes() for path in sorted(generated.iterdir())}

        code = check_arch_model.main(self.repo.root)

        err = self.capfd.readouterr().err
        after = {path.name: path.read_bytes() for path in sorted(generated.iterdir())}
        assert code == 1, f"the stage returned {code}, expected 1"
        assert re.search(r"^arch: the model does not validate \(likec4 exit \d+\)$", err, re.MULTILINE), (
            f"stderr lacks the validate line: {err!r}"
        )
        assert after == before, "validate must fail before generated/ is cleared"

    def test_codegen_output_ends_in_a_newline(self) -> None:
        """G02: the splice inserts an artifact as it is.

        The pinned LikeC4's Mermaid must therefore end in a newline or the generated fence is left unclosed.
        """
        out = self.tmp_path / "mermaid"

        likec4.run("codegen", "mermaid", str(self.repo.root / fixtures.MODEL_DIR), "-o", str(out))

        body = (out / "index.mmd").read_text()
        assert body.endswith("\n"), f"codegen mermaid output ends {body[-20:]!r}, expected a newline"
