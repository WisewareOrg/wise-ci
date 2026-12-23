"""Specifies the `docs_index` check: every tracked Markdown file is claimed by a row of the index.

Each case starts from the valid repository `fixtures.build_valid` writes, committed: an overview document and two
subtree directories, `alpha/` and `beta/`, claimed by three rows. It writes its own seed over that repository and
launches the check as the runner does. Every defective input is created in the case; none is committed here.
"""

from collections.abc import Mapping
from pathlib import Path

import pytest

from wise_ci._testing.repo import FixtureRepo, Untracked
from wise_ci.docs_index import fixtures
from wise_ci.docs_index.fixtures import (
    ALPHA,
    BASE_INDEX,
    BETA,
    INDEX,
    OVERVIEW,
    ROW_ALPHA,
    ROW_BETA,
    ROW_OVERVIEW,
    index,
    row,
)

Files = Mapping[str, str | Untracked | None]

HEADER = fixtures.HEADER

FAILED = "docs_index: the documentation set and its index disagree"
PASSED = "every tracked document is claimed:"
MACHINERY = "machinery, claimed by nothing:"
UNTRACKED = "untracked, so this check cannot read it — git add or gitignore it"
DOT_FILE_ROW = "| [`../.HIDDEN.md`](../.HIDDEN.md) | g | e |\n"
SHAPE_MOVED = "docs/README.md: no index row parsed — the table's shape has moved"
THREE_CELLS = "expected Document, Guarantees, Excludes"

