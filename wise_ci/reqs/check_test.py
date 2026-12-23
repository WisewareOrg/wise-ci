"""Specifies `reqs`: the stages it runs in a fixed order, each judged on every run, and what each one finds.

The stages are `check_skip_marker`, `check_unreviewed`, `check_suspect_links`, `doorstop`, `check_method_consistency`,
`check_text_citations`, `check_headers`, `check_citations` and `report_proposed`. A `reqs: <stage>` header precedes each
stage's own output, and a stage whose precondition failed prints `not judged — <reason>` instead of running. The check
reads the fixed `docs/requirements/` and has nothing to judge when no file under it is tracked.

Each case starts from its own copy of the valid repository, built once per worker (`conftest.py`), seeds one defect or
variant over it, and launches the check as the runner does.
"""

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import pytest
import yaml

from wise_ci._testing import requirements_tree
from wise_ci._testing.repo import FixtureRepo, Run, Untracked
from wise_ci.reqs.fixtures import REQUIREMENTS, SKIP_MARKER

CHECK = "reqs"
PASSED = "passed"
FAILED = "failed"
NOTHING_TO_JUDGE = "nothing to judge"

STAGES = (
    "check_skip_marker",
    "check_unreviewed",
    "check_suspect_links",
    "doorstop",
    "check_method_consistency",
    "check_text_citations",
    "check_headers",
    "check_citations",
    "report_proposed",
)

# No output may point at a document only the WiseKiosk repository has.
NO_WISEKIOSK_DOC = ("docs/requirements/README.md", "ADR", "check-arch-trace", "check-citations")

SYS1 = f"{REQUIREMENTS}/sys/SYS001.yml"
SRS1 = f"{REQUIREMENTS}/srs/SRS001.yml"
TST1 = f"{REQUIREMENTS}/tst/TST001.yml"

# Every stage but `doorstop` prints exactly one of these on an outright pass, with no variable text before the point
# checked here. Its absence ties a failure to the named stage rather than to stray matching text elsewhere in the
# output. `doorstop` carries the same progress chatter on its own stdout whether it passes or fails, so it is tied by
# the `ERROR:` prefix its own failures carry instead; `report_proposed` never fails.
PASS_MARKER = {
    "check_skip_marker": "`.claude/.doorstop.skip-all` is present.",
    "check_unreviewed": "Every item and every link carries a review fingerprint.",
    "check_suspect_links": "Every inactive item's links resolve and match the parents they were reviewed against.",
    "check_method_consistency": "carry a verification-justification; methods are consistent across",
    "check_text_citations": "No item's `text` cites another item.",
    "check_headers": "Every header is non-empty, within the permitted set, and prefix-free (",
    "check_citations": "Every citation resolves, and every requirement citation carries its item's header.",
}

# The two reasons a precondition leaves a later stage un-run, each printed on stdout right after that stage's header.
CHECK_UNREVIEWED_FAILED = "check_unreviewed failed"
TREE_DID_NOT_LOAD = "the requirements tree did not load"

MISSING_DOCUMENT = "holds no document — missing, renamed, or deleted."
EMPTY_DOCUMENT = "yielded no item — this check read none of it."
NO_FINGERPRINT = "carry no review fingerprint"
CITES_NO_ITEM = "names no item in the requirements tree"
UNTRACKED = "untracked, so this check cannot read it"
FENCE_NEVER_CLOSED = "notes.md  a code fence is never closed, so everything below it goes unread"
COMMENT_SPLITS_PARAGRAPH = "a comment opens this line, splitting the paragraph above it"
SKIP_MARKER_FIX = f"mkdir -p .claude && touch {SKIP_MARKER} && git add {SKIP_MARKER}"

STALE_YAML = (
    "openapi: 3.0.3\n"
    "info:\n"
    "  description: >-\n"
    "    Decomposed by SRS001<!-- Sample software\n"
    "    requirement renamed --> in the spec.\n"
)
STALE_JSON = '{\n  "description": "Decomposed by SYS001<!-- Old system need --> here"\n}\n'
VALID_YAML = (
    "openapi: 3.0.3\n"
    "info:\n"
    "  description: >-\n"
    "    Decomposed by SRS001<!-- Sample\n"
    "      software   requirement --> in the spec.\n"
)
VALID_JSON = '{\n  "description": "Decomposed by SYS001<!-- SAMPLE system need --> here"\n}\n'


class Edit(NamedTuple):
    """One change to an item file.

    Attributes:
        uid: The item's UID.
        fields: The fields to set, by key.
        delete: A key to delete instead of setting fields.
        rereview: Whether to re-review the item afterwards, as a change to a field its review fingerprint covers needs.
        clears: The children to clear after the review, so the tree stays valid up to the stage under test.
    """

    uid: str
    fields: dict[str, object] | None = None
    delete: str = ""
    rereview: bool = False
    clears: tuple[str, ...] = ()


class Fails(NamedTuple):
    """Edits over the valid tree, and the stage that must fail on them.

    Attributes:
        edits: The changes, in order.
        stage: The stage that must fail.
        needles: Text the output must contain.
    """

    edits: tuple[Edit, ...]
    stage: str
    needles: tuple[str, ...]


class Cites(NamedTuple):
    """Tracked files written over the valid tree, which `check_citations` must fail on.

    Attributes:
        files: Each file's path and text.
        needles: Text the output must contain.
        single: Whether the run reports exactly one finding line.
    """

    files: dict[str, str]
    needles: tuple[str, ...]
    single: bool = False


def item_path(uid: str) -> str:
    """Name the file of a UID of one of the three tiers.

    Args:
        uid: The item's UID.

    Returns:
        The file's path under the repository's root.
    """
    return f"{REQUIREMENTS}/{uid[:3].lower()}/{uid}.yml"


def header(stage: str) -> str:
    """Build a stage's header line.

    Args:
        stage: The stage's name.

    Returns:
        The text.
    """
    return f"{CHECK}: {stage}"


def not_judged(stage: str, reason: str) -> str:
    """Build the output of a stage that was not judged.

    Args:
        stage: The stage's name.
        reason: The reason the stage was not judged.

    Returns:
        The text.
    """
    return f"{header(stage)}\nnot judged — {reason}"


def combined(run: Run) -> str:
    """Join a run's two output streams.

    Args:
        run: The completed run.

    Returns:
        Standard output, then standard error.
    """
    return run.output + run.stderr


def assert_clean(run: Run) -> None:
    """Assert a run printed no traceback and pointed at no document only the WiseKiosk repository has.

    Args:
        run: The completed run.
    """
    text = combined(run)
    assert "Traceback" not in text, f"the run printed a traceback: {text!r}"
    for document in NO_WISEKIOSK_DOC:
        assert document not in text, f"the output points at {document}, which a consumer does not have: {text!r}"


def assert_all_headers(run: Run) -> None:
    """Assert every stage printed its header, whatever an earlier stage found.

    Args:
        run: The completed run.
    """
    for stage in STAGES:
        assert header(stage) in run.output, f"standard output has no header for {stage}: {run.output!r}"


