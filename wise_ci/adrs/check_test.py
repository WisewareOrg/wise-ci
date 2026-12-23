"""Specifies the `adrs` check: its three stages and the entry that runs them.

The stages are `check_adr_index` (the decisions directory and its index table agree), `check_adr_revs` (every
citation of an ADR pins that ADR's current rev) and `check_adr_release` (no ADR is more than one rev past its rev on
the default branch). The check runs every stage and fails if any found a problem, each stage under an `adrs: <stage>`
header.

Every case launches the check as the runner does, against the valid repository of `fixtures.build_valid` committed
to a real git repository with a real `origin`, overlaid with the one seed the case writes. The stages run inside one
process, so a seed exercising one stage's reporting must leave the others clean: the valid repository satisfies all
three, and both `check_adr_revs`'s untracked-file guard and its rule that every entry in `docs/decisions/` is an ADR,
the index or the template apply to every seed.

An uppercase `.MD` extension and a stray non-ADR entry in `docs/decisions/` are invisible to `check_adr_index` but
rejected by `check_adr_revs`: those two cases assert that `check_adr_index` still passes while the run fails.

Where no file under `docs/decisions/` is tracked there is nothing to judge, whatever a citation elsewhere says. A
present directory with a tracked file but no README is a crash, and a README alone leaves every citation unjudged. A
citation wrapped across a line break right after the three letters is reported malformed on that line, whatever comes
next: a missing number, a present one, a blockquote continuation, an indented one or, a documented false positive, a
year.

No case spells a live citation as a literal string: every one is built at runtime from separate parts, so this
file's own text never reads as a citation when the check judges wise-ci's own tree.
"""

import re
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

import pytest

from wise_ci._testing.repo import FixtureRepo, Run
from wise_ci.adrs.fixtures import ADR, FILE_0001, FILE_0002, adr_text, build_valid, cite, index, link, row

STAGES = ("check_adr_index", "check_adr_revs", "check_adr_release")

INDEX_FAILED = "adrs: the decisions directory and its index disagree"
INDEX_PASSED = "and its index agree:"
REVS_FAILED_HEADER = "problem(s):"
REVS_PASSED = "every one pinning the current rev"
RELEASE_FAILED_HEADER = "check_adr_release:"
RELEASE_PASSED = "ADR(s) read from the default branch; every ADR at most one rev past its release"

FAIL_HEADER = {
    "check_adr_index": INDEX_FAILED,
    "check_adr_revs": REVS_FAILED_HEADER,
    "check_adr_release": RELEASE_FAILED_HEADER,
}
PASSED = {
    "check_adr_index": INDEX_PASSED,
    "check_adr_revs": REVS_PASSED,
    "check_adr_release": RELEASE_PASSED,
}

DECISIONS_FILES = (
    "docs/decisions/README.md",
    "docs/decisions/TEMPLATE.md",
    f"docs/decisions/{FILE_0001}",
    f"docs/decisions/{FILE_0002}",
)


class Link(NamedTuple):
    """A symbolic link to write and track.

    Attributes:
        target: What the link points at, relative to the link's directory.
    """

    target: str


class Untracked(NamedTuple):
    """A file to write and leave untracked.

    Attributes:
        text: The file's content.
    """

    text: str


File = str | bytes | Link | Untracked | None
Files = dict[str, File]

NO_DECISIONS: Files = {path: None for path in DECISIONS_FILES}


def adr_0002_at(rev: int) -> Files:
    """Move the second ADR to `rev`, with everything `check_adr_revs` ties to it: changelog, index row, pinned citation.

    Args:
        rev: The rev to move the ADR to.

    Returns:
        The files to overlay on the valid repository.
    """
    return {
        f"docs/decisions/{FILE_0002}": adr_text("0002", rev=rev),
        "docs/decisions/README.md": index(row("0001", 1, FILE_0001), row("0002", rev, FILE_0002)),
        "CITATIONS.md": (
            f"Prose citation: {cite('0001', 1)}.\n\n"
            f"Link citation: {link('0002', rev, f'docs/decisions/{FILE_0002}')}.\n"
        ),
    }


def with_adr(number: str, filename: str, rev: int = 1) -> Files:
    """Add a third indexed ADR at `rev`.

    Args:
        number: The ADR number.
        filename: The ADR's filename.
        rev: The rev.

    Returns:
        The files to overlay on the valid repository.
    """
    return {
        f"docs/decisions/{filename}": adr_text(number, rev=rev),
        "docs/decisions/README.md": index(
            row("0001", 1, FILE_0001), row("0002", 1, FILE_0002), row(number, rev, filename)
        ),
    }


def stage_header(stage: str) -> str:
    """Build a stage's header line.

    Args:
        stage: The stage's name.

    Returns:
        The header line.
    """
    return f"adrs: {stage}"


def read_line(count: int) -> str:
    """Build the success line counting `count` default-branch ADRs.

    Args:
        count: The number of ADR files the success line must count.

    Returns:
        The expected success-line text.
    """
    return f"{count} {RELEASE_PASSED}"


def too_far(path: str, rev: int, default_rev: int) -> str:
    """Build the finding for an ADR too far ahead of the default branch.

    Args:
        path: The ADR's path.
        rev: The ADR's rev in the working tree.
        default_rev: The rev the default branch carries.

    Returns:
        The finding's text.
    """
    return f"\n  {path} is at rev {rev}, but the default branch is at rev {default_rev}"


def unreleased(path: str, rev: int) -> str:
    """Build the finding for an ADR with no readable rev on the default branch.

    Args:
        path: The ADR's path.
        rev: The ADR's rev in the working tree.

    Returns:
        The finding's text.
    """
    return f"\n  {path} is at rev {rev}, but no rev of it is readable on the default branch"


def assert_no_traceback(run: Run) -> None:
    """Assert a run printed no traceback.

    Args:
        run: The launched check.
    """
    assert "Traceback" not in run.output, f"the check crashed; stdout:\n{run.output}"
    assert "Traceback" not in run.stderr, f"the check crashed; stderr:\n{run.stderr}"


def assert_fails_at(run: Run, stage: str, needles: str | tuple[str, ...] = ()) -> None:
    """Assert a run failed at one stage, with every needle in its output.

    Args:
        run: The launched check.
        stage: The stage's name.
        needles: The text, or texts, the output must contain.
    """
    wanted = (needles,) if isinstance(needles, str) else needles
    assert run.verdict == "failed", f"expected the verdict failed, got {run.verdict}; stderr:\n{run.stderr}"
    for each in STAGES:
        assert stage_header(each) in run.output, f"the header of {each} is missing; stdout:\n{run.output}"
    assert FAIL_HEADER[stage] in run.stderr, f"the failure header of {stage} is missing; stderr:\n{run.stderr}"
    assert PASSED[stage] not in run.output, f"{stage} printed its pass line; stdout:\n{run.output}"
    for needle in wanted:
        assert needle in run.stderr, f"{needle!r} is missing from stderr; stdout:\n{run.output}\nstderr:\n{run.stderr}"
    assert_no_traceback(run)


def assert_passes(run: Run) -> None:
    """Assert a run passed every stage.

    Args:
        run: The launched check.
    """
    assert run.verdict == "passed", f"expected the verdict passed, got {run.verdict}; stderr:\n{run.stderr}"
    assert run.stderr == "", f"a passing run printed to stderr:\n{run.stderr}"
    for each in STAGES:
        assert stage_header(each) in run.output, f"the header of {each} is missing; stdout:\n{run.output}"
    for marker in PASSED.values():
        assert marker in run.output, f"the pass line {marker!r} is missing; stdout:\n{run.output}"
    assert_no_traceback(run)


