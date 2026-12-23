"""Specifies `eol` against CRLF in its several shapes, untracked files, git failing and the annotation."""

import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest

from wise_ci._testing.repo import FixtureRepo, Untracked
from wise_ci.eol import fixtures

UNTRACKED_MSG = "untracked, so this check cannot search them — git add or gitignore each."
CRLF_PLAIN = "CRLF found in the files above; the repo is LF-only (.gitattributes)."
CRLF_ANNOTATED = "::error::CRLF line endings found in the files above; the repo is LF-only (.gitattributes)."
CLEAN_MSG = "No CRLF line endings in the tracked tree; no untracked file left unsearched."

CRLF = "line one\r\nline two\r\n"
LF = "line one\nline two\n"


class Seed(NamedTuple):
    """Files committed over the valid repository, then files left untracked.

    Attributes:
        files: Each committed file's path and text, or None to remove a file the valid repository holds.
        attributes: The `.gitattributes` text, or None for none.
        loose: Each untracked file's path and text.
        stdout: The check's exact standard output, empty when no tracked file is found.
    """

    files: dict[str, str | None]
    attributes: str | None = None
    loose: dict[str, str] = {}  # noqa: RUF012
    stdout: str = ""


class TestEol:
    """`eol` launched over the valid repository, plus one seed per case.

    Attributes:
        TRACKED_CRLF: The tracked trees a CRLF line end fails.
        UNTRACKED: The untracked files `eol` judges.
        PASSING: The tracked trees that pass.
        ANNOTATION: The runs that toggle the annotation with `GITHUB_ACTIONS`.
    """

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build and commit the valid repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.tmp_path = tmp_path
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        self.repo.commit()

    def commit_seed(self, seed: Seed) -> None:
        """Write, track and commit a seed's files and attributes, then write its untracked files.

        Args:
            seed: The files, attributes and untracked files to write.
        """
        if seed.attributes is not None:
            self.repo.seed({".gitattributes": seed.attributes})
        self.repo.seed(seed.files)
        self.repo.commit()
        for path, text in seed.files.items():
            if text is not None:
                committed = self.committed_bytes(path)
                assert committed == text.encode(), f"{path} was committed as {committed!r}, expected the bytes written"
        self.repo.seed({path: Untracked(text) for path, text in seed.loose.items()})

    def committed_bytes(self, path: str) -> bytes:
        """Read a file's committed bytes, with no newline translation.

        Args:
            path: The file's path under the root.

        Returns:
            The bytes of `HEAD:<path>`.
        """
        done = subprocess.run(
            ["git", "show", f"HEAD:{path}"], cwd=self.repo.root, env=self.repo.env, capture_output=True, check=True
        )
        return done.stdout

    TRACKED_CRLF = [
        pytest.param(Seed({"file.txt": CRLF}), ("file.txt",), id="crlf-tracked-txt"),
        pytest.param(Seed({"file.md": CRLF}), ("file.md",), id="crlf-tracked-md"),
        pytest.param(
            Seed({"uniform.txt": "line one\r\nline two\r\nline three\r\n"}), ("uniform.txt",), id="crlf-uniform"
        ),
        pytest.param(Seed({"subdir/nested/file.txt": CRLF}), ("subdir/nested/file.txt",), id="crlf-tracked-nested"),
        pytest.param(
            Seed({"secret.txt": CRLF}, attributes="secret.txt -text\n"),
            ("secret.txt",),
            id="bare-text-attribute-does-not-open-the-gap",
        ),
        pytest.param(
            Seed({"first.txt": "a\r\n", "second.txt": "b\r\n"}), ("first.txt", "second.txt"), id="multiple-tracked"
        ),
    ]

    @pytest.mark.parametrize(("seed", "named"), TRACKED_CRLF)
    def test_tracked_crlf_fails(self, seed: Seed, named: tuple[str, ...]) -> None:
        """A tracked file with CRLF fails, naming every such file.

        Args:
            seed: The files to commit.
            named: The paths the output must name.
        """
        self.commit_seed(seed)

        run = self.repo.launch("eol")

        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'"
        for path in named:
            assert path in run.output, f"standard output {run.output!r} does not name {path}"
        assert CRLF_PLAIN in run.stderr, f"standard error {run.stderr!r} lacks the CRLF finding"
        assert CLEAN_MSG not in run.output, "the clean message was printed beside a finding"

    UNTRACKED = [
        pytest.param(Seed({}, loose={"bad.txt": CRLF}), id="untracked-crlf"),
        pytest.param(Seed({}, loose={"clean.txt": LF}), id="untracked-all-lf"),
        pytest.param(
            Seed({"tracked.txt": CRLF}, loose={"loose.txt": "other\n"}, stdout="tracked.txt\n"),
            id="untracked-beside-tracked-crlf",
        ),
    ]

    @pytest.mark.parametrize("seed", UNTRACKED)
    def test_untracked_file_fails(self, seed: Seed) -> None:
        """An untracked file fails, listed on standard error, beside any tracked CRLF finding.

        Args:
            seed: The tracked and untracked files.
        """
        self.commit_seed(seed)
        status = self.repo.run("git", "status", "--porcelain")
        for path in seed.loose:
            assert f"?? {path}" in status, f"git does not report {path} untracked: {status!r}"

        run = self.repo.launch("eol")

        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'"
        assert UNTRACKED_MSG in run.stderr, f"standard error {run.stderr!r} lacks the untracked message"
        for path in seed.loose:
            assert path in run.stderr, f"standard error {run.stderr!r} does not list {path}"
        assert run.output == seed.stdout, f"standard output was {run.output!r}, expected {seed.stdout!r}"
        assert CLEAN_MSG not in run.output, "the clean message was printed beside a finding"

    PASSING = [
        pytest.param(Seed({"image.bin": "\x00\x01\x02line\r\n\x03"}), id="binary-file-with-cr"),
        pytest.param(Seed({"clean.txt": LF}), id="untracked-lf-once-tracked"),
        pytest.param(Seed({"midline.txt": "line\rmore text\n"}), id="cr-mid-line"),
        pytest.param(Seed({"secret.txt": CRLF}, attributes="secret.txt binary\n"), id="binary-attribute-gap"),
        pytest.param(Seed({}), id="all-lf-tree"),
        pytest.param(Seed({fixtures.VALID_FILE: None}), id="empty-tracked-tree"),
        pytest.param(Seed({".gitignore": "build/\n"}, loose={"build/output.txt": CRLF}), id="untracked-but-gitignored"),
    ]

    @pytest.mark.parametrize("seed", PASSING)
    def test_tracked_tree_passes(self, seed: Seed) -> None:
        """A tracked tree with no CRLF line end git treats as text, and no unignored untracked file, passes.

        Args:
            seed: The files to commit and leave untracked.
        """
        self.commit_seed(seed)
        for path in seed.loose:
            ignored = self.repo.exit_status("git", "check-ignore", "-q", path)
            assert ignored == 0, f"git does not ignore {path} (check-ignore exited {ignored})"

        run = self.repo.launch("eol")

        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed'"
        assert CLEAN_MSG in run.output, f"standard output {run.output!r} lacks the clean message"

    def test_outside_a_repository_is_not_judged(self) -> None:
        """Outside a repository, git's failure is not judged and prints nothing."""
        self.repo.leave_git()

        run = self.repo.launch("eol")

        assert run.verdict == "not judged", f"verdict was {run.verdict!r}, expected 'not judged'"
        assert run.output == "", f"standard output was {run.output!r}, expected none"
        assert "not a git repository" in run.stderr, f"standard error {run.stderr!r} lacks git's reason"

    def test_git_grep_itself_failing_is_distinct_from_outside_a_repository(self) -> None:
        """Git grep failing alone is not judged, with no untracked or clean message."""
        self.repo.run("git", "config", "grep.patternType", "bogus")
        listing = self.repo.exit_status("git", "ls-files", "--others", "--exclude-standard", "--", ".")
        assert listing == 0, f"git ls-files exited {listing}, expected the failure to be git grep's alone"
        search = self.repo.exit_status("git", "grep", "-lIP", r"\r$", "--", ".")
        assert search not in (0, 1), f"git grep exited {search}, expected a failure status"

        run = self.repo.launch("eol")

        assert run.verdict == "not judged", f"verdict was {run.verdict!r}, expected 'not judged'"
        assert "bad grep.patterntype argument: bogus" in run.stderr, f"standard error {run.stderr!r} lacks git's reason"
        assert UNTRACKED_MSG not in run.stderr, "the untracked message was printed for a git grep failure"
        assert CLEAN_MSG not in run.output, "the clean message was printed for a git grep failure"

    ANNOTATION = [
        pytest.param(
            {"GITHUB_ACTIONS": "true"},
            (CRLF_ANNOTATED, "output"),
            (CRLF_PLAIN, "stderr"),
            id="github-actions-set",
        ),
        pytest.param({}, (CRLF_PLAIN, "stderr"), (CRLF_ANNOTATED, "output"), id="github-actions-unset"),
    ]

    @pytest.mark.parametrize(("env", "must_be_in", "must_be_absent_from"), ANNOTATION)
    def test_github_actions_toggles_the_annotation(
        self, env: dict[str, str], must_be_in: tuple[str, str], must_be_absent_from: tuple[str, str]
    ) -> None:
        """`GITHUB_ACTIONS` moves the finding from standard error to an annotation on standard output.

        Args:
            env: The variables set for the launch.
            must_be_in: The stream and text that must be present.
            must_be_absent_from: The stream and text that must be absent.
        """
        self.commit_seed(Seed({"file.txt": CRLF}))

        run = self.repo.launch("eol", **env)

        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'"
        present, stream = must_be_in
        assert present in getattr(run, stream), f"{stream} {getattr(run, stream)!r} lacks {present!r}"
        absent, stream = must_be_absent_from
        assert absent not in getattr(run, stream), f"{stream} {getattr(run, stream)!r} holds {absent!r}"

    def test_forced_crlf_blob_survives_a_fresh_checkout(self) -> None:
        """A CRLF blob forced past add-time normalisation is found in a fresh checkout."""
        payload = CRLF
        # `* text=auto eol=lf` is what a forced blob bypasses: a plain `git add` would normalise the file.
        self.commit_seed(Seed({}, attributes="* text=auto eol=lf\n"))
        self.repo.write("forced.txt", payload, tracked=False)
        blob = self.repo.run("git", "hash-object", "-w", "--no-filters", "forced.txt").strip()
        (self.repo.root / "forced.txt").unlink()
        self.repo.run("git", "update-index", "--add", "--cacheinfo", f"100644,{blob},forced.txt")
        self.repo.commit()
        fresh = FixtureRepo(self.tmp_path / "fresh" / "repo")
        fresh.run("git", "fetch", "-q", str(self.repo.root), "main")
        fresh.run("git", "checkout", "-q", "-f", "FETCH_HEAD")
        checked_out = (fresh.root / "forced.txt").read_bytes()
        assert checked_out == payload.encode(), f"the fresh checkout holds {checked_out!r}, expected the forced CRLF"

        run = fresh.launch("eol")

        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'"
        assert "forced.txt" in run.output, f"standard output {run.output!r} does not name forced.txt"
        assert CRLF_PLAIN in run.stderr, f"standard error {run.stderr!r} lacks the CRLF finding"