def assert_passes(run: Run) -> None:
    """Assert a run passed every stage: each printed its header, and each stage with a pass line printed it.

    Args:
        run: The completed run.
    """
    assert run.verdict == PASSED, f"verdict was {run.verdict!r}, expected 'passed': {combined(run)!r}"
    for stage in STAGES:
        assert header(stage) in combined(run), f"the output has no header for {stage}: {combined(run)!r}"
    for stage, marker in PASS_MARKER.items():
        assert marker in run.output, f"{stage} printed no pass line {marker!r}: {run.output!r}"
    assert_clean(run)


def assert_fails_at(run: Run, stage: str, *needles: str) -> None:
    """Assert a run failed at one stage, and that the stage was judged and did not pass.

    Args:
        run: The completed run.
        stage: The stage that must fail.
        *needles: Text the output must contain.
    """
    assert run.verdict == FAILED, f"verdict was {run.verdict!r}, expected 'failed': {combined(run)!r}"
    assert_all_headers(run)
    if stage == "doorstop":
        assert "ERROR:" in run.stderr, f"standard error carries no doorstop error: {run.stderr!r}"
    else:
        assert PASS_MARKER[stage] not in run.output, f"{stage} printed its pass line: {run.output!r}"
    for reason in (CHECK_UNREVIEWED_FAILED, TREE_DID_NOT_LOAD):
        assert not_judged(stage, reason) not in run.output, f"{stage} was not judged ({reason}): {run.output!r}"
    for needle in needles:
        assert needle in combined(run), f"the output does not contain {needle!r}: {combined(run)!r}"
    assert_clean(run)


def assert_fails_ungated(run: Run, stage: str, *needles: str) -> None:
    """Assert a run failed at one stage and left no stage un-run.

    Args:
        run: The completed run.
        stage: The stage that must fail.
        *needles: Text the output must contain.
    """
    assert_fails_at(run, stage, *needles)
    assert_not_judged_count(run, 0)


def assert_single_finding(run: Run, *needles: str) -> None:
    """Assert a run failed at `check_citations` with exactly one finding, which holds every needle.

    Each finding prints as one indented line, so a second, unwanted report adds a second such line.

    Args:
        run: The completed run.
        *needles: Text the one finding must contain.
    """
    assert_fails_at(run, "check_citations", *needles)
    assert run.stderr.count("\n  ") == 1, f"standard error holds more than one finding: {run.stderr!r}"


def assert_not_judged_count(run: Run, expected: int) -> None:
    """Assert how many stages printed `not judged`.

    Args:
        run: The completed run.
        expected: The number of stages left un-run.
    """
    count = combined(run).count("not judged")
    assert count == expected, f"{count} stages were not judged, expected {expected}: {combined(run)!r}"


class Defect(NamedTuple):
    """A change to the valid tree, and the finding a stage must print for it.

    Attributes:
        seed: Makes the change.
        needle: Text the output must contain.
    """

    seed: Callable[[FixtureRepo], None]
    needle: str


def remove_silo(repo: FixtureRepo) -> None:
    """Remove the `sys` silo from disk.

    Args:
        repo: The repository to change.
    """
    shutil.rmtree(repo.root / REQUIREMENTS / "sys")
    assert not (repo.root / REQUIREMENTS / "sys").exists(), "the sys silo is still on disk"


def rename_silo(repo: FixtureRepo) -> None:
    """Rename the `sys` silo away.

    Args:
        repo: The repository to change.
    """
    (repo.root / REQUIREMENTS / "sys").rename(repo.root / REQUIREMENTS / "system")
    assert (repo.root / REQUIREMENTS / "system/.doorstop.yml").exists(), "the renamed silo is not on disk"


def remove_every_silo(repo: FixtureRepo) -> None:
    """Remove all three required silos from disk.

    Args:
        repo: The repository to change.
    """
    for silo in ("sys", "srs", "tst"):
        shutil.rmtree(repo.root / REQUIREMENTS / silo)
    assert not any((repo.root / REQUIREMENTS / silo).exists() for silo in ("sys", "srs", "tst")), "a silo remains"


def empty_silo(repo: FixtureRepo) -> None:
    """Remove the only item of the `sys` silo.

    Args:
        repo: The repository to change.
    """
    (repo.root / SYS1).unlink()
    assert not (repo.root / SYS1).exists(), "SYS001 is still on disk"


def add_empty_nested_document(repo: FixtureRepo) -> None:
    """Add a document holding no items below the `sys` silo.

    Args:
        repo: The repository to change.
    """
    requirements_tree.add_document(repo, f"{REQUIREMENTS}/sys/nested", "NST", parent="SYS")


def add_empty_namesake(repo: FixtureRepo) -> None:
    """Add an empty document beside a reviewed one of the same directory name.

    Args:
        repo: The repository to change.
    """
    requirements_tree.add_document(repo, f"{REQUIREMENTS}/sys/extra", "SX1", parent="SYS")
    requirements_tree.add_reviewed_item(
        repo,
        f"{REQUIREMENTS}/sys/extra",
        "SX1",
        header="Reviewed sibling of an empty namesake",
        text="Reviewed, so this document itself is not the failure.",
        verification_justification="Exists only to be reviewed.",
    )
    empty = requirements_tree.add_document(repo, f"{REQUIREMENTS}/srs/extra", "SX2", parent="SRS")
    assert [p.name for p in empty.glob("*.yml")] == [".doorstop.yml"], "the namesake holds an item"


def remove_marker(repo: FixtureRepo) -> None:
    """Remove the skip marker.

    Args:
        repo: The repository to change.
    """
    (repo.root / SKIP_MARKER).unlink()


def make_marker_a_directory(repo: FixtureRepo) -> None:
    """Replace the skip marker with a directory.

    Args:
        repo: The repository to change.
    """
    (repo.root / SKIP_MARKER).unlink()
    (repo.root / SKIP_MARKER).mkdir()


def remove_claude_directory(repo: FixtureRepo) -> None:
    """Remove `.claude/`, and with it the marker.

    Args:
        repo: The repository to change.
    """
    shutil.rmtree(repo.root / ".claude")