def assert_passes_reading(run: Run, count: int) -> None:
    """Assert a run passed and its success line counts `count` default-branch ADRs.

    Args:
        run: The launched check.
        count: The number of ADR files the success line must count.
    """
    assert_passes(run)
    assert read_line(count) in run.output, f"expected the success line to count {count} ADR(s); stdout:\n{run.output}"


def assert_release_fails(run: Run, *problems: str) -> None:
    """Assert only the release stage failed, with exactly these indented lines under its count header.

    Args:
        run: The launched check.
        *problems: The indented finding lines the release stage must print.
    """
    assert_fails_at(run, "check_adr_release", (f"{RELEASE_FAILED_HEADER} {len(problems)} problem(s):", *problems))
    assert INDEX_PASSED in run.output, f"the index stage's verdict is missing; stdout:\n{run.output}"
    assert REVS_PASSED in run.output, f"the revs stage's verdict is missing; stdout:\n{run.output}"
    assert "absent" not in run.stderr, f"an unreadable default-branch rev is not 'absent'; stderr:\n{run.stderr}"


def assert_revs_fails_and_release_is_silent(run: Run, revs_problem: str) -> None:
    """Assert the revs stage failed on a working-tree ADR that the release stage leaves unjudged.

    Args:
        run: The launched check.
        revs_problem: The problem text the revs stage must report.
    """
    assert_fails_at(run, "check_adr_revs", revs_problem)
    assert RELEASE_FAILED_HEADER not in run.stderr, (
        f"the release stage judged an ADR the revs stage owns; stderr:\n{run.stderr}"
    )
    assert read_line(2) in run.output, (
        f"expected the release stage to read 2 default-branch ADRs; stdout:\n{run.output}"
    )


def assert_crashed_after(run: Run, stage: str, error: str) -> None:
    """Assert the run crashed with a traceback naming `error`, the stages before `stage` having printed their verdicts.

    Args:
        run: The launched check.
        stage: The stage the crash happened in.
        error: The exception's name.
    """
    assert run.verdict == "not judged (exit 1)", f"expected a crash, got {run.verdict}; stderr:\n{run.stderr}"
    assert "Traceback" in run.stderr, f"the crash printed no traceback; stderr:\n{run.stderr}"
    assert error in run.stderr, f"the traceback must name {error}; stderr:\n{run.stderr}"
    assert stage_header(stage) in run.output, f"the header of {stage} is missing; stdout:\n{run.output}"