# Each case is (files written over the valid repository, the problem lines reported). A file is tracked text, an
# `Untracked` text, or `None` to remove it; a list of file sets is seeded in order.
MUST_FAIL = [
    pytest.param(
        {"docs/NEWDOC.md": "# New\n"},
        ["docs/NEWDOC.md has no row in docs/README.md"],
        id="unindexed-document",
    ),
    pytest.param(
        {INDEX: index(ROW_OVERVIEW, ROW_ALPHA)},
        ["docs/beta/README.md has no row in docs/README.md"],
        id="subtree-row-deleted-while-its-document-remains",
    ),
    pytest.param(
        {INDEX: index(ROW_OVERVIEW, row("alpha/", "alpha/GONE.md"), ROW_BETA)},
        ["docs/README.md: row 'alpha/' links 'alpha/GONE.md', which is not a tracked file"],
        id="row-links-an-untracked-file",
    ),
    pytest.param(
        {INDEX: index(ROW_OVERVIEW, row("alpha/", "alpha/README.md", guarantees=""), ROW_BETA)},
        ["docs/README.md: row 'alpha/' has an empty Guarantees cell"],
        id="empty-guarantees-cell",
    ),
    pytest.param(
        {INDEX: index(ROW_OVERVIEW, row("alpha/", "alpha/README.md", excludes=""), ROW_BETA)},
        ["docs/README.md: row 'alpha/' has an empty Excludes cell"],
        id="empty-excludes-cell",
    ),
    pytest.param(
        {
            INDEX: "# Index\n\n"
            "- [`OVERVIEW.md`](OVERVIEW.md) — g — e\n"
            "- [`alpha/`](alpha/README.md) — g — e\n"
            "- [`beta/`](beta/README.md) — g — e\n"
        },
        [SHAPE_MOVED, "\n  docs/OVERVIEW.md has no row in docs/README.md"],
        id="rows-reshaped-as-list-items",
    ),
    pytest.param(
        {INDEX: index(ROW_OVERVIEW, ROW_ALPHA, ROW_ALPHA, ROW_BETA)},
        ["docs/README.md: 'alpha/' has two rows — one fact, one canonical home"],
        id="two-rows-for-one-rendered-path",
    ),
    pytest.param(
        {"docs/alpha-old.md": "# Old\n"},
        ["docs/alpha-old.md has no row in docs/README.md"],
        id="sibling-sharing-a-subtree-rows-prefix",
    ),
    pytest.param(
        # Rows are compared by the path they resolve to, not by their rendered text.
        {"docs/CI.md": "# CI\n", INDEX: BASE_INDEX + row("CI.md", "CI.md") + row("./CI.md", "CI.md")},
        ["docs/README.md: './CI.md' has two rows — one fact, one canonical home"],
        id="two-rows-for-one-file-spelled-differently",
    ),
    pytest.param(
        # A link resolves to a tracked file, never a directory, whatever the row claims.
        {INDEX: index(ROW_OVERVIEW, row("alpha/", "alpha/"), ROW_BETA)},
        ["docs/README.md: row 'alpha/' links 'alpha/', which is not a tracked file"],
        id="row-links-a-directory",
    ),
    pytest.param(
        # Only a row whose every cell is dashes is the separator; one dash cell is judged as a row.
        {INDEX: BASE_INDEX + "| --- | g | e |\n"},
        ["docs/README.md: Document cell '---' is not a backticked-path link"],
        id="row-with-one-dash-cell",
    ),
    pytest.param(
        # A subtree row needs a document beneath the directory, not a file sharing its name.
        {"docs/ghost.md": "# Ghost\n", INDEX: BASE_INDEX + row("ghost.md", "ghost.md") + row("ghost/", "ghost.md")},
        ["docs/README.md: row 'ghost/' claims a directory holding no tracked document"],
        id="subtree-row-beside-a-same-named-file",
    ),
    pytest.param(
        {INDEX: BASE_INDEX + row("GHOST.md", "OVERVIEW.md")},
        ["docs/README.md: row 'GHOST.md' names no tracked document"],
        id="file-row-names-no-tracked-document",
    ),
    pytest.param(
        {INDEX: BASE_INDEX + row("ghost/", "OVERVIEW.md")},
        ["docs/README.md: row 'ghost/' claims a directory holding no tracked document"],
        id="subtree-row-over-a-directory-holding-no-document",
    ),
    pytest.param(
        {
            ".github/NOTES.md": "# Notes\n",
            INDEX: BASE_INDEX + row("../.github/NOTES.md", "../.github/NOTES.md"),
        },
        ["docs/README.md: row '../.github/NOTES.md' indexes a dot-directory, which is machinery"],
        id="row-indexes-a-dot-directory",
    ),
    pytest.param(
        # A dot-*file* is not a dot-*directory*: only a path with a `/` after its leading dot is machinery.
        {".HIDDEN.md": "# Hidden\n"},
        [".HIDDEN.md has no row in docs/README.md"],
        id="dot-file-at-the-root",
    ),
    pytest.param(
        {"docs/alpha/DRAFT.md": Untracked("# Draft\n")},
        [f"docs/alpha/DRAFT.md: {UNTRACKED}"],
        id="untracked-document",
    ),
    pytest.param(
        {".github/DRAFT.md": Untracked("# Draft\n")},
        [f".github/DRAFT.md: {UNTRACKED}"],
        id="untracked-document-under-a-dot-directory",
    ),
    pytest.param(
        {INDEX: BASE_INDEX + "| `<check>/README.md` | g | e |\n"},
        ["docs/README.md: Document cell '`<check>/README.md`' is not a backticked-path link"],
        id="placeholder-row",
    ),
    pytest.param(
        [{path: None for path in (INDEX, OVERVIEW, ALPHA, BETA)}, {INDEX: Untracked(index(row("alpha/", "alpha/")))}],
        ["git ls-files reported no tracked Markdown file"],
        id="no-tracked-markdown",
    ),
]