class ReqsFixture:
    """A copy of the valid repository, and the helpers that seed it; the base of every class below."""

    @pytest.fixture(autouse=True)
    def setup(self, baseline: FixtureRepo, tmp_path: Path) -> None:
        """Copy the valid repository, so this case shares nothing with another.

        Args:
            baseline: The session's valid repository.
            tmp_path: The case's temporary directory.
        """
        self.repo = baseline.copy(tmp_path)

    def load(self, path: str) -> dict:
        """Read an item file's fields.

        Args:
            path: The item's path under the root.

        Returns:
            The parsed fields.
        """
        return yaml.safe_load((self.repo.root / path).read_text())

    def save(self, path: str, data: dict) -> None:
        """Write an item's fields to its file.

        Args:
            path: The item's path under the root.
            data: The item's fields.
        """
        self.repo.write(path, yaml.safe_dump(data, sort_keys=False))

    def set_fields(self, path: str, fields: dict[str, object]) -> None:
        """Set fields in an item file, confirming each landed.

        Args:
            path: The item's path under the root.
            fields: The fields to set, by key.
        """
        data = self.load(path)
        data.update(fields)
        self.save(path, data)
        landed = self.load(path)
        for key, value in fields.items():
            assert landed[key] == value, f"{path}: {key} reads {landed[key]!r} after setting {value!r}"

    def delete_key(self, path: str, key: str) -> None:
        """Delete a key from an item file, confirming it went.

        Args:
            path: The item's path under the root.
            key: The field's key.
        """
        data = self.load(path)
        del data[key]
        self.save(path, data)
        assert key not in self.load(path), f"{path}: {key} is still present after deleting it"

    def review(self, uid: str) -> None:
        """Run `doorstop review` on an item.

        Args:
            uid: The item's UID.
        """
        self.repo.run(requirements_tree.DOORSTOP, "review", uid)

    def clear(self, uid: str) -> None:
        """Run `doorstop clear` on an item.

        Args:
            uid: The item's UID.
        """
        self.repo.run(requirements_tree.DOORSTOP, "clear", uid)

    def apply(self, edit: Edit) -> None:
        """Make one change to an item file, re-reviewing it when the change needs it.

        Doorstop stamps `reviewed:` for any field its fingerprint covers that it has no stamp for, and an unstamped
        change is what the `doorstop` stage itself catches first, so a change to such a field is re-reviewed and the
        item's children are cleared.

        Args:
            edit: The change.
        """
        path = item_path(edit.uid)
        before = self.load(path)["reviewed"]
        if edit.delete:
            self.delete_key(path, edit.delete)
        else:
            self.set_fields(path, edit.fields or {})
        if edit.rereview:
            self.review(edit.uid)
            for child in edit.clears:
                self.clear(child)
            assert self.load(path)["reviewed"] != before, f"{edit.uid}: re-reviewing left its stamp unchanged"

    def apply_all(self, edits: tuple[Edit, ...]) -> None:
        """Make each change in order.

        Args:
            edits: The changes.
        """
        for edit in edits:
            self.apply(edit)

    def write_unreviewed_item(
        self, directory: str, stem: str, header_text: str, text: str, suffix: str = ".yml", active: bool = True
    ) -> str:
        """Write an item file directly, bypassing `doorstop`, carrying no review fingerprint.

        It is safe only where the stage under test runs before Doorstop itself reads the tree.

        Args:
            directory: The document's path under the root.
            stem: The item's file stem.
            header_text: The item's header.
            text: The item's text.
            suffix: The item's file suffix.
            active: The item's `active`.

        Returns:
            The item file's path under the root.
        """
        path = f"{directory}/{stem}{suffix}"
        self.save(
            path,
            {
                "active": active,
                "derived": False,
                "header": header_text,
                "level": 1.0,
                "links": [],
                "normative": True,
                "rationale": "",
                "ref": "",
                "reviewed": None,
                "status": "accepted",
                "text": text,
                "verification-justification": "irrelevant to this stage",
                "verification-method": "test",
            },
        )
        assert self.load(path)["reviewed"] is None, f"{path} carries a review fingerprint"
        return path

    def item_bytes(self) -> dict[str, bytes]:
        """Read the bytes of the three item files.

        Returns:
            Each file's bytes, keyed by its path under the root.
        """
        return {path: (self.repo.root / path).read_bytes() for path in (SYS1, SRS1, TST1)}

    def add_worktree(self, relpath: str) -> None:
        """Add a detached worktree, which holds a second copy of the requirements tree.

        Args:
            relpath: The worktree's path under the root.
        """
        self.repo.run("git", "worktree", "add", "--detach", relpath)
        second = self.repo.root / relpath / f"{REQUIREMENTS}/sys/.doorstop.yml"
        assert second.is_file(), f"the worktree at {relpath} holds no second copy of the requirements tree"


class TestValid(ReqsFixture):
    """The valid repository, launched as it stands."""

    def test_valid_repository_passes_every_stage(self) -> None:
        """The valid repository passes, and every stage prints its header, in order, then its pass line."""
        run = self.repo.launch(CHECK)

        assert_passes(run)
        headers = [line for line in run.output.splitlines() if line.startswith(f"{CHECK}: ")]
        assert headers == [header(stage) for stage in STAGES], f"the stage headers were {headers!r}"

    def test_passing_tree_is_byte_identical_after_the_run(self) -> None:
        """A passing run leaves every item file byte-identical."""
        before = self.item_bytes()

        run = self.repo.launch(CHECK)

        assert_passes(run)
        assert self.item_bytes() == before, "the run changed an item file"


class TestNothingToJudge(ReqsFixture):
    """A repository with no tracked file under `docs/requirements/`."""

    def remove_tracked_requirements(self) -> None:
        """Remove every tracked file under `docs/requirements/` and commit, confirming git lists none."""
        self.repo.run("git", "rm", "-r", "-q", "-f", "--", REQUIREMENTS)
        self.repo.commit()
        assert self.repo.run("git", "ls-files", "--", REQUIREMENTS) == "", "git still lists a requirements file"

    @pytest.mark.parametrize(
        "untracked_note",
        [None, Untracked("An untracked note.\n")],
        ids=["nothing on disk", "only an untracked file under requirements"],
    )
    def test_no_tracked_requirements_file_is_nothing_to_judge(self, untracked_note: Untracked | None) -> None:
        """No tracked file under `docs/requirements/` is nothing to judge; the trigger reads tracked files, not disk.

        Args:
            untracked_note: An untracked file left under the requirements directory, or None for none.
        """
        self.remove_tracked_requirements()
        if untracked_note is None:
            assert not (self.repo.root / REQUIREMENTS).exists(), "the requirements directory is still on disk"
        else:
            self.repo.seed({f"{REQUIREMENTS}/notes.md": untracked_note})

        run = self.repo.launch(CHECK)

        assert run.verdict == NOTHING_TO_JUDGE, f"verdict was {run.verdict!r}, expected 'nothing to judge'"

    def test_no_git_working_copy_is_not_judged_and_runs_no_stage(self) -> None:
        """Without a working copy the tracked-file trigger's git call raises before any stage prints its header."""
        self.repo.leave_git()

        run = self.repo.launch(CHECK)

        assert run.verdict == "not judged (exit 1)", f"verdict was {run.verdict!r}, expected 'not judged (exit 1)'"
        assert "CalledProcessError" in run.stderr, f"the failure was not the git call raising: {run.stderr!r}"
        assert "'git', 'ls-files'" in run.stderr, f"the raised error does not name the git call: {run.stderr!r}"
        for stage in STAGES:
            assert header(stage) not in run.output, f"{stage} printed its header: {run.output!r}"