class Fixture:
    """A committed valid repository with a real `origin`, and the seed it takes."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> Iterator[None]:
        """Build the valid repository and commit it, so `origin` holds it as the default branch.

        Args:
            tmp_path: The case's temporary directory.

        Yields:
            None: Nothing; the case runs inside.
        """
        self.tmp_path = tmp_path
        self.repo = FixtureRepo(tmp_path / "repo")
        build_valid(self.repo)
        self.repo.commit()
        yield

    def seed(self, files: Files) -> None:
        """Write the case's files over the valid repository.

        Args:
            files: Each path and what it becomes: text, bytes, a link, an untracked file, or None to remove it.
        """
        for path, content in files.items():
            if content is None:
                self.repo.remove(path)
            elif isinstance(content, Link):
                (self.repo.root / path).parent.mkdir(parents=True, exist_ok=True)
                (self.repo.root / path).symlink_to(content.target)
                self.repo.track(path)
            elif isinstance(content, bytes):
                (self.repo.root / path).write_bytes(content)
                self.repo.track(path)
            elif isinstance(content, Untracked):
                self.repo.write(path, content.text, tracked=False)
            else:
                self.repo.write(path, content)

    def default_branch_carries(self, files: Files) -> None:
        """Make `origin`'s default branch the valid repository with `files` overlaid, and leave the working tree valid.

        Args:
            files: The files the default branch differs in; none leaves it the valid repository.
        """
        if not files:
            return
        self.seed(files)
        self.repo.commit()
        self.repo.run("git", "switch", "-q", "-c", "feature", "HEAD~1")


# check_adr_index
INDEX_FAILS = [
    pytest.param(
        {"docs/decisions/0003-gamma.md": "# 0003 — Gamma\n"},
        "docs/decisions/0003-gamma.md has no row in docs/decisions/README.md",
        id="adr-file-with-no-row",
    ),
    pytest.param(
        {
            "docs/decisions/README.md": index(
                row("0001", 1, FILE_0001), row("0002", 1, FILE_0002), row("0003", 1, "0003-ghost.md")
            )
        },
        "docs/decisions/README.md row 0003 names no ADR file",
        id="row-naming-no-file",
    ),
    pytest.param(
        {f"docs/decisions/{FILE_0002}": None, "docs/decisions/0002-renamed.md": "# 0002 — Beta\n"},
        f"docs/decisions/README.md row 0002 links '{FILE_0002}', but the file is '0002-renamed.md'",
        id="row-linking-the-wrong-filename",
    ),
    pytest.param(
        {"docs/decisions/0002-dup.md": "# 0002 — Dup\n"},
        f"number 0002 is carried by two files: {FILE_0002}, 0002-dup.md",
        id="two-files-carrying-one-number",
    ),
    pytest.param(
        {
            "docs/decisions/README.md": index(
                row("0001", 1, FILE_0001), row("0002", 1, FILE_0002), row("0002", 1, FILE_0002)
            )
        },
        "docs/decisions/README.md has two rows for number 0002",
        id="two-rows-for-one-number",
    ),
    pytest.param(
        {
            f"docs/decisions/{FILE_0001}": None,
            "docs/decisions/0000-alpha.md": "# 0000 — Alpha\n",
            "docs/decisions/README.md": index(row("0000", 1, "0000-alpha.md"), row("0002", 1, FILE_0002)),
        },
        "ADR numbering is not contiguous from 0001: expected 0001, found 0000",
        id="numbering-not-contiguous-from-0001",
    ),
    pytest.param(
        {"docs/decisions/notes.md": "# Notes\n", "docs/decisions/00010-x.md": "# x\n"},
        (
            "docs/decisions/notes.md is not named NNNN-<slug>.md",
            "docs/decisions/00010-x.md is not named NNNN-<slug>.md",
        ),
        id="file-not-named-nnnn-slug-md",
    ),
    pytest.param(
        {"docs/decisions/0003-notreal.md/inside.txt": "x\n"},
        "docs/decisions/0003-notreal.md is not a readable file",
        id="a-directory-named-like-an-adr",
    ),
    pytest.param(
        {"docs/decisions/0004-ghost.md": Link("0004-nonexistent.md")},
        "docs/decisions/0004-ghost.md is not a readable file",
        id="a-dangling-symlink-named-like-an-adr",
    ),
]

# A target with a non-.md extension, unlike an index test's own "0009-nope.md": the revs stage reads the same
# link-shaped text and would otherwise judge it as an untitled link to an ADR file. The indentation point under
# test, a row regex anchored to line start, does not depend on the target's extension.
INDEX_PASSES = [
    pytest.param(
        {
            "docs/decisions/0003-gamma.md": adr_text("0003"),
            "docs/decisions/README.md": index(
                row("0001", 1, FILE_0001), row("0002", 1, FILE_0002), row("0003", 1, "0003-gamma.md")
            ),
        },
        id="a-new-adr-plus-its-row",
    ),
    pytest.param(
        {
            "docs/decisions/README.md": index(
                f'| [0001]({FILE_0001} "Alpha") | 1 | 2026-01-01 | Decision 0001 |\n', row("0002", 1, FILE_0002)
            )
        },
        id="row-target-titled",
    ),
    pytest.param(
        {
            "docs/decisions/README.md": index(
                f"| [0001](<{FILE_0001}>) | 1 | 2026-01-01 | Decision 0001 |\n", row("0002", 1, FILE_0002)
            )
        },
        id="row-target-angle-bracketed",
    ),
    pytest.param(
        {
            "docs/decisions/README.md": index(
                f"| [0001](./{FILE_0001}) | 1 | 2026-01-01 | Decision 0001 |\n", row("0002", 1, FILE_0002)
            )
        },
        id="row-target-leading-dot-slash",
    ),
    pytest.param(
        {
            "docs/decisions/README.md": index(
                f"| [0001]({FILE_0001}#context) | 1 | 2026-01-01 | Decision 0001 |\n", row("0002", 1, FILE_0002)
            )
        },
        id="row-target-with-anchor",
    ),
    pytest.param(
        {
            "docs/decisions/README.md": index(row("0001", 1, FILE_0001), row("0002", 1, FILE_0002))
            + "    "
            + row("0009", 1, "0009-nope.txt")
        },
        id="a-4-space-indented-example-row",
    ),
    # This file lies outside docs/decisions/, so the index stage never reads it, but the revs stage scans every
    # tracked file for citations and would flag a row-shaped link to an ADR file.
    pytest.param(
        {"docs/OTHER.md": row("0009", 1, "0009-nope.txt")},
        id="a-row-in-a-markdown-file-outside-decisions",
    ),
]


class TestIndexStage(Fixture):
    """The decisions directory and its index table, judged by `check_adr_index`."""

    @pytest.mark.parametrize(("files", "needles"), INDEX_FAILS)
    def test_a_disagreement_between_directory_and_index_fails_the_index_stage(
        self, files: Files, needles: str | tuple[str, ...]
    ) -> None:
        """Each way the directory and its index can disagree is reported by the index stage.

        Args:
            files: The seed.
            needles: The text the findings must contain.
        """
        self.seed(files)

        run = self.repo.launch("adrs")

        assert_fails_at(run, "check_adr_index", needles)

    @pytest.mark.parametrize("files", INDEX_PASSES)
    def test_a_spelling_the_index_stage_accepts_passes(self, files: Files) -> None:
        """A directory and index in agreement pass, however the row's target is spelled.

        Args:
            files: The seed.
        """
        self.seed(files)

        run = self.repo.launch("adrs")

        assert_passes(run)

    def test_an_untracked_adr_file_with_no_row_is_still_judged(self) -> None:
        """The index stage's population is the directory, so no untracked guard applies to it.

        The revs stage independently guards on untracked files, so the run fails for two reasons; only the index
        stage's own report is pinned here.
        """
        self.seed({"docs/decisions/0003-untracked.md": Untracked("# 0003 — Untracked\n")})

        run = self.repo.launch("adrs")

        assert run.verdict == "failed", f"expected the verdict failed, got {run.verdict}"
        assert "docs/decisions/0003-untracked.md has no row in docs/decisions/README.md" in run.stderr, (
            f"the index stage did not report the untracked ADR; stderr:\n{run.stderr}"
        )

    def test_a_fenced_code_block_row_is_read_as_a_real_row(self) -> None:
        """There is no fence blanking, so an illustrative example table in the index is read like any other row.

        The fenced row sits in the index's own self-link column, which the revs stage always strips for the index
        regardless of fencing, so it stays clean there too.
        """
        self.seed(
            {
                "docs/decisions/README.md": index(row("0001", 1, FILE_0001), row("0002", 1, FILE_0002))
                + "\n```\n"
                + row("0009", 1, "0009-example.md")
                + "```\n"
            }
        )

        run = self.repo.launch("adrs")

        assert run.verdict == "failed", f"expected the verdict failed, got {run.verdict}"
        assert "docs/decisions/README.md row 0009 names no ADR file" in run.stderr, (
            f"the fenced row was not read as a row; stderr:\n{run.stderr}"
        )

    def test_an_uppercase_extension_is_invisible_to_the_index_stage_but_rejected_by_the_revs_stage(self) -> None:
        """The index stage's `.md` test is case-sensitive, so it skips an uppercase extension and reports nothing.

        The revs stage reports any docs/decisions/ entry that is not the index, the template or a lowercase ADR
        name, so the run fails for a reason the index stage does not share. Both facts hold at once.
        """
        self.seed({"docs/decisions/0003-upper.MD": "# 0003 — Upper\n"})

        run = self.repo.launch("adrs")

        assert INDEX_PASSED in run.output, f"the index stage did not pass; stdout:\n{run.output}"
        assert run.verdict == "failed", f"expected the verdict failed, got {run.verdict}"
        assert "0003-upper.MD" in run.stderr, f"the revs stage did not name the entry; stderr:\n{run.stderr}"

    def test_a_stray_non_adr_entry_is_invisible_to_the_index_stage_but_rejected_by_the_revs_stage(self) -> None:
        """The index stage only looks at `.md`-named entries, so a text file and a subdirectory are skipped.

        The revs stage reports every docs/decisions/ entry that is not an ADR, the index or the template: the mirror
        of the uppercase-extension case, and not fixable without changing what either stage means.
        """
        self.seed({"docs/decisions/notes.txt": "scratch\n"})
        (self.repo.root / "docs/decisions/assets").mkdir()

        run = self.repo.launch("adrs")

        assert INDEX_PASSED in run.output, f"the index stage did not pass; stdout:\n{run.output}"
        assert run.verdict == "failed", f"expected the verdict failed, got {run.verdict}"
        assert "notes.txt" in run.stderr, f"the revs stage did not name the entry; stderr:\n{run.stderr}"


# check_adr_revs
REVS_FAILS = [
    pytest.param(
        {"CITATIONS.md": f"Prose citation: {cite('0001')}.\n"},
        f"cites {ADR} 0001 without a rev",
        id="prose-citation-with-no-rev",
    ),
    pytest.param(
        {"CITATIONS.md": f"Prose citation: {cite('0001', 2)}.\n"},
        f"pins {ADR} 0001 rev 2, current is rev 1",
        id="prose-citation-pinning-a-stale-rev",
    ),
    pytest.param(
        {"CITATIONS.md": f"Link: [{cite('0002')}](docs/decisions/{FILE_0002}).\n"},
        f"is titled '{ADR} 0002', expected `{ADR} 0002 rev N`",
        id="link-titled-with-a-bare-number",
    ),
    pytest.param(
        {"CITATIONS.md": f"Link: {link('0001', 1, f'docs/decisions/{FILE_0002}')}.\n"},
        f"link titled {ADR} 0001 targets {FILE_0002}",
        id="link-title-naming-a-different-adr-than-it-targets",
    ),
    pytest.param(
        {
            f"docs/decisions/{FILE_0001}": adr_text(
                "0001", continuation=f"An ordinary sentence citing {cite('0002')} without a rev."
            )
        },
        f"cites {ADR} 0002 without a rev",
        id="ordinary-prose-inside-a-revisions-section",
    ),
    pytest.param(
        {
            f"docs/decisions/{FILE_0001}": adr_text(
                "0001", continuation=f"  continued, citing {cite('0002')} without a rev"
            )
        },
        f"cites {ADR} 0002 without a rev",
        id="indented-continuation-of-ordinary-prose",
    ),
    pytest.param(
        {
            f"docs/decisions/{FILE_0001}": adr_text(
                "0001", continuation=f"  a continuation pinning {cite('0009', 1)}, which does not exist"
            )
        },
        f"cites {ADR} 0009, which is not an {ADR}",
        id="changelog-continuation-naming-a-number-no-adr-carries",
    ),
    pytest.param(
        {"CITATIONS.md": f"See {cite('0001')} and {link('0001', 1, f'docs/decisions/{FILE_0001}')}.\n"},
        f"cites {ADR} 0001 without a rev",
        id="unpinned-citation-beside-a-correctly-titled-link",
    ),
    pytest.param(
        {
            "docs/decisions/README.md": index(
                row("0001", 1, FILE_0001),
                f"| [0002]({FILE_0002}) | 1 | 2026-01-01 | superseded by {cite('0001', 2)} |\n",
            )
        },
        f"pins {ADR} 0001 rev 2, current is rev 1",
        id="a-stale-citation-in-an-index-rows-decision-cell",
    ),
    pytest.param(
        {"docs/decisions/README.md": index(row("0001", 1, FILE_0001), row("0002", 2, FILE_0002))},
        "docs/decisions/README.md row 0002 says rev 2, its head says rev 1",
        id="index-rev-column-disagreeing-with-the-adrs-head",
    ),
    pytest.param(
        {f"docs/decisions/{FILE_0001}": adr_text("0001", no_rev_line=True)},
        "declares 0 `**Rev:** N` lines, expected 1",
        id="adr-head-with-no-rev-line",
    ),
    pytest.param(
        {
            f"docs/decisions/{FILE_0002}": adr_text("0002", rev=2, changelog=[1]),
            "docs/decisions/README.md": index(row("0001", 1, FILE_0001), row("0002", 2, FILE_0002)),
            "CITATIONS.md": (
                f"Prose citation: {cite('0001', 1)}.\n\n"
                f"Link citation: {link('0002', 2, f'docs/decisions/{FILE_0002}')}.\n"
            ),
        },
        "is at rev 2 but its Revisions section declares [1], expected one line per rev from 1",
        id="adr-revved-with-no-changelog-line-for-the-new-rev",
    ),
    pytest.param(
        {"CITATIONS.md": f"Prose citation: {cite('0001', 1)}.\n\nAlso {cite('0009', 1)}.\n"},
        f"cites {ADR} 0009, which is not an {ADR}",
        id="citation-of-a-number-no-adr-carries",
    ),
    pytest.param(
        {"CITATIONS.md": f"{ADR}s-0001 rev 1, and {ADR.lower()} 0001 rev 1.\n"},
        f"is not a citation this can pin — write `{ADR} 0001 rev N`",
        id="a-plural-a-hyphen-and-the-wrong-case",
    ),
    pytest.param(
        {"CITATIONS.md": f"{ADR}_0001 rev 1, {ADR}#0001 rev 1, {ADR}  0001 rev 1, {ADR} 1 rev 1.\n"},
        f"is not a citation this can pin — write `{ADR} 0001 rev N`",
        id="an-underscore-a-hash-a-doubled-space-and-too-few-digits",
    ),
    pytest.param(
        {
            "CITATIONS.md": (
                f"[ref]: docs/decisions/{FILE_0001}\n\n"
                f"Reference: [{cite('0001', 1)}][ref].\n\n"
                f'Raw: <a href="docs/decisions/{FILE_0002}">{cite("0002", 1)}</a>.\n'
            )
        },
        (
            f"cites an {ADR} as a reference-style link, which carries no rev",
            f"cites an {ADR} as a raw <a href>, which carries no rev",
        ),
        id="a-reference-style-link-and-a-raw-a-href",
    ),
    pytest.param(
        {"CITATIONS.md": f"[{cite('0001', 1)} (see [elsewhere])](docs/decisions/{FILE_0001}).\n"},
        ("is titled", "expected"),
        id="a-link-to-an-adr-whose-title-carries-brackets",
    ),
    pytest.param(
        {"CITATIONS.md": f"See [{cite('0001', 1)}\n](docs/decisions/{FILE_0001})\n"},
        "has no title this can read",
        id="a-link-to-an-adr-wrapped-across-two-lines",
    ),
    pytest.param(
        {
            f"docs/decisions/{FILE_0001}": adr_text("0001", broken_rev_keyword=True),
            f"docs/decisions/{FILE_0002}": adr_text("0002", broken_rev_keyword=True),
            "CITATIONS.md": "no citations here\n",
        },
        "no ADR declared a rev — the head format or this parser is wrong",
        id="the-head-format-changed-everywhere-so-nothing-parses",
    ),
    pytest.param(
        {"CITATIONS.md": f"Link only: {link('0002', 1, f'docs/decisions/{FILE_0002}')}.\n"},
        "no prose citation was judged",
        id="the-prose-citation-spelling-drifted-so-none-is-recognised",
    ),
    pytest.param(
        {"CITATIONS.md": f"Prose only: {cite('0001', 1)}.\n"},
        "no link citation was judged",
        id="the-link-spelling-drifted-so-none-is-recognised",
    ),
    pytest.param(
        {
            f"docs/decisions/{FILE_0002}": adr_text("0002", rev=2),
            "docs/decisions/README.md": index(row("0001", 1, FILE_0001), row("0002", 2, FILE_0002)),
            "CITATIONS.md": (
                f"Prose citation: {cite('0001', 1)}.\n\n"
                f"Link citation, left behind: {link('0002', 1, f'docs/decisions/{FILE_0002}')}.\n"
            ),
        },
        f"pins {ADR} 0002 rev 1, current is rev 2",
        id="an-adr-revved-with-one-citation-left-behind",
    ),
    pytest.param(
        {"docs/decisions/0001-dup.md": adr_text("0001")},
        "both carry number 0001",
        id="two-files-carrying-one-number-at-the-same-rev",
    ),
    pytest.param(
        {"docs/decisions/0001-dup.md": adr_text("0001", rev=2)},
        "both carry number 0001",
        id="two-files-carrying-one-number-at-different-revs",
    ),
    pytest.param(
        {f"docs/decisions/{FILE_0002}": adr_text("0002", title_number="0009")},
        "titles itself 0009, but its filename and every citation of it say 0002",
        id="an-adr-titling-itself-a-number-its-filename-does-not-carry",
    ),
    pytest.param(
        {f"docs/decisions/{FILE_0002}": adr_text("0002").replace("# 0002", "# 002")},
        "titles itself 002, but its filename and every citation of it say 0002",
        id="a-title-number-of-the-wrong-digit-count",
    ),
    pytest.param(
        {f"docs/decisions/{FILE_0002}": adr_text("0002", no_title=True)},
        "opens with no `# NNNN …` line",
        id="an-adr-with-no-title-line",
    ),
    pytest.param(
        {"docs/decisions/0003-MixedCase.md": adr_text("0003")},
        "is not named `NNNN-<lowercase-slug>.md`",
        id="an-entry-named-outside-nnnn-lowercase-slug-md",
    ),
    pytest.param(
        {"NOTES.md": Untracked("scratch\n")},
        "untracked, so the citation scan cannot read it",
        id="an-untracked-file-anywhere-in-the-tree",
    ),
    # A line break, optionally with a trailing separator or a blockquote marker opening the next line, sits between
    # the three letters and the number as readily as a space does, and is reported with the same malformed template,
    # on the line of the three letters.
    pytest.param(
        {"WRAP.md": f"A note citing {ADR}\n0017 here.\n"},
        ("WRAP.md:1:", f"'{ADR}\\n0017' is not a citation this can pin — write `{ADR} 0017 rev N`"),
        id="a-wrap-with-the-number-missing-from-the-adr-line",
    ),
    pytest.param(
        {"WRAP.md": f"A note citing {ADR}-\n0017 here.\n"},
        f"'{ADR}-\\n0017' is not a citation this can pin — write `{ADR} 0017 rev N`",
        id="a-wrap-with-a-trailing-hyphen",
    ),
    pytest.param(
        {"WRAP.md": f"A note citing {ADR}\n> 0017 here.\n"},
        f"'{ADR}\\n> 0017' is not a citation this can pin — write `{ADR} 0017 rev N`",
        id="a-wrap-with-a-blockquote-continuation",
    ),
    pytest.param(
        {"WRAP.md": f"A note citing {ADR}\n   0017 here.\n"},
        f"is not a citation this can pin — write `{ADR} 0017 rev N`",
        id="a-wrap-with-the-number-indented-on-the-next-line",
    ),
    # The same wrap pattern cannot tell a missing number from a four-digit year starting the next line; the README
    # states the same risk.
    pytest.param(
        {"WRAP.md": f"A note:\n{ADR}\n2026 was eventful.\n"},
        f"'{ADR}\\n2026' is not a citation this can pin — write `{ADR} 2026 rev N`",
        id="a-year-on-the-next-line-is-a-documented-false-positive",
    ),
    pytest.param(
        {"WRAP.md": f"{ADR}0001 is mentioned here.\n"},
        f"'{ADR}0001' is not a citation this can pin — write `{ADR} 0001 rev N`",
        id="adrnnnn-with-no-separator-is-malformed",
    ),
    # A wrap is malformed whether the number is missing or exists: 0001 is one of the valid repository's own
    # current ADRs, so this case tells joining the wrapped pair and judging it normally apart from reporting every
    # wrap malformed regardless of what follows. It is the latter.
    pytest.param(
        {"WRAP.md": f"A note citing {ADR}\n0001 rev 1 here.\n"},
        ("WRAP.md:1:", f"'{ADR}\\n0001' is not a citation this can pin — write `{ADR} 0001 rev N`"),
        id="a-wrap-whose-number-exists-is-still-malformed",
    ),
    # The revs stage blanks no fences: a citation of a missing number inside a fenced block, outside
    # docs/decisions/, is judged exactly like one in ordinary prose.
    pytest.param(
        {"FENCED.md": f"```\nSee {cite('0009', 1)} for context.\n```\n"},
        f"cites {ADR} 0009, which is not an {ADR}",
        id="a-fenced-citation-of-a-missing-number-still-fails",
    ),
    # The revs stage scans every tracked file, not only Markdown: a non-ADR, non-Markdown file holding a
    # missing-ADR citation is judged exactly like a Markdown one.
    pytest.param(
        {"docs/requirements/srs/SRS001.yml": f"rationale: cites {cite('0009', 1)}, which does not exist\n"},
        f"cites {ADR} 0009, which is not an {ADR}",
        id="a-missing-adr-citation-in-an-item-yaml-field-fails",
    ),
    pytest.param(
        {
            "docs/decisions/README.md": index(row("0002", 1, FILE_0002)),
            "CITATIONS.md": (
                f"Prose citation: {cite('0001', 1)}.\n\nLink: {link('0002', 1, f'docs/decisions/{FILE_0002}')}.\n"
            ),
        },
        f"{cite('0001', 1)} has no row in docs/decisions/README.md",
        id="an-adr-carrying-no-index-row-is-still-judged-for-citations",
    ),
    pytest.param(
        {"docs/decisions/README.md": index(row("0001", 1, FILE_0001), row("0002", "N/A", FILE_0002))},
        "has rev cell 'N/A', not a number",
        id="index-rev-cell-not-a-number",
    ),
    pytest.param(
        {"ghost-link.md": Link("does-not-exist.md")},
        "ghost-link.md:",
        id="a-tracked-dangling-symlink-fails-on-the-read",
    ),
]

REVS_PASSES = [
    pytest.param(adr_0002_at(2), id="an-adr-revved-with-everything-moved-with-it"),
    pytest.param(
        {
            f"docs/decisions/{FILE_0001}": adr_text("0001", rev=2),
            "docs/decisions/README.md": index(row("0001", 2, FILE_0001), row("0002", 1, FILE_0002)),
            "CITATIONS.md": (
                f"Prose citation: {cite('0001', 2)}.\n\n"
                f"Link citation: {link('0002', 1, f'docs/decisions/{FILE_0002}')}.\n"
            ),
            f"docs/decisions/{FILE_0002}": adr_text("0002", rev=1).replace(
                "first written (#1 ticket).", f"first written (#1 ticket), superseding {cite('0001', 1)}."
            ),
        },
        id="a-changelog-line-pinning-a-rev-that-is-not-current",
    ),
    pytest.param(
        {f"docs/decisions/{FILE_0002}": adr_text("0002").replace("— Decision", "- Decision")},
        id="a-title-spelled-with-a-hyphen-rather-than-an-em-dash",
    ),
    pytest.param(
        {f"docs/decisions/{FILE_0002}": adr_text("0002").replace("Decision", "Something else entirely")},
        id="a-title-whose-text-differs-from-its-index-rows-decision-cell",
    ),
    pytest.param(
        {f"docs/decisions/{FILE_0001}": adr_text("0001", blank_lead=True)},
        id="a-blank-line-before-the-title",
    ),
    pytest.param(
        {f"docs/decisions/{FILE_0001}": adr_text("0001", bom=True)},
        id="a-utf-8-bom-before-the-title",
    ),
    pytest.param({"NOTES.md": "scratch\n"}, id="an-untracked-file-once-tracked"),
    pytest.param(
        {"LINKS.md": '[ref]: docs/guide.md\n\nSee <a href="docs/other.md">the other guide</a>.\n'},
        id="a-reference-style-link-and-a-raw-a-href-to-non-adr-files",
    ),
    # The wrap pattern's tail matches a line ending in the three letters, but the next line opens with prose, not a
    # digit, so nothing is reported; nothing else on either line forms a citation on its own.
    pytest.param(
        {"WRAP.md": f"A note citing {ADR}\nsomething else entirely, no numbers at all.\n"},
        id="a-line-ending-in-adr-followed-by-prose-passes",
    ),
    # The word boundary: a word character right before the three letters opens no citation, and a fifth digit right
    # after the four the number admits closes none, so neither is a citation.
    pytest.param(
        {"WORDBOUNDARY.md": f"X{ADR} 0002 is just a word. {ADR} 00021 is also not a citation.\n"},
        id="word-boundary-both-forms-pass",
    ),
]


class TestRevsStage(Fixture):
    """Every citation of an ADR pins its current rev, judged by `check_adr_revs`."""

    @pytest.mark.parametrize(("files", "needles"), REVS_FAILS)
    def test_a_citation_or_head_that_cannot_be_pinned_fails_the_revs_stage(
        self, files: Files, needles: str | tuple[str, ...]
    ) -> None:
        """Each way a citation, a head or an entry of the directory can be wrong is reported by the revs stage.

        Args:
            files: The seed.
            needles: The text the findings must contain.
        """
        self.seed(files)

        run = self.repo.launch("adrs")

        assert_fails_at(run, "check_adr_revs", needles)

    @pytest.mark.parametrize("files", REVS_PASSES)
    def test_a_form_the_revs_stage_accepts_passes(self, files: Files) -> None:
        """A tree whose citations and heads are in order passes, whichever way each is spelled.

        Args:
            files: The seed.
        """
        self.seed(files)

        run = self.repo.launch("adrs")

        assert run.verdict == "passed", f"expected the verdict passed, got {run.verdict}; stderr:\n{run.stderr}"
        assert REVS_PASSED in run.output, f"the revs stage did not pass; stdout:\n{run.output}"
        assert_no_traceback(run)

    def test_a_tracked_binary_file_is_reported_as_not_scanned(self) -> None:
        """A tracked binary file is named on stderr as not scanned, and does not fail the run alone."""
        self.seed({"binary.md": b"\xff\xfe\x00\x01"})

        run = self.repo.launch("adrs")

        assert run.verdict == "passed", f"expected the verdict passed, got {run.verdict}; stderr:\n{run.stderr}"
        assert "not scanned, not decodable as text: binary.md" in run.stderr, (
            f"the undecodable file was not named; stderr:\n{run.stderr}"
        )

    def test_a_changelog_entry_pinning_a_stale_rev_is_exempt_from_currency(self) -> None:
        """The exemption drops staleness, not form: the pin still has to be canonical and still has to carry a rev."""
        self.seed(
            {
                f"docs/decisions/{FILE_0002}": adr_text("0002", rev=2)
                + f"\n  a continuation pinning the superseded {cite('0001', 1)}\n"
            }
        )

        run = self.repo.launch("adrs")

        assert run.verdict == "failed", f"the rev-2 move is incomplete on its own; got {run.verdict}"
        assert f"pins {cite('0001')}" not in run.stderr, (
            f"a changelog pin of the un-revved ADR was flagged as stale; stderr:\n{run.stderr}"
        )

    def test_a_citation_of_a_colliding_number_is_left_unjudged(self) -> None:
        """The run fails on the collision itself, not on a manufactured rev disagreement."""
        self.seed(
            {"docs/decisions/0001-dup.md": adr_text("0001"), "CITATIONS.md": f"Prose citation: {cite('0001', 1)}.\n"}
        )

        run = self.repo.launch("adrs")

        assert run.verdict == "failed", f"expected the verdict failed, got {run.verdict}"
        assert "both carry number 0001" in run.stderr, f"the collision was not reported; stderr:\n{run.stderr}"
        assert f"pins {cite('0001')}" not in run.stderr, (
            f"a citation of a colliding number was judged; stderr:\n{run.stderr}"
        )


# check_adr_release
RELEASE_PASSES = [
    pytest.param({}, adr_0002_at(2), 2, id="an-adr-one-rev-past-its-release"),
    pytest.param({}, with_adr("0003", "0003-gamma.md"), 2, id="a-new-adr-at-rev-1"),
    pytest.param(NO_DECISIONS, {}, 0, id="a-default-branch-with-no-decisions-directory"),
    pytest.param(
        {"docs/decisions/NOTES.md": "**Rev:** 9\n"},
        adr_0002_at(2),
        2,
        id="a-default-branch-file-not-named-like-an-adr-is-not-read",
    ),
]

RELEASE_FAILS = [
    pytest.param(
        {},
        with_adr("0003", "0003-gamma.md", rev=2),
        unreleased("docs/decisions/0003-gamma.md", 2),
        id="a-new-adr-at-rev-2",
    ),
    pytest.param(
        {},
        adr_0002_at(3),
        too_far(f"docs/decisions/{FILE_0002}", 3, 1),
        id="an-adr-two-revs-past-its-release",
    ),
    pytest.param(
        {f"docs/decisions/{FILE_0002}": adr_text("0002", no_rev_line=True)},
        adr_0002_at(2),
        unreleased(f"docs/decisions/{FILE_0002}", 2),
        id="a-default-branch-adr-with-no-head-rev-counts-as-no-rev",
    ),
    pytest.param(
        {f"docs/decisions/{FILE_0002}": adr_text("0002") + "\n**Rev:** 1\n"},
        adr_0002_at(2),
        unreleased(f"docs/decisions/{FILE_0002}", 2),
        id="a-default-branch-adr-with-two-head-revs-counts-as-no-rev",
    ),
    pytest.param(
        {f"docs/decisions/{FILE_0002}": None, f"docs/decisions/{FILE_0002}/inner.txt": "x\n"},
        adr_0002_at(2),
        unreleased(f"docs/decisions/{FILE_0002}", 2),
        id="a-default-branch-directory-named-like-an-adr-counts-as-no-rev",
    ),
    pytest.param(
        {"docs/decisions/0002-dup.md": adr_text("0002")},
        adr_0002_at(2),
        unreleased(f"docs/decisions/{FILE_0002}", 2),
        id="two-default-branch-files-carrying-one-number-count-as-no-rev",
    ),
]

# Each working-tree ADR here is one the revs stage reports and the release stage leaves unjudged: judged alone, it
# would fail the release stage (rev 3 against a default branch at rev 1, or rev 3 against a default branch with no
# 0003).
RELEASE_SILENT = [
    pytest.param(
        {f"docs/decisions/{FILE_0001}": adr_text("0001", no_rev_line=True)},
        "declares 0 `**Rev:** N` lines, expected 1",
        id="a-working-tree-adr-with-no-head-rev-is-left-to-the-revs-stage",
    ),
    pytest.param(
        {"docs/decisions/0001-dup.md": adr_text("0001", rev=3)},
        "both carry number 0001",
        id="two-working-tree-files-carrying-one-number-are-left-to-the-revs-stage",
    ),
    pytest.param(
        {
            "docs/decisions/0003-a.md": adr_text("0003", no_rev_line=True),
            "docs/decisions/0003-b.md": adr_text("0003", rev=3),
        },
        "0003-a.md declares 0",
        id="two-working-tree-files-carrying-one-number-one-without-a-rev-are-left-to-the-revs-stage",
    ),
]


class TestReleaseStage(Fixture):
    """No ADR is more than one rev past the rev its number has on the default branch, judged by `check_adr_release`."""

    @pytest.mark.parametrize(("default", "files", "count"), RELEASE_PASSES)
    def test_an_adr_at_most_one_rev_past_its_release_passes(self, default: Files, files: Files, count: int) -> None:
        """The success line counts the default branch's ADR files, and no ADR is too far ahead.

        Args:
            default: What the default branch differs from the valid repository in.
            files: The seed.
            count: The number of ADR files the default branch holds.
        """
        self.default_branch_carries(default)
        self.seed(files)

        run = self.repo.launch("adrs")

        assert_passes_reading(run, count)

    @pytest.mark.parametrize(("default", "files", "problem"), RELEASE_FAILS)
    def test_an_adr_too_far_past_its_release_fails_the_release_stage(
        self, default: Files, files: Files, problem: str
    ) -> None:
        """An ADR more than one rev ahead, or with no rev readable on the default branch, is the one finding.

        Args:
            default: What the default branch differs from the valid repository in.
            files: The seed.
            problem: The indented finding line the release stage must print.
        """
        self.default_branch_carries(default)
        self.seed(files)

        run = self.repo.launch("adrs")

        assert_release_fails(run, problem)

    @pytest.mark.parametrize(("files", "revs_problem"), RELEASE_SILENT)
    def test_an_adr_the_revs_stage_reports_is_left_unjudged_by_the_release_stage(
        self, files: Files, revs_problem: str
    ) -> None:
        """The release stage does not judge a working-tree ADR whose head the revs stage cannot read.

        Args:
            files: The seed.
            revs_problem: The problem the revs stage must report.
        """
        self.seed(files)

        run = self.repo.launch("adrs")

        assert_revs_fails_and_release_is_silent(run, revs_problem)

    def test_the_default_branch_is_the_remotes_head_not_main_and_not_the_branchs_upstream(self) -> None:
        """The remote's default branch is `trunk` (rev 1), and `main` is gone from it.

        The checked-out branch's upstream is another remote branch holding rev 2, and the tree is at rev 3. Judged
        against the upstream the tree is one rev past its release and passes; judged against the default branch it
        is two past.
        """
        origin = str(self.tmp_path / "origin.git")
        self.repo.run("git", "push", "-q", "origin", "main:trunk")
        self.repo.run("git", "--git-dir", origin, "symbolic-ref", "HEAD", "refs/heads/trunk")
        self.repo.run("git", "push", "-q", "origin", "--delete", "main")
        self.repo.run("git", "switch", "-q", "-c", "integration")
        self.seed(adr_0002_at(2))
        self.repo.run("git", "commit", "-q", "-m", "integration")
        self.repo.run("git", "push", "-q", "-u", "origin", "integration")
        self.repo.run("git", "switch", "-q", "-c", "feature")
        self.repo.run("git", "branch", "-q", "-u", "origin/integration")
        self.seed(adr_0002_at(3))
        self.repo.run("git", "commit", "-q", "-m", "feature")
        upstream = self.repo.run("git", "rev-parse", "--abbrev-ref", "@{upstream}").strip()
        assert upstream == "origin/integration", "the fixture's upstream must be a branch other than the default branch"

        run = self.repo.launch("adrs")

        assert_release_fails(run, too_far(f"docs/decisions/{FILE_0002}", 3, 1))

    def test_the_success_line_counts_the_default_branchs_adrs_not_the_trees(self) -> None:
        """The default branch carries three ADRs; the tree carries a fourth, new at rev 1."""
        three = with_adr("0003", "0003-gamma.md")
        four: Files = {
            "docs/decisions/0003-gamma.md": adr_text("0003"),
            "docs/decisions/0004-delta.md": adr_text("0004"),
            "docs/decisions/README.md": index(
                row("0001", 1, FILE_0001),
                row("0002", 1, FILE_0002),
                row("0003", 1, "0003-gamma.md"),
                row("0004", 1, "0004-delta.md"),
            ),
        }
        self.default_branch_carries(three)
        self.seed(four)

        run = self.repo.launch("adrs")

        assert_passes_reading(run, 3)

    def test_a_full_clone_keeps_its_history(self) -> None:
        """The check's fetch neither shallows a full clone nor changes its history."""
        self.repo.commit()
        self.repo.commit()
        clone = self.clone_of_origin("main")
        before = clone.run("git", "rev-list", "--count", "HEAD").strip()
        assert before == "3", f"the fixture clone should hold 3 commits, got {before}"
        assert clone.run("git", "rev-parse", "--is-shallow-repository").strip() == "false", (
            "the fixture clone must start full"
        )

        run = clone.launch("adrs")

        assert_passes_reading(run, 2)
        assert clone.run("git", "rev-parse", "--is-shallow-repository").strip() == "false", (
            "the check must not shallow a full clone"
        )
        assert clone.run("git", "rev-list", "--count", "HEAD").strip() == before, (
            "the check must not change the clone's history"
        )
        assert clone.run("git", "rev-list", "--count", "FETCH_HEAD").strip() == before, (
            "a full clone's fetch must keep full history"
        )

    def test_a_depth_five_clone_ahead_of_the_default_branch_keeps_its_history(self) -> None:
        """The check's fetch neither cuts nor deepens a shallow clone that sits ahead of the default branch."""
        for _ in range(9):
            self.repo.commit()
        self.repo.run("git", "switch", "-q", "-c", "feature")
        for number in range(3):
            self.repo.run("git", "commit", "-q", "--allow-empty", "-m", f"ahead {number}")
        self.repo.run("git", "push", "-q", "origin", "feature")
        clone = self.clone_of_origin("feature", "--depth", "5")
        count_before = clone.run("git", "rev-list", "--count", "HEAD").strip()
        shallow_before = (clone.root / ".git" / "shallow").read_text(encoding="utf-8")
        assert count_before == "5", f"the fixture clone should hold 5 commits, got {count_before}"
        assert clone.run("git", "rev-parse", "--abbrev-ref", "HEAD").strip() == "feature", (
            "the fixture clone must sit on the branch"
        )

        run = clone.launch("adrs")

        assert_no_traceback(run)
        assert run.verdict == "passed", f"the check must run to a verdict on the clone; stderr:\n{run.stderr}"
        assert clone.run("git", "rev-list", "--count", "HEAD").strip() == count_before, (
            "the check must not cut or deepen the clone's history"
        )
        assert (clone.root / ".git" / "shallow").read_text(encoding="utf-8") == shallow_before, (
            "the check must not change the shallow boundary"
        )

    def clone_of_origin(self, branch: str, *fetch_flags: str) -> FixtureRepo:
        """Make a second repository holding what `git clone` of `origin` would: one branch, at its depth.

        Args:
            branch: The branch to fetch and check out.
            *fetch_flags: Further flags to `git fetch`, such as a depth.

        Returns:
            The repository, with `origin` at the fixture's own.
        """
        clone = FixtureRepo(self.tmp_path / "clone" / "repo")
        clone.run("git", "remote", "add", "origin", f"file://{self.tmp_path / 'origin.git'}")
        clone.run("git", "fetch", "-q", *fetch_flags, "origin", branch)
        clone.run("git", "checkout", "-q", "-B", branch, "FETCH_HEAD")
        return clone