# Legal Markdown the check refuses (wise_ci/docs_index/README.md § Known rejections): each fails rather than
# letting a defect through.
KNOWN_REJECTIONS = [
    pytest.param(
        {
            INDEX: "# Index\n\n| Document | Guarantees | Excludes |\n|:---|:---|:---|\n"
            + ROW_OVERVIEW
            + ROW_ALPHA
            + ROW_BETA
        },
        ["docs/README.md: Document cell ':---' is not a backticked-path link"],
        id="gfm-alignment-delimiters",
    ),
    pytest.param(
        {INDEX: BASE_INDEX + "\n| A | B |\n|---|---|\n| one | two |\n"},
        [f"docs/README.md: a row has 2 cells, {THREE_CELLS}"],
        id="a-second-table",
    ),
    pytest.param(
        # A code fence is not skipped: every `|`-leading line is read as an index row.
        {INDEX: BASE_INDEX + "\n```\n| A | B |\n```\n"},
        [f"docs/README.md: a row has 2 cells, {THREE_CELLS}"],
        id="fenced-table-example",
    ),
    pytest.param(
        {
            INDEX: "# Index\n\n"
            + "".join("  " + line + "\n" for line in (HEADER + ROW_OVERVIEW + ROW_ALPHA + ROW_BETA).splitlines())
        },
        [SHAPE_MOVED],
        id="table-indented-two-spaces",
    ),
    pytest.param(
        {INDEX: index("| [OVERVIEW.md](OVERVIEW.md) | g | e |\n", ROW_ALPHA, ROW_BETA)},
        ["docs/README.md: Document cell '[OVERVIEW.md](OVERVIEW.md)' is not a backticked-path link"],
        id="link-text-without-backticks",
    ),
    pytest.param(
        {INDEX: index(ROW_OVERVIEW, "| [`alpha/`](alpha/README.md) | a \\| b | e |\n", ROW_BETA)},
        [f"docs/README.md: a row has 4 cells, {THREE_CELLS}"],
        id="escaped-pipe-in-a-cell",
    ),
]

MUST_PASS = [
    pytest.param({"docs/alpha/0001-first.md": "# 0001\n"}, id="new-document-under-a-subtree-row"),
    pytest.param({"docs/beta/MODEL.md": "# Model\n"}, id="second-document-under-a-subtree-row"),
    pytest.param({"docs/alpha/a/b/DEEP.md": "# Deep\n"}, id="document-nested-two-levels-under-a-subtree-row"),
    pytest.param(
        {"docs/CI.md": "# CI\n", INDEX: BASE_INDEX + row("CI.md", "CI.md")},
        id="file-row-whose-rendered-path-and-link-agree",
    ),
    pytest.param({"notes.txt": Untracked("scratch\n")}, id="untracked-file-that-is-not-markdown"),
    pytest.param(
        # A row may claim a dot-*file* at the root: only a dot-*directory* is machinery.
        {".HIDDEN.md": "# Hidden\n", INDEX: BASE_INDEX + DOT_FILE_ROW},
        id="file-row-for-a-dot-file-at-the-root",
    ),
]