class TestEdits(ReqsFixture):
    """Changes to the valid tree's item files, each of which one stage must fail on.

    Attributes:
        FAILING: The edits a stage fails on.
        PASSING: The edits that break no rule.
    """

    FAILING = [
        pytest.param(
            Fails((Edit("SYS001", delete="reviewed"),), "check_unreviewed", (NO_FINGERPRINT, "SYS001")),
            id="cu-reviewed-deleted",
        ),
        pytest.param(
            Fails((Edit("SYS001", {"reviewed": True}),), "check_unreviewed", (NO_FINGERPRINT,)),
            id="cu-reviewed-true-bool",
        ),
        pytest.param(
            Fails((Edit("SYS001", {"reviewed": ""}),), "check_unreviewed", (NO_FINGERPRINT,)),
            id="cu-reviewed-empty-string",
        ),
        pytest.param(
            Fails((Edit("SRS001", delete="reviewed"),), "check_unreviewed", (NO_FINGERPRINT, "SRS001")),
            id="cu-link-stamp-copied-by-hand",
        ),
        # TST001 is deactivated first and never re-cleared: its stale link to SRS001 is the one thing under test.
        # SRS001 is re-reviewed so the only remaining defect is that staleness, not an unrelated unreviewed change.
        pytest.param(
            Fails(
                (
                    Edit("TST001", {"active": False}),
                    Edit("SRS001", {"text": "The software shall do a mutated thing.\n"}, rereview=True),
                ),
                "check_suspect_links",
                ("are suspect", "TST001", "SRS001"),
            ),
            id="csl-parent-mutated-stale",
        ),
        pytest.param(
            Fails(
                (Edit("SYS001", {"verification-justification": ""}, rereview=True, clears=("SRS001",)),),
                "check_method_consistency",
                ("carry no verification-justification", "SYS001"),
            ),
            id="mc-blanked-justification",
        ),
        pytest.param(
            Fails(
                (Edit("TST001", {"verification-method": "inspection"}, rereview=True),),
                "check_method_consistency",
                ("above its least-decidable child", "SRS001"),
            ),
            id="mc-parent-overstates",
        ),
        pytest.param(
            Fails(
                (
                    Edit(
                        "SRS001",
                        {"verification-method": "inspection", "verification-justification": ""},
                        rereview=True,
                        clears=("TST001",),
                    ),
                ),
                "check_method_consistency",
                ("below every child with no verification-justification", "SRS001"),
            ),
            id="mc-parent-understates-no-justification",
        ),
        pytest.param(
            Fails(
                (Edit("TST001", {"verification-method": "Test"}, rereview=True),),
                "check_method_consistency",
                ("carry an unrecognised verification-method", "'Test' is not one of"),
            ),
            id="mc-capitalised-method",
        ),
        pytest.param(
            Fails(
                (Edit("TST001", {"verification-method": "tset"}, rereview=True),),
                "check_method_consistency",
                ("carry an unrecognised verification-method", "'tset' is not one of"),
            ),
            id="mc-typo-method",
        ),
        pytest.param(
            Fails(
                (Edit("TST001", delete="verification-method", rereview=True),),
                "check_method_consistency",
                ("carry an unrecognised verification-method", "TST001"),
            ),
            id="mc-method-key-deleted",
        ),
        pytest.param(
            Fails(
                (
                    Edit(
                        "SYS001",
                        {"text": "The system shall match SRS001 exactly.\n"},
                        rereview=True,
                        clears=("SRS001",),
                    ),
                ),
                "check_text_citations",
                ("cite another item in `text`", "SYS001 -> SRS001"),
            ),
            id="tc-identifier-in-text",
        ),
        pytest.param(
            Fails(
                (
                    Edit(
                        "SYS001",
                        {"text": "The system shall match srs001 exactly.\n"},
                        rereview=True,
                        clears=("SRS001",),
                    ),
                ),
                "check_text_citations",
                ("cite another item in `text`",),
            ),
            id="tc-lowercase-identifier-in-text",
        ),
        # The header is outside the review fingerprint, so these need no re-review.
        pytest.param(
            Fails((Edit("SYS001", {"header": ""}),), "check_headers", ("SYS001", "has no header")),
            id="ch-emptied-header",
        ),
        pytest.param(
            Fails(
                (Edit("SYS001", {"header": "Sample system/need"}),),
                "check_headers",
                ("outside the permitted set", "'/'"),
            ),
            id="ch-slash-in-header",
        ),
        pytest.param(
            Fails((Edit("SYS001", {"header": "Sample system–need"}),), "check_headers", ("outside the permitted set",)),
            id="ch-en-dash-in-header",
        ),
        pytest.param(
            Fails(
                (Edit("SYS001", {"header": "\xa0Sample system need"}),), "check_headers", ("outside the permitted set",)
            ),
            id="ch-nbsp-in-header",
        ),
        pytest.param(
            Fails(
                (Edit("TST001", {"header": "SAMPLE SOFTWARE REQUIREMENT"}),),
                "check_headers",
                ("carry the same header", "SRS001", "TST001"),
            ),
            id="ch-duplicate-header",
        ),
        pytest.param(
            Fails(
                (Edit("SRS001", {"header": "Sample verif"}),),
                "check_headers",
                ("header is a prefix of", "SRS001", "TST001"),
            ),
            id="ch-prefix-header",
        ),
        # issue 167, reqs citation line: the formula assumes a block scalar, but Doorstop dumps a short rationale as a
        # plain scalar on the key line itself, so the report names one line past the content (line 9, not the real
        # line 8). The row pins today's output until that issue's fix changes it.
        pytest.param(
            Fails(
                (Edit("SYS001", {"rationale": "See SRS999 for details."}, rereview=True, clears=("SRS001",)),),
                "check_citations",
                (f"{SYS1}:9", "SRS999", CITES_NO_ITEM),
            ),
            id="cc-item-field-citation-line-number-off-by-one",
        ),
    ]

    @pytest.mark.parametrize("row", FAILING)
    def test_an_edit_fails_the_stage_that_owns_it(self, row: Fails) -> None:
        """Each edit fails its own stage, and every stage still runs.

        Args:
            row: The edits, the stage that must fail and the text it must print.
        """
        self.apply_all(row.edits)

        run = self.repo.launch(CHECK)

        assert_fails_at(run, row.stage, *row.needles)

    PASSING = [
        # SRS001 understating TST001 at inspection, with a justification, is the one legitimate exception to the
        # method rule. Lowering SRS001 alone would leave SYS001 overstating its child, so SYS001 drops too and only the
        # SRS/TST pair exercises the exception.
        pytest.param(
            (
                Edit("SYS001", {"verification-method": "inspection"}, rereview=True, clears=("SRS001",)),
                Edit(
                    "SRS001",
                    {
                        "verification-method": "inspection",
                        "verification-justification": "Settles a residual the TST child does not carry.",
                    },
                    rereview=True,
                    clears=("TST001",),
                ),
            ),
            id="mc-parent-understates-with-justification-pass",
        ),
        pytest.param((Edit("SYS001", {"header": "Sample system\nneed, folded"}),), id="ch-folded-header-pass"),
        pytest.param(
            (
                Edit(
                    "SYS001",
                    {
                        "rationale": (
                            "Decomposed by SRS001<!-- Sample software requirement -->, which is fine to name here.\n"
                        )
                    },
                    rereview=True,
                    clears=("SRS001",),
                ),
            ),
            id="tc-identifier-in-rationale-pass",
        ),
        pytest.param(
            (Edit("SYS001", {"rationale": "See SRS001.yml for the source.\n"}, rereview=True, clears=("SRS001",)),),
            id="cc-yml-suffix-exemption-in-rationale-pass",
        ),
    ]

    @pytest.mark.parametrize("edits", PASSING)
    def test_an_edit_that_breaks_no_rule_passes(self, edits: tuple[Edit, ...]) -> None:
        """Each edit sits on the permitted side of its rule, and the run passes.

        Args:
            edits: The changes.
        """
        self.apply_all(edits)

        run = self.repo.launch(CHECK)

        assert_passes(run)

    def test_an_active_parent_mutation_passes_suspect_links_and_fails_doorstop(self) -> None:
        """`check_suspect_links` examines inactive items only: an active parent's own suspect link is Doorstop's."""
        self.apply(Edit("SYS001", {"text": "The system shall do a mutated thing.\n"}))

        run = self.repo.launch(CHECK)

        assert_fails_ungated(run, "doorstop", PASS_MARKER["check_suspect_links"])

    def test_two_independent_failures_in_one_run_are_both_reported(self) -> None:
        """`check_method_consistency` fails on SYS001 and `check_headers` on TST001; neither hides the other."""
        self.apply(Edit("SYS001", {"verification-justification": ""}, rereview=True, clears=("SRS001",)))
        self.apply(Edit("TST001", {"header": ""}))

        run = self.repo.launch(CHECK)

        assert_fails_ungated(
            run, "check_method_consistency", "carry no verification-justification", "SYS001", "has no header", "TST001"
        )

    def test_failing_at_check_unreviewed_leaves_the_tree_byte_identical(self) -> None:
        """An unreviewed item gates only `doorstop`, since the tree still loads, and no item file changes."""
        self.apply(Edit("SYS001", delete="reviewed"))
        before = self.item_bytes()

        run = self.repo.launch(CHECK)

        assert_fails_at(run, "check_unreviewed")
        assert not_judged("doorstop", CHECK_UNREVIEWED_FAILED) in run.output, "doorstop was not gated on the failure"
        assert_not_judged_count(run, 1)
        assert self.item_bytes() == before, "the run changed an item file"


