"""Specifies `eol` against CRLF in its several shapes, untracked files, git failing and the annotation."""

import shutil
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest

from wise_ci._testing.repo import FixtureRepo
from wise_ci.eol import fixtures

UNTRACKED_MSG = "untracked, so this check cannot search them — git add or gitignore each."
CRLF_PLAIN = "CRLF found in the files above; the repo is LF-only (.gitattributes)."
CRLF_ANNOTATED = "::error::CRLF line endings found in the files above; the repo is LF-only (.gitattributes)."
CLEAN_MSG = "No CRLF line endings in the tracked tree; no untracked file left unsearched."

CRLF = "line one\r\nline two\r\n"
LF = "line one\nline two\n"


class Tracked(NamedTuple):
    """Files committed over the valid repository.

    Attributes:
        files: Each file's path and text.
        attributes: The `.gitattributes` text, or None for none.
    """

    files: dict[str, str]
    attributes: str | None = None


class Untracked(NamedTuple):
    """Files committed, then files left untracked, over the valid repository.

    Attributes:
        tracked: The committed files' paths and text.
        loose: The untracked files' paths and text.
        stdout: The check's exact standard output, empty when no tracked file is found.
    """

    tracked: dict[str, str]
    loose: dict[str, str]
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

    def commit_tracked(self, seed: Tracked) -> None:
        """Write, track and commit a seed.

        Args:
            seed: The files and attributes to commit.
        """
        if seed.attributes is not None:
            self.repo.write(".gitattributes", seed.attributes)
        for path, text in seed.files.items():
            self.repo.write(path, text)
        self.repo.commit()
        for path, text in seed.files.items():
            committed = self.committed_bytes(path)
            assert committed == text.encode(), f"{path} was committed as {committed!r}, expected the bytes written"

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

    def leave_untracked(self, files: dict[str, str]) -> None:
        """Write files and leave them untracked, confirming git reports each so.

        Args:
            files: Each file's path and text.
        """
        for path, text in files.items():
            self.repo.write(path, text, tracked=False)
        status = self.repo.run("git", "status", "--porcelain")
        for path in files:
            assert f"?? {path}" in status, f"git does not report {path} untracked: {status!r}"

    def git_status(self, *args: str, ceiling: bool = False) -> int:
        """Run git in the repository's root, outside the check, and read its exit status.

        Args:
            *args: The git arguments.
            ceiling: Whether git's search for a repository stops at the case's directory.

        Returns:
            Git's exit status.
        """
        env = {**self.repo.env, **({"GIT_CEILING_DIRECTORIES": str(self.tmp_path)} if ceiling else {})}
        done = subprocess.run(["git", *args], cwd=self.repo.root, env=env, capture_output=True, check=False)
        return done.returncode

    TRACKED_CRLF = [
        pytest.param(Tracked({"file.txt": CRLF}), "file.txt", id="crlf-tracked-txt"),
        pytest.param(Tracked({"file.md": CRLF}), "file.md", id="crlf-tracked-md"),
        pytest.param(Tracked({"committed.txt": CRLF}), "committed.txt", id="crlf-committed-nothing-staged"),
        pytest.param(
            Tracked({"uniform.txt": "line one\r\nline two\r\nline three\r\n"}), "uniform.txt", id="crlf-uniform"
        ),
        pytest.param(Tracked({"subdir/nested/file.txt": CRLF}), "subdir/nested/file.txt", id="crlf-tracked-nested"),
        pytest.param(
            Tracked({"secret.txt": CRLF}, attributes="secret.txt -text\n"),
            "secret.txt",
            id="bare-text-attribute-does-not-open-the-gap",
        ),
    ]

    @pytest.mark.parametrize(("seed", "named"), TRACKED_CRLF)
    def test_tracked_crlf_fails(self, seed: Tracked, named: str) -> None:
        """A tracked file with CRLF fails, naming the file.

        Args:
            seed: The files to commit.
            named: The path the output must name.
        """
        self.commit_tracked(seed)

        run = self.repo.launch("eol")

        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'"
        assert named in run.output, f"standard output {run.output!r} does not name {named}"
        assert CRLF_PLAIN in run.stderr, f"standard error {run.stderr!r} lacks the CRLF finding"
        assert CLEAN_MSG not in run.output, "the clean message was printed beside a finding"

    def test_multiple_tracked_crlf_files_are_all_reported(self) -> None:
        """Every tracked CRLF file is listed, not only the first."""
        self.commit_tracked(Tracked({"first.txt": "a\r\n", "second.txt": "b\r\n"}))

        run = self.repo.launch("eol")

        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'"
        assert "first.txt" in run.output, f"standard output {run.output!r} does not name first.txt"
        assert "second.txt" in run.output, f"standard output {run.output!r} does not name second.txt"
        assert CRLF_PLAIN in run.stderr, f"standard error {run.stderr!r} lacks the CRLF finding"

    UNTRACKED = [
        pytest.param(Untracked({}, {"bad.txt": CRLF}), id="untracked-crlf"),
        pytest.param(Untracked({}, {"clean.txt": LF}), id="untracked-all-lf"),
        pytest.param(
            Untracked({"tracked.txt": CRLF}, {"loose.txt": "other\n"}, stdout="tracked.txt\n"),
            id="untracked-beside-tracked-crlf",
        ),
    ]

    @pytest.mark.parametrize("seed", UNTRACKED)
    def test_untracked_file_fails(self, seed: Untracked) -> None:
        """An untracked file fails, listed on standard error, beside any tracked CRLF finding.

        Args:
            seed: The tracked and untracked files.
        """
        self.commit_tracked(Tracked(seed.tracked))
        self.leave_untracked(seed.loose)

        run = self.repo.launch("eol")

        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'"
        assert UNTRACKED_MSG in run.stderr, f"standard error {run.stderr!r} lacks the untracked message"
        for path in seed.loose:
            assert path in run.stderr, f"standard error {run.stderr!r} does not list {path}"
        assert run.output == seed.stdout, f"standard output was {run.output!r}, expected {seed.stdout!r}"
        assert CLEAN_MSG not in run.output, "the clean message was printed beside a finding"

    PASSING = [
        pytest.param(Tracked({"image.bin": "\x00\x01\x02line\r\n\x03"}), id="binary-file-with-cr"),
        pytest.param(Tracked({"clean.txt": LF}), id="untracked-lf-once-tracked"),
        pytest.param(Tracked({"midline.txt": "line\rmore text\n"}), id="cr-mid-line"),
        pytest.param(Tracked({"secret.txt": CRLF}, attributes="secret.txt binary\n"), id="binary-attribute-gap"),
    ]

    @pytest.mark.parametrize("seed", PASSING)
    def test_tracked_tree_passes(self, seed: Tracked) -> None:
        """A tracked tree with no CRLF line end git treats as text passes.

        Args:
            seed: The files to commit.
        """
        self.commit_tracked(seed)

        run = self.repo.launch("eol")

        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed'"
        assert CLEAN_MSG in run.output, f"standard output {run.output!r} lacks the clean message"

    def test_all_lf_tree_passes(self) -> None:
        """The valid repository passes."""
        run = self.repo.launch("eol")

        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed'"
        assert CLEAN_MSG in run.output, f"standard output {run.output!r} lacks the clean message"

    def test_empty_tracked_tree_passes(self) -> None:
        """A repository tracking no file passes."""
        self.repo.remove(fixtures.VALID_FILE)

        run = self.repo.launch("eol")

        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed'"
        assert CLEAN_MSG in run.output, f"standard output {run.output!r} lacks the clean message"

    def test_untracked_but_gitignored_passes(self) -> None:
        """An ignored untracked file is not reported."""
        self.commit_tracked(Tracked({".gitignore": "build/\n"}))
        self.repo.write("build/output.txt", CRLF, tracked=False)
        ignored = self.git_status("check-ignore", "-q", "build/output.txt")
        assert ignored == 0, f"git does not ignore build/output.txt (check-ignore exited {ignored})"

        run = self.repo.launch("eol")

        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed'"
        assert CLEAN_MSG in run.output, f"standard output {run.output!r} lacks the clean message"

    def test_outside_a_repository_is_not_judged(self) -> None:
        """Outside a repository, git's failure is not judged and prints nothing."""
        shutil.rmtree(self.repo.root / ".git")
        probe = self.git_status("ls-files", "--others", "--exclude-standard", "--", ".", ceiling=True)
        assert probe != 0, "git still finds a repository above the working tree"

        run = self.repo.launch("eol", GIT_CEILING_DIRECTORIES=str(self.tmp_path))

        assert run.verdict == "not judged", f"verdict was {run.verdict!r}, expected 'not judged'"
        assert run.output == "", f"standard output was {run.output!r}, expected none"
        assert "not a git repository" in run.stderr, f"standard error {run.stderr!r} lacks git's reason"

    def test_git_grep_itself_failing_is_distinct_from_outside_a_repository(self) -> None:
        """Git grep failing alone is not judged, with no untracked or clean message."""
        self.repo.run("git", "config", "grep.patternType", "bogus")
        listing = self.git_status("ls-files", "--others", "--exclude-standard", "--", ".")
        assert listing == 0, f"git ls-files exited {listing}, expected the failure to be git grep's alone"
        search = self.git_status("grep", "-lIP", r"\r$", "--", ".")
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
        self.commit_tracked(Tracked({"file.txt": CRLF}))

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
        self.commit_tracked(Tracked({}, attributes="* text=auto eol=lf\n"))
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