class TestRun(Fixture):
    """The three stages as one check: every stage every run, and what a run that cannot read git does."""

    def test_the_valid_repository_passes(self) -> None:
        """The valid repository passes every stage, the index and the template skipped by name.

        The default branch is read: its count is at least one.
        """
        run = self.repo.launch("adrs")

        assert_passes(run)
        assert re.search(r"^[1-9][0-9]* ADR\(s\) read from the default branch;", run.output, re.MULTILINE), (
            f"the success line must count at least one ADR on the default branch; stdout:\n{run.output}"
        )

    def test_independent_failures_in_two_stages_are_both_reported_in_one_run(self) -> None:
        """A defect local to each stage surfaces in the one run, neither masking the other.

        An index row naming no file fails the index stage, and an unrelated citation elsewhere pinning no rev fails
        the revs stage.
        """
        self.seed(
            {
                "docs/decisions/README.md": index(
                    row("0001", 1, FILE_0001), row("0002", 1, FILE_0002), row("0003", 1, "0003-ghost.md")
                ),
                "STALE.md": f"Unrelated citation: {cite('0001')}.\n",
            }
        )

        run = self.repo.launch("adrs")

        assert run.verdict == "failed", f"expected the verdict failed, got {run.verdict}"
        for stage in STAGES:
            assert stage_header(stage) in run.output, f"the header of {stage} is missing; stdout:\n{run.output}"
        assert INDEX_PASSED not in run.output, f"the index stage passed; stdout:\n{run.output}"
        assert REVS_PASSED not in run.output, f"the revs stage passed; stdout:\n{run.output}"
        assert "docs/decisions/README.md row 0003 names no ADR file" in run.stderr, (
            f"the index stage's finding is missing; stderr:\n{run.stderr}"
        )
        assert f"cites {ADR} 0001 without a rev" in run.stderr, (
            f"the revs stage's finding is missing; stderr:\n{run.stderr}"
        )
        assert_no_traceback(run)

    def test_outside_a_repository_is_not_judged(self) -> None:
        """No stage is isolated from a crash: git finds no repository to list, and the exception propagates."""
        shutil.rmtree(self.repo.root / ".git")
        assert not (self.repo.root / ".git").exists(), "the fixture must hold no repository"

        run = self.repo.launch("adrs", GIT_CEILING_DIRECTORIES=str(self.tmp_path))

        assert run.verdict == "not judged (exit 1)", f"expected a crash, got {run.verdict}; stderr:\n{run.stderr}"
        assert "CalledProcessError" in run.stderr, f"the traceback must name the failed git call; stderr:\n{run.stderr}"
        assert stage_header("check_adr_release") not in run.output, (
            f"the release stage started after the crash; stdout:\n{run.output}"
        )

    @pytest.mark.parametrize(
        "citations",
        [
            pytest.param(f"Prose citation: {cite('0001', 1)}.\n", id="missing-decisions-folder-with-a-citation"),
            pytest.param("No citations here.\n", id="missing-decisions-folder-with-no-citation"),
        ],
    )
    def test_no_tracked_file_under_decisions_is_nothing_to_judge(self, citations: str) -> None:
        """With no tracked file under docs/decisions/, there is nothing to judge, whatever the citations say.

        Args:
            citations: The text of the root citations file.
        """
        self.seed({**NO_DECISIONS, "CITATIONS.md": citations})
        assert not (self.repo.root / "docs/decisions").exists(), "the fixture must hold no decisions directory"

        run = self.repo.launch("adrs")

        assert run.verdict == "nothing to judge", f"expected nothing to judge, got {run.verdict}; stderr:\n{run.stderr}"

    def test_an_untracked_file_under_decisions_is_nothing_to_judge(self) -> None:
        """The trigger reads tracked files, not the disk.

        A decisions directory holding only an untracked file is nothing to judge, though the citations beside it
        would fail were the check to judge them.
        """
        self.seed({**NO_DECISIONS, "docs/decisions/0003-untracked.md": Untracked(adr_text("0003"))})
        assert (self.repo.root / "docs/decisions/0003-untracked.md").exists(), "the untracked file must be on disk"

        run = self.repo.launch("adrs")

        assert run.verdict == "nothing to judge", f"expected nothing to judge, got {run.verdict}; stderr:\n{run.stderr}"

    def test_decisions_folder_present_with_no_readme_still_crashes(self) -> None:
        """A decisions directory that holds tracked files but no README is not the missing-folder case.

        Unchanged: the index stage's read of the README raises, uncaught.
        """
        self.seed({"docs/decisions/README.md": None})
        assert not (self.repo.root / "docs/decisions/README.md").exists(), "the README must be gone"

        run = self.repo.launch("adrs")

        assert_crashed_after(run, "check_adr_index", "FileNotFoundError")

    def test_decisions_folder_with_only_a_readme_leaves_citations_unjudged(self) -> None:
        """A decisions directory holding only its own README is not the missing-folder case either.

        The zero-count and 'no ADR declared a rev' guards fire, and a real citation present in the tree is left
        unjudged.
        """
        self.seed(
            {
                **NO_DECISIONS,
                "docs/decisions/README.md": index(),
                "CITATIONS.md": f"Prose citation: {cite('0001', 1)}.\n",
            }
        )

        run = self.repo.launch("adrs")

        assert run.verdict == "failed", f"expected the verdict failed, got {run.verdict}"
        assert INDEX_PASSED in run.output, f"the index stage did not pass; stdout:\n{run.output}"
        assert "0 ADR(s), contiguous from 0001." in run.output, (
            f"the index stage's count is missing; stdout:\n{run.output}"
        )
        assert "no ADR declared a rev — the head format or this parser is wrong" in run.stderr, (
            f"the zero-count guard did not fire; stderr:\n{run.stderr}"
        )
        assert f"cites {ADR} 0001, which is not an {ADR}" not in run.stderr, (
            f"the citation was judged against zero ADRs; stderr:\n{run.stderr}"
        )

    def test_an_origin_that_is_missing_fails_the_run_closed(self) -> None:
        """No `origin` remote: the stages before the release verdict have run, and the release stage never passes."""
        self.repo.run("git", "remote", "remove", "origin")

        run = self.repo.launch("adrs", LC_ALL="C")

        self.assert_failed_closed_before_the_release_verdict(run)
        assert "'origin' does not appear to be a git repository" in run.stderr, (
            f"git's own reason must reach stderr; stderr:\n{run.stderr}"
        )

    def test_an_origin_that_cannot_be_fetched_fails_the_run_closed(self) -> None:
        """An `origin` naming no repository: git's reason reaches stderr and the release stage never passes."""
        self.repo.run("git", "remote", "set-url", "origin", f"file://{self.tmp_path / 'no-such.git'}")

        run = self.repo.launch("adrs", LC_ALL="C")

        self.assert_failed_closed_before_the_release_verdict(run)
        assert "does not appear to be a git repository" in run.stderr, (
            f"git's own reason must reach stderr; stderr:\n{run.stderr}"
        )
        assert "no-such.git" in run.stderr, f"the unreachable URL must be named in stderr; stderr:\n{run.stderr}"

    def assert_failed_closed_before_the_release_verdict(self, run: Run) -> None:
        """Assert a run that cannot read the default branch crashed after the revs stage and passed nothing unread.

        Args:
            run: The launched check.
        """
        assert run.verdict == "not judged (exit 1)", (
            f"a run that cannot read the default branch must not judge: {run.verdict}"
        )
        for stage in STAGES:
            assert stage_header(stage) in run.output, f"the header of {stage} is missing; stdout:\n{run.output}"
        assert INDEX_PASSED in run.output, f"the index stage's verdict is missing; stdout:\n{run.output}"
        assert REVS_PASSED in run.output, f"the revs stage's verdict is missing; stdout:\n{run.output}"
        assert RELEASE_PASSED not in run.output, f"the release stage passed unread; stdout:\n{run.output}"
        assert run.output.index(stage_header("check_adr_revs")) < run.output.index(stage_header("check_adr_release")), (
            f"the revs stage must print before the release stage starts; stdout:\n{run.output}"
        )
        assert "CalledProcessError" in run.stderr, f"the failure must surface as a traceback; stderr:\n{run.stderr}"