class TestReportProposed(ReqsFixture):
    """`report_proposed` never fails; each case is about the report's own lines.

    Attributes:
        PROPOSED: The edits that make both items proposed.
        REPORTS: The reports the edits produce.
    """

    PROPOSED = Edit("SYS001", {"status": "proposed"}), Edit("SRS001", {"status": "proposed"})

    REPORTS = [
        pytest.param(
            (),
            ("SYS: 0 of 1 item(s) proposed", "SRS: 0 of 1 item(s) proposed", "TST: 0 of 1 item(s) proposed"),
            id="baseline-every-tier-accepted-zero-line-does-not-disappear",
        ),
        pytest.param(
            (*PROPOSED, Edit("TST001", {"status": "proposed"})),
            (
                "SYS: 1 of 1 item(s) proposed: SYS001",
                "SRS: 1 of 1 item(s) proposed: SRS001",
                "TST: 1 of 1 item(s) proposed: TST001",
            ),
            id="proposed-in-every-tier",
        ),
        pytest.param(
            (Edit("SYS001", {"status": "acepted"}),),
            ("carry a status outside proposed | accepted, counted in neither", "SYS001 (acepted)"),
            id="misspelled-status",
        ),
        pytest.param(
            (Edit("SYS001", delete="status"),),
            ("SYS: 1 of 1 item(s) proposed: SYS001",),
            id="status-key-deleted-counted-at-document-default",
        ),
    ]

    @pytest.mark.parametrize(("edits", "lines"), REPORTS)
    def test_report_lines(self, edits: tuple[Edit, ...], lines: tuple[str, ...]) -> None:
        """The report names each tier's proposed items, and never fails the run.

        Args:
            edits: The changes.
            lines: Lines the report must contain.
        """
        self.apply_all(edits)

        run = self.repo.launch(CHECK)

        assert_passes(run)
        for line in lines:
            assert line in run.output, f"standard output lacks {line!r}: {run.output!r}"


class TestDocuments(ReqsFixture):
    """Documents added, renamed or removed under the valid tree.

    Attributes:
        DEFECTS: Each change to the tree and the finding a stage must print for it.
    """

    DEFECTS = [
        pytest.param(Defect(remove_silo, MISSING_DOCUMENT), id="removed-silo"),
        pytest.param(Defect(rename_silo, MISSING_DOCUMENT), id="renamed-silo"),
        pytest.param(Defect(remove_every_silo, MISSING_DOCUMENT), id="all-silos-removed"),
        pytest.param(Defect(empty_silo, EMPTY_DOCUMENT), id="silo-emptied-of-items"),
        pytest.param(Defect(add_empty_nested_document, EMPTY_DOCUMENT), id="nested-document-with-no-items"),
        pytest.param(Defect(add_empty_namesake, EMPTY_DOCUMENT), id="empty-document-beside-a-reviewed-namesake"),
    ]

    @pytest.mark.parametrize("defect", DEFECTS)
    def test_a_missing_or_empty_document_fails_check_unreviewed_and_gates_the_tree_stages(self, defect: Defect) -> None:
        """A missing or empty document fails `check_unreviewed` and leaves the stages that need a loaded tree un-run.

        `doorstop` is gated on that failure, and `check_suspect_links`, `check_text_citations`, `check_headers` and
        `check_citations` on the tree failing to load, rather than reaching `doorstop.build()` over a tree with an
        unplaced document.

        Args:
            defect: What to do to the valid tree, and the finding the stage must print.
        """
        defect.seed(self.repo)

        run = self.repo.launch(CHECK)

        assert_fails_at(run, "check_unreviewed", defect.needle)
        assert not_judged("doorstop", CHECK_UNREVIEWED_FAILED) in run.output, "doorstop was not gated"
        for stage in ("check_suspect_links", "check_text_citations", "check_headers", "check_citations"):
            assert not_judged(stage, TREE_DID_NOT_LOAD) in run.output, f"{stage} was not gated on the tree not loading"
        assert_not_judged_count(run, 5)

    def test_nested_item_unreviewed_fails_check_unreviewed(self) -> None:
        """An unreviewed item in a nested document is counted; its own prefix is never named."""
        requirements_tree.add_document(self.repo, f"{REQUIREMENTS}/sys/nested", "NST", parent="SYS")
        self.write_unreviewed_item(
            f"{REQUIREMENTS}/sys/nested", "NST001", "Nested, unreviewed", "An unreviewed nested item."
        )

        run = self.repo.launch(CHECK)

        assert_fails_at(run, "check_unreviewed", NO_FINGERPRINT)

    def test_yaml_suffixed_unreviewed_item_fails_check_unreviewed(self) -> None:
        """An item file with the `.yaml` suffix is read, and carries no fingerprint."""
        self.write_unreviewed_item(f"{REQUIREMENTS}/sys", "SYS002", "Extra", "Extra item.", ".yaml")

        run = self.repo.launch(CHECK)

        assert_fails_at(run, "check_unreviewed", NO_FINGERPRINT, "SYS002")

    def test_fourth_tier_and_nested_document_pass(self) -> None:
        """A fourth tier below TST and a document nested below SYS, both reviewed, are accepted.

        Doorstop refuses a second root document, so the fourth tier extends the hierarchy one level past TST.
        """
        requirements_tree.add_document(self.repo, f"{REQUIREMENTS}/qa", "QA", parent="TST")
        requirements_tree.add_reviewed_item(
            self.repo,
            f"{REQUIREMENTS}/qa",
            "QA",
            header="Extra fourth-tier item",
            text="An item belonging to a document outside the three required tiers.",
            verification_justification="Proves the extra tier is accepted.",
            parent_uid="TST001",
        )
        requirements_tree.add_document(self.repo, f"{REQUIREMENTS}/sys/nested", "NST", parent="SYS")
        requirements_tree.add_reviewed_item(
            self.repo,
            f"{REQUIREMENTS}/sys/nested",
            "NST",
            header="Extra nested item",
            text="An item belonging to a document nested below an existing tier.",
            verification_justification="Proves a nested document is accepted.",
            parent_uid="SYS001",
        )

        run = self.repo.launch(CHECK)

        assert_passes(run)

    def test_a_tool_directorys_doorstop_config_is_ignored(self) -> None:
        """A `.doorstop.yml` inside a dotfile directory (a virtualenv's own) is no document of the tree."""
        self.repo.write(
            f"{REQUIREMENTS}/.venv/.doorstop.yml",
            yaml.safe_dump({"settings": {"prefix": "TOOL", "digits": 3, "sep": ""}}),
            tracked=False,
        )
        assert (self.repo.root / REQUIREMENTS / ".venv/.doorstop.yml").exists(), "the tool config is not on disk"

        run = self.repo.launch(CHECK)

        assert_passes(run)

    def test_non_normative_item_with_no_justification_passes(self) -> None:
        """An orientation note (`normative: false`) needs no method or justification."""
        requirements_tree.add_reviewed_item(
            self.repo,
            f"{REQUIREMENTS}/srs",
            "SRS",
            header="Extra non-normative note",
            text="An orientation note, not an obligation.",
            verification_method="",
            verification_justification="",
        )
        self.set_fields(f"{REQUIREMENTS}/srs/SRS002.yml", {"normative": False})
        self.review("SRS002")

        run = self.repo.launch(CHECK)

        assert_passes(run)