class TestDocsIndex:
    """The check over the valid repository, seeded per case."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build the valid repository and commit it.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        self.repo.commit()

    @pytest.mark.parametrize(("files", "reports"), MUST_FAIL + KNOWN_REJECTIONS)
    def test_must_fail(self, files: Files | list[Files], reports: list[str]) -> None:
        """Every must-fail seed, and every piece of legal Markdown the check refuses, fails and reports its problems.

        Args:
            files: The files seeded over the valid repository, or the file sets seeded in order.
            reports: The problems the run reports.
        """
        for layer in files if isinstance(files, list) else [files]:
            self.repo.seed(layer)

        run = self.repo.launch("docs_index")

        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed': {run.stderr}"
        assert FAILED in run.stderr, f"stderr lacks the header {FAILED!r}: {run.stderr}"
        for report in reports:
            assert report in run.stderr, f"stderr lacks {report!r}: {run.stderr}"
        assert PASSED not in run.output, f"stdout claims every document is claimed: {run.output}"

    @pytest.mark.parametrize("files", MUST_PASS)
    def test_must_pass(self, files: Files) -> None:
        """Every must-pass seed passes cleanly with no machinery named.

        Args:
            files: The files seeded over the valid repository.
        """
        self.repo.seed(files)

        run = self.repo.launch("docs_index")

        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed': {run.stderr}"
        assert run.stderr == "", f"stderr was {run.stderr!r}, expected empty"
        assert f"{MACHINERY} none" in run.output, f"stdout lacks 'machinery ... none': {run.output}"

    def test_valid_repository_passes_and_counts(self) -> None:
        """The valid repository passes cleanly, naming no machinery and counting its rows and documents."""
        run = self.repo.launch("docs_index")

        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed': {run.stderr}"
        assert run.stderr == "", f"stderr was {run.stderr!r}, expected empty"
        assert f"{MACHINERY} none" in run.output, f"stdout lacks 'machinery ... none': {run.output}"
        assert f"{PASSED} 3 index row(s), 4 document(s)." in run.output, f"stdout was {run.output!r}"

    def test_gitignored_untracked_document_is_outside_the_guard(self) -> None:
        """The untracked guard reads what git would let be added: an ignored file is not reported."""
        self.repo.seed({".gitignore": "drafts/\n", "docs/drafts/DRAFT.md": Untracked("# Draft\n")})
        ignored = self.repo.exit_status("git", "check-ignore", "-q", "docs/drafts/DRAFT.md")
        assert ignored == 0, "git does not ignore the draft, so the case does not isolate the guard"

        run = self.repo.launch("docs_index")

        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed': {run.stderr}"
        assert run.stderr == "", f"stderr was {run.stderr!r}, expected empty"

    def test_missing_index_fails_naming_it(self) -> None:
        """A missing index is a failure that names it, never a crash or a pass."""
        self.repo.seed({INDEX: None})

        run = self.repo.launch("docs_index")

        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed': {run.stderr}"
        assert "docs/README.md: missing" in run.stderr, f"stderr does not report the missing index: {run.stderr}"
        assert PASSED not in run.output, f"stdout claims every document is claimed: {run.output}"

    def test_dot_directory_document_is_machinery_and_named(self) -> None:
        """A document under a dot-directory is machinery, and the pass names it."""
        self.repo.seed({".github/pull_request_template.md": "# Template\n"})

        run = self.repo.launch("docs_index")

        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed': {run.stderr}"
        assert f"{MACHINERY} .github/" in run.output, f"stdout does not name .github/: {run.output}"

    def test_new_dot_directory_passes_and_is_named(self) -> None:
        """The accepted gap (wise_ci/docs_index/README.md § What this does not catch).

        A new top-level dot-directory is machinery the moment it exists, with no edit anywhere, and the machinery line
        is what names it.
        """
        self.repo.seed({".github/NOTES.md": "# Notes\n", ".notes/NOTES.md": "# Notes\n"})

        run = self.repo.launch("docs_index")

        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed': {run.stderr}"
        assert f"{MACHINERY} .github/ .notes/" in run.output, f"stdout does not name both directories: {run.output}"

    def test_every_problem_is_reported_in_one_run(self) -> None:
        """Findings accumulate rather than short-circuiting, and the header counts them."""
        self.repo.seed(
            {
                "docs/NEWDOC.md": "# New\n",
                INDEX: BASE_INDEX + row("GHOST.md", "OVERVIEW.md"),
                "docs/DRAFT.md": Untracked("# Draft\n"),
            }
        )

        run = self.repo.launch("docs_index")

        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed': {run.stderr}"
        for report in (
            f"{FAILED} (3):",
            "docs/DRAFT.md: untracked",
            "row 'GHOST.md' names no tracked document",
            "docs/NEWDOC.md has no row in docs/README.md",
        ):
            assert report in run.stderr, f"stderr lacks {report!r}: {run.stderr}"

    def test_outside_a_repository_is_not_judged(self) -> None:
        """Git failing outright is the check not running, not a finding about the documents."""
        self.repo.leave_git()

        run = self.repo.launch("docs_index")

        assert run.verdict == "not judged (exit 1)", f"verdict was {run.verdict!r}, expected a crash: {run.stderr}"
        assert PASSED not in run.output, f"stdout claims every document is claimed: {run.output}"
        assert "CalledProcessError" in run.stderr, f"the failure is not the git call itself: {run.stderr}"
        assert "'ls-files', '-z', '*.md'" in run.stderr, f"the failing call is not the listing: {run.stderr}"