class TestLinks(ReqsFixture):
    """Links that dangle, go stale or sit outside the requirements directory."""

    def test_inactive_item_with_a_dangling_parent_fails_check_suspect_links(self) -> None:
        """An inactive item linking a parent the tree lacks is reported."""
        self.apply(Edit("TST001", {"active": False}))
        stamp = self.load(TST1)["links"][0]["SRS001"]
        self.set_fields(TST1, {"links": [{"SRS999": stamp}]})

        run = self.repo.launch(CHECK)

        assert_fails_at(run, "check_suspect_links", "name a parent the tree does not hold", "SRS999")

    def test_dangling_and_stale_links_are_both_reported(self) -> None:
        """One inactive item carrying a stale link and a dangling one fires both report sections."""
        self.apply(Edit("TST001", {"active": False}))
        stale_stamp = self.load(TST1)["links"][0]["SRS001"]
        self.apply(Edit("SRS001", {"text": "The software shall do yet another mutated thing.\n"}, rereview=True))
        self.set_fields(TST1, {"links": [{"SRS001": stale_stamp}, {"SRS999": stale_stamp}]})

        run = self.repo.launch(CHECK)

        assert_fails_at(
            run, "check_suspect_links", "name a parent the tree does not hold", "are suspect", "SRS999", "SRS001"
        )

    def test_active_item_with_an_orphan_link_fails_doorstop(self) -> None:
        """An active item linking a parent the tree lacks is `doorstop`'s to report."""
        stamp = self.load(SRS1)["links"][0]["SYS001"]
        self.set_fields(SRS1, {"links": [{"SYS999": stamp}]})

        run = self.repo.launch(CHECK)

        assert_fails_at(run, "doorstop", "no item with UID: SYS999")

    def test_unstamped_link_outside_requirements_is_not_check_suspect_links_finding(self) -> None:
        """An unstamped link in a document outside `docs/requirements/` passes stage three, then fails at `doorstop`.

        `check_unreviewed` walks only the requirements directory, so it passes; `check_suspect_links` walks from the
        working directory, finds the unstamped link and skips it, printing its own pass line; `doorstop` then fails on
        the same document, whose only item is inactive. Nothing is gated, so every later stage still runs.
        """
        requirements_tree.add_document(self.repo, "extra/qa", "QA", parent="TST")
        path = self.write_unreviewed_item(
            "extra/qa", "QA001", "Outside root, unstamped link", "Its link carries no stamp.", active=False
        )
        self.set_fields(path, {"links": ["TST001"]})

        run = self.repo.launch(CHECK)

        assert_fails_ungated(run, "doorstop", PASS_MARKER["check_suspect_links"])


class TestSkipMarker(ReqsFixture):
    """`.claude/.doorstop.skip-all` must be a file at the working directory.

    Attributes:
        SEEDS: Each way the marker can fail to be a file at the working directory.
    """

    SEEDS = [
        pytest.param(remove_marker, id="missing-marker"),
        pytest.param(make_marker_a_directory, id="marker-that-is-a-directory"),
        pytest.param(remove_claude_directory, id="no-claude-directory"),
    ]

    @pytest.mark.parametrize("seed", SEEDS)
    def test_a_marker_that_is_no_file_fails_and_gates_nothing(self, seed: Callable[[FixtureRepo], None]) -> None:
        """A tree without the marker as a file fails at its stage and gates no other.

        Args:
            seed: Makes the change.
        """
        seed(self.repo)

        run = self.repo.launch(CHECK)

        assert_fails_ungated(run, "check_skip_marker")
        assert SKIP_MARKER_FIX in run.stderr.splitlines(), f"the fix line is not a line of stderr: {run.stderr!r}"

    def test_worktree_nested_under_claude_does_not_crash_the_run(self) -> None:
        """A worktree under `.claude/`, which the marker covers, is not walked into."""
        self.add_worktree(".claude/worktrees/wt")

        run = self.repo.launch(CHECK)

        assert_passes(run)

    def test_worktree_outside_claude_still_fails_multiple_root_documents(self) -> None:
        """The marker covers `.claude/` only, so a worktree elsewhere that Doorstop walks into fails the run."""
        self.add_worktree("other/wt")

        run = self.repo.launch(CHECK)

        assert run.verdict == FAILED, f"verdict was {run.verdict!r}, expected 'failed': {combined(run)!r}"
        assert "multiple root documents" in run.stderr, f"standard error lacks the finding: {run.stderr!r}"
        assert_all_headers(run)
        assert PASS_MARKER["check_skip_marker"] in run.output, "the marker stage did not pass"


class TestCitations(ReqsFixture):
    """Files outside the requirements tree that cite its items, judged by `check_citations`.

    Attributes:
        FAILING: The tracked files whose citations fail.
        PASSING: The tracked files whose citations pass.
        UNTRACKED_FAILING: The untracked files whose citations fail.
    """

    def cite_inactive_item(self) -> str:
        """Add an inactive item, still carrying a header the citations' header map includes, and cite it.

        Returns:
            The item file's path under the root.
        """
        uid = requirements_tree.add_reviewed_item(
            self.repo,
            f"{REQUIREMENTS}/srs",
            "SRS",
            header="Extra inactive note",
            text="An inactive item, included in the citation's header map.",
            verification_method="",
            verification_justification="",
            parent_uid="SYS001",
        )
        item_path = f"{REQUIREMENTS}/srs/{uid}.yml"
        self.set_fields(item_path, {"active": False, "normative": False})
        self.repo.write("notes.md", f"See {uid}<!-- Extra inactive note --> for background.\n")
        return item_path

    FAILING = [
        pytest.param(
            Cites(
                {"notes.md": "srs001<!-- A header this item does not carry --> is mentioned here.\n"},
                ("is not uppercase — an identifier is cited as SRS001",),
                single=True,
            ),
            id="cc-miscased-identifier-with-fabricated-header-one-report",
        ),
        pytest.param(
            Cites({"notes.md": "SrS001 is mentioned here.\n"}, ("is not uppercase",)),
            id="cc-mixedcase-identifier-fails",
        ),
        pytest.param(
            Cites({"notes.md": "SRS999 names nothing real.\n"}, ("SRS999", CITES_NO_ITEM)),
            id="cc-citation-names-no-item-fails",
        ),
        pytest.param(
            Cites({"notes.md": "See SYS999.yml for the source.\n"}, ("SYS999", CITES_NO_ITEM)),
            id="cc-yml-suffix-on-missing-item-still-fails",
        ),
        pytest.param(
            Cites({"notes.md": "SRS001 is mentioned here with no comment.\n"}, ("SRS001", "carries no header comment")),
            id="cc-no-header-comment-fails",
        ),
        pytest.param(
            Cites(
                {"notes.md": "SRS001 <!-- Sample software requirement --> is mentioned here.\n"},
                ("SRS001", "whitespace separates the identifier from its header"),
            ),
            id="cc-whitespace-before-comment-fails",
        ),
        pytest.param(
            Cites({"notes.md": "SRS001<!-- never closes\n"}, ("SRS001", "opens a header comment that never closes")),
            id="cc-unterminated-comment-fails",
        ),
        pytest.param(
            Cites(
                {"notes.md": "SRS001<!-- Wrong header text --> is mentioned here.\n"},
                ("expected the item's header 'Sample software requirement', found 'wrong header text'",),
            ),
            id="cc-wrong-header-fails",
        ),
        pytest.param(
            Cites({"notes.md": "```\nSYS999 would be a problem if read.\n"}, (FENCE_NEVER_CLOSED,), single=True),
            id="cc-unclosed-fence-fails-once",
        ),
        pytest.param(
            Cites({"notes.md": "A paragraph of plain prose.\n<!-- a stray comment -->\n"}, (COMMENT_SPLITS_PARAGRAPH,)),
            id="cc-comment-interrupts-paragraph-fails",
        ),
        # The `.yml`-suffix exemption does not extend to `.yaml`: a `.yaml`-suffixed mention falls through to the
        # header-comment rules and fails for carrying none.
        pytest.param(
            Cites({"notes.md": "See SYS001.yaml for the source.\n"}, ("SYS001", "carries no header comment")),
            id="cc-yaml-suffix-not-exempt-fails",
        ),
        pytest.param(
            Cites(
                {"boundary/openapi.yaml": STALE_YAML},
                (
                    "boundary/openapi.yaml:4",
                    "SRS001",
                    "expected the item's header 'Sample software requirement', "
                    "found 'sample software requirement renamed'",
                ),
                single=True,
            ),
            id="cc-yaml-stale-gloss-in-folded-scalar-fails",
        ),
        pytest.param(
            Cites(
                {"config/schema.json": STALE_JSON},
                (
                    "config/schema.json:2",
                    "SYS001",
                    "expected the item's header 'Sample system need', found 'old system need'",
                ),
                single=True,
            ),
            id="cc-json-stale-gloss-fails",
        ),
        pytest.param(
            Cites(
                {"config/app.yml": "ref: SRS001 is cited bare\n"},
                ("config/app.yml:1", "SRS001", "carries no header comment"),
                single=True,
            ),
            id="cc-yml-bare-citation-fails",
        ),
        pytest.param(
            Cites(
                {"notes.md": "SRS001<!-- Sample software\nspecification --> is mentioned here.\n"},
                (
                    "SRS001",
                    "expected the item's header 'Sample software requirement', found 'sample software specification'",
                ),
            ),
            id="cc-header-split-across-line-break-stale-fails",
        ),
        # A `~~~` line does not close a ``` fence, so the fence stays open to the end of the file.
        pytest.param(
            Cites({"notes.md": "```\nSYS999 would be a problem if read.\n~~~\n"}, (FENCE_NEVER_CLOSED,), single=True),
            id="cc-backtick-fence-not-closed-by-tilde-fails-once",
        ),
        pytest.param(
            Cites(
                {"notes.md": "> A paragraph of plain prose.\n> <!-- a stray comment -->\n"}, (COMMENT_SPLITS_PARAGRAPH,)
            ),
            id="cc-blockquote-continuation-comment-interrupts-fails",
        ),
        # A tracked Markdown path holding a space is judged, not a traceback: the valid citation in it resolves and the
        # bad one is reported by its full path.
        pytest.param(
            Cites(
                {"docs/a b.md": "SRS001<!-- Sample software requirement --> is fine. SRS999 names nothing real.\n"},
                ("docs/a b.md", "SRS999", CITES_NO_ITEM),
                single=True,
            ),
            id="cc-tracked-md-path-with-space-judged-not-crashed",
        ),
    ]

    @pytest.mark.parametrize("row", FAILING)
    def test_a_tracked_file_that_cites_wrongly_fails(self, row: Cites) -> None:
        """Each tracked file that cites an item wrongly fails `check_citations`.

        Args:
            row: The files, the text the output must contain, and whether the run reports exactly one finding.
        """
        for path, text in row.files.items():
            self.repo.write(path, text)

        run = self.repo.launch(CHECK)

        if row.single:
            assert_single_finding(run, *row.needles)
        else:
            assert_fails_at(run, "check_citations", *row.needles)

    PASSING = [
        pytest.param(
            {".claude/notes.md": "SYS999 names nothing, but .claude/ is excluded.\n"},
            id="cc-tracked-claude-md-excluded-pass",
        ),
        pytest.param(
            {"notes.md": "See SYS0019 for an unrelated serial number.\n"}, id="cc-word-containing-identifier-pass"
        ),
        pytest.param({"notes.md": "See SYS001.yml for the source.\n"}, id="cc-yml-suffix-exemption-pass"),
        pytest.param(
            {"notes.md": "The item `SRS001`<!-- Sample software requirement --> is linked here.\n"},
            id="cc-backtick-wrapped-identifier-pass",
        ),
        pytest.param(
            {"notes.md": "SRS001<!-- Sample software\n\nrequirement --> is mentioned here.\n"},
            id="cc-header-split-across-blank-line-pass",
        ),
        pytest.param(
            {"notes.md": "Example:\n\n```\nSYS999 is just an example, not a real citation.\n```\n"},
            id="cc-fenced-citation-hidden-pass",
        ),
        # annotation() strips a leading run of backtick, `'s` or `'` before testing for the opening comment; the
        # backtick is covered above, these cover the other two.
        pytest.param(
            {"notes.md": "SRS001's<!-- Sample software requirement --> is mentioned here.\n"},
            id="cc-clitic-apostrophe-s-pass",
        ),
        pytest.param(
            {"notes.md": "SRS001'<!-- Sample software requirement --> is mentioned here.\n"},
            id="cc-clitic-apostrophe-pass",
        ),
        # normalise() folds a line break (with an optional blockquote marker continuing it) to a single space, splits
        # on any run of whitespace and casefolds, so each of these still matches the item's header.
        pytest.param(
            {"notes.md": "SRS001<!-- Sample software\n> requirement --> is mentioned here.\n"},
            id="cc-header-blockquote-continuation-pass",
        ),
        pytest.param(
            {"notes.md": "SRS001<!--  Sample   software requirement  --> is mentioned here.\n"},
            id="cc-header-whitespace-run-pass",
        ),
        pytest.param(
            {"notes.md": "SRS001<!-- SAMPLE SOFTWARE REQUIREMENT --> is mentioned here.\n"},
            id="cc-header-case-only-difference-pass",
        ),
        # A `~~~` fence blanks and hides a citation exactly as a ``` fence does.
        pytest.param(
            {"notes.md": "Example:\n\n~~~\nSYS999 is just an example, not a real citation.\n~~~\n"},
            id="cc-tilde-fence-hidden-pass",
        ),
        # A comment opening a line is a finding only when the line above it is non-blank.
        pytest.param(
            {"notes.md": "A paragraph of plain prose.\n\n<!-- a stray comment -->\n"},
            id="cc-comment-after-blank-line-pass",
        ),
    ]

    @pytest.mark.parametrize("files", PASSING)
    def test_a_tracked_file_that_cites_rightly_or_not_at_all_passes(self, files: dict[str, str]) -> None:
        """Each tracked file sits on the permitted side of a citation rule, and the run passes.

        Args:
            files: Each file's path and text.
        """
        for path, text in files.items():
            self.repo.write(path, text)

        run = self.repo.launch(CHECK)

        assert_passes(run)

    UNTRACKED_FAILING = [
        pytest.param("notes.md", "Just a note.\n", id="cc-untracked-md-fails"),
        pytest.param("config/schema.json", "{}\n", id="cc-untracked-json-fails"),
    ]

    @pytest.mark.parametrize(("path", "text"), UNTRACKED_FAILING)
    def test_an_untracked_file_fails(self, path: str, text: str) -> None:
        """A Markdown, YAML or JSON file git does not track cannot be read, so the stage says so.

        Args:
            path: The file's path under the root.
            text: The file's text.
        """
        self.repo.seed({path: Untracked(text)})

        run = self.repo.launch(CHECK)

        assert_fails_at(run, "check_citations", path, UNTRACKED)

    def test_an_untracked_file_under_claude_passes(self) -> None:
        """`.claude/` is excluded from the untracked-file finding."""
        self.repo.seed({".claude/notes.md": Untracked("Just a note.\n")})
        assert self.repo.exit_status("git", "ls-files", "--error-unmatch", "--", ".claude/notes.md") != 0, (
            "git lists .claude/notes.md as tracked"
        )

        run = self.repo.launch(CHECK)

        assert_passes(run)

    def test_a_citation_of_an_inactive_item_passes(self) -> None:
        """An inactive item still carries a header, so the header map holds it and its citation resolves."""
        self.cite_inactive_item()

        run = self.repo.launch(CHECK)

        assert_passes(run)

    def test_valid_spellings_beside_one_stale_gloss_are_not_reported(self) -> None:
        """A wrapped header and a case-different header are valid spellings; only the stale gloss is reported."""
        self.repo.write("boundary/valid.yaml", VALID_YAML)
        self.repo.write("config/valid.json", VALID_JSON)
        self.repo.write("boundary/stale.yaml", STALE_YAML)

        run = self.repo.launch(CHECK)

        assert_single_finding(run, "boundary/stale.yaml:4", "SRS001")
        assert "valid.yaml" not in run.stderr, (
            f"valid.yaml was reported, but its wrapped header is valid: {run.stderr!r}"
        )
        assert "valid.json" not in run.stderr, (
            f"valid.json was reported, but its case-different header is valid: {run.stderr!r}"
        )

    def test_the_requirements_trees_own_tracked_files_are_not_judged(self) -> None:
        """Every item file and `.doorstop.yml` is tracked; their `links:` hold bare UIDs by design and are not judged.

        The one stale gloss is then the only finding.
        """
        inactive_item = self.cite_inactive_item()
        self.repo.write("boundary/openapi.yaml", STALE_YAML)
        self.repo.run("git", "add", "-A")
        tracked = self.repo.run("git", "ls-files", "-z").split("\0")
        for tree_file in (f"{REQUIREMENTS}/sys/.doorstop.yml", SYS1, inactive_item):
            assert tree_file in tracked, f"{tree_file} is not tracked, so the case does not exercise the exclusion"

        run = self.repo.launch(CHECK)

        assert_single_finding(run, "boundary/openapi.yaml:4", "SRS001")


class TestValidator(ReqsFixture):
    """The TST extension hook, `req_sha_item_validator`."""

    def test_fails_when_a_referenced_file_changed_since_review(self) -> None:
        """A referenced file whose content changed after the item was reviewed fails `doorstop`."""
        self.repo.write("verified-file.txt", "verified behaviour\n")
        self.set_fields(TST1, {"references": [{"path": "verified-file.txt", "type": "file"}]})
        self.review("TST001")
        assert self.load(TST1)["references"][0].get("sha"), "review recorded no sha for the reference"
        self.repo.write("verified-file.txt", "a different line\n")

        run = self.repo.launch(CHECK)

        assert_fails_at(run, "doorstop", "referenced file changed since review: verified-file.txt")

    def test_no_sha_recorded_is_backstopped_by_doorstop_itself(self) -> None:
        """A reference never reviewed has no sha to compare; Doorstop's own unreviewed-changes finding catches it."""
        self.repo.seed({"untracked-reference.txt": Untracked("not yet reviewed against\n")})
        self.set_fields(TST1, {"references": [{"path": "untracked-reference.txt", "type": "file"}]})
        assert self.load(TST1)["references"][0].get("sha") is None, "the reference already carries a sha"

        run = self.repo.launch(CHECK)

        assert "referenced file changed since review" not in combined(run), "the hook reported a sha that was never set"
        assert_fails_at(run, "doorstop", "unreviewed changes")
