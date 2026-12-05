"""Specifies `check_arch_trace.judge`, the verdict over a model and a requirements tree
(check-arch/README.md): five guards in order, then the tag arms, the unplaceable items and the
unbound items reported in full, then the two success lines.

Pure: `Model` and `Tree` are built by hand from the readers' own output types; the boundary
tests (test_trace_model.py) prove the real export and the real files read into exactly these.
Failure lines go to stderr and success lines to stdout.
"""

from typing import NamedTuple

import pytest

from check_arch import check_arch_trace as trace

ELEMENT_A = "element 'A'"
RELATIONSHIP = "relationship 'uses'"

G1 = "check-arch: the export names no element, so nothing here judged the model\n"
G2 = (
    "check-arch: the model names no requirement, so the architecture → requirements link is "
    "absent rather than holding\n"
)
G3 = (
    "check-arch: the requirements tree loaded no item from docs/requirements/{sys,srs,tst}, "
    "so nothing here judged a tag\n"
)
G4 = "check-arch: no document carries an obliging tier, so nothing here judged allocation\n"
G5 = "check-arch: no item is accepted and active, so nothing here judged allocation\n"

LINK_A = trace.Link("element 'A'", "./notes", "notes")
LINK_B = trace.Link("element 'B'", "../../ARCHITECTURE.md", "file:///repo/docs/ARCHITECTURE.md")


def item(uid: str, status: str = "accepted", active: bool = True, header: str = "") -> trace.Item:
    """A tree item whose tier is the first three characters of its identifier."""
    return trace.Item(uid[:3], uid, active, status, header or f"header of {uid}")


def model(
    applied: dict[str, list[str]] | None = None,
    declared: set[str] | None = None,
    element_count: int = 2,
    subject_count: int = 3,
    tagged_subject_count: int = 2,
    links: tuple[trace.Link, ...] = (),
) -> trace.Model:
    """A model; by default two tags applied to one element and one relationship, all declared."""
    if applied is None:
        applied = {"SYS001": [ELEMENT_A], "SRS001": [RELATIONSHIP]}
    return trace.Model(
        element_count=element_count,
        declared=frozenset(applied if declared is None else declared),
        applied=applied,
        subject_count=subject_count,
        tagged_subject_count=tagged_subject_count,
        links=links,
    )


BASE_ITEMS = (item("SYS001"), item("SRS001"), item("TST001"))


def tree(*extra: trace.Item, items: tuple[trace.Item, ...] = BASE_ITEMS):
    """A tree of the base items plus `extra`, or of exactly `items`."""
    return trace.Tree(items=(*items, *extra))


class Verdict(NamedTuple):
    """What one `judge` call returned and printed."""

    code: int
    out: str
    err: str


class JudgeFixture:
    """The shared setup: the capture fixture, and `judge` to run the verdict under it."""

    @pytest.fixture(autouse=True)
    def setup(self, capsys: pytest.CaptureFixture[str]):
        self.capsys = capsys

    def judge(self, model_: trace.Model, tree_: trace.Tree) -> Verdict:
        """Run `judge` and return its exit code with what it wrote to stdout and stderr."""
        code = trace.judge(model_, tree_)
        captured = self.capsys.readouterr()
        return Verdict(code, captured.out, captured.err)

    def assert_fails_with_stderr(self, verdict: Verdict, expected_err: str):
        """Fail unless the verdict is exit 1, nothing on stdout, and exactly `expected_err`."""
        assert verdict.code == 1, f"returned {verdict.code}, expected 1; stderr {verdict.err!r}"
        assert verdict.out == "", f"stdout carried {verdict.out!r}, expected nothing"
        assert verdict.err == expected_err, f"stderr {verdict.err!r}, expected {expected_err!r}"


class TestGuards(JudgeFixture):
    @pytest.mark.parametrize(
        ("model_", "tree_", "expected"),
        [
            pytest.param(
                model(applied={}, declared=set(), element_count=0),
                tree(items=()),
                G1,
                id="G1 wins over G2 and G3",
            ),
            pytest.param(
                model(applied={}, declared=set()),
                tree(items=()),
                G2,
                id="G2 wins over G3",
            ),
            pytest.param(
                model(applied={"SYS999": [ELEMENT_A]}),
                tree(items=()),
                G3,
                id="G3 on a tree with no item, discarding the unresolved tag",
            ),
            pytest.param(
                model(applied={"SYS999": [ELEMENT_A]}),
                tree(items=(item("TST001"),)),
                G4,
                id="G4 on TST-tier items only (sys/ and srs/ present but empty of items), discarding the unresolved tag, winning over G5",
            ),
            pytest.param(
                model(applied={"SYS999": [ELEMENT_A]}),
                tree(items=(trace.Item("OTHER", "OTH001", True, "accepted", "h"),)),
                G4,
                id="G4 on a tree whose only item is in no SYS or SRS tier",
            ),
            pytest.param(
                model(applied={"SYS999": [ELEMENT_A]}),
                tree(items=(item("SYS001", status="proposed"), item("TST001"))),
                G5,
                id="G5 on an empty population with a SYS item that is not accepted, discarding the tag",
            ),
            pytest.param(
                model(applied={"SYS999": [ELEMENT_A]}),
                tree(
                    items=(
                        item("SYS001", status="proposed"),
                        item("SRS001", active=False),
                    )
                ),
                G5,
                id="G5 when the only obliging items are proposed or retired",
            ),
        ],
    )
    def test_a_guard_prints_its_message_alone_and_returns_one(
        self,
        model_: trace.Model,
        tree_: trace.Tree,
        expected: str,
    ):
        verdict = self.judge(model_, tree_)

        self.assert_fails_with_stderr(verdict, expected)

    def test_a_srs_tier_alone_is_an_obliging_tier(self):
        verdict = self.judge(
            model(applied={"SRS001": [RELATIONSHIP]}),
            tree(items=(item("SRS001"),)),
        )

        assert verdict.code == 0, f"returned {verdict.code}; stderr {verdict.err!r}"


class TestTagArms(JudgeFixture):
    @pytest.mark.parametrize(
        ("tag", "applied_to", "extra", "problem"),
        [
            pytest.param(
                "foo",
                [ELEMENT_A],
                (),
                "foo: not a requirement identifier (element 'A'). Every tag in this model carries "
                "one; a tag that carries something else is a decision, not an exemption to add here",
                id="not an identifier, applied",
            ),
            pytest.param(
                "foo",
                [],
                (),
                "foo: not a requirement identifier (declared only). Every tag in this model "
                "carries one; a tag that carries something else is a decision, not an exemption "
                "to add here",
                id="not an identifier, declared only",
            ),
            pytest.param(
                "sys001",
                [ELEMENT_A, RELATIONSHIP],
                (),
                "sys001: mis-cased — items are upper-case (element 'A'; relationship 'uses')",
                id="mis-cased, applied twice",
            ),
            pytest.param(
                "sys001",
                [],
                (),
                "sys001: mis-cased — items are upper-case (declared only)",
                id="mis-cased, declared only",
            ),
            pytest.param(
                "SYS002",
                [],
                (),
                "SYS002: declared and applied to nothing",
                id="declared only",
            ),
            pytest.param(
                "SYS999",
                [ELEMENT_A],
                (),
                "SYS999: no such item in the requirements tree (element 'A')",
                id="no such item",
            ),
            pytest.param(
                "SYS002",
                [ELEMENT_A],
                (item("SYS002", active=False),),
                "SYS002: the item is retired (element 'A')",
                id="retired",
            ),
            pytest.param(
                "SYS002",
                [ELEMENT_A],
                (item("SYS002", status="proposed", active=False),),
                "SYS002: the item is retired (element 'A')",
                id="retired is read before status",
            ),
            pytest.param(
                "SYS002",
                [ELEMENT_A],
                (item("SYS002", status="proposed"),),
                "SYS002: the item is proposed, not accepted (element 'A')",
                id="proposed",
            ),
        ],
    )
    def test_each_arm_reports_its_problem_and_nothing_else(
        self,
        tag: str,
        applied_to: list[str],
        extra: tuple[trace.Item, ...],
        problem: str,
    ):
        applied = {"SYS001": [ELEMENT_A], "SRS001": [RELATIONSHIP]}
        if applied_to:
            applied[tag] = applied_to
        model_ = model(applied=applied, declared={*applied, tag})

        verdict = self.judge(model_, tree(*extra))

        self.assert_fails_with_stderr(verdict, f"check-arch: 1 tag(s) do not resolve:\n  {problem}\n")

    def test_a_tagged_unset_item_is_both_an_unresolved_tag_and_unplaceable(self):
        applied = {
            "SYS001": [ELEMENT_A],
            "SRS001": [RELATIONSHIP],
            "SYS002": [RELATIONSHIP],
        }

        verdict = self.judge(model(applied=applied), tree(item("SYS002", status="unset")))

        self.assert_fails_with_stderr(
            verdict,
            (
                "check-arch: 1 tag(s) do not resolve:\n"
                "  SYS002: the item is unset, not accepted (relationship 'uses')\n"
                "check-arch: 1 item(s) this rule cannot place, leaving 2 in the population it judged:\n"
                "  SYS002: status unset is outside the vocabulary this rule reads, so whether it "
                "must bind is undecided rather than settled\n"
            ),
        )

    def test_the_tags_report_in_sorted_order(self):
        applied = {
            "SYS001": [ELEMENT_A],
            "SRS001": [RELATIONSHIP],
            "sys001": [ELEMENT_A],
            "foo": [ELEMENT_A],
            "SYS999": [ELEMENT_A],
            "SYS003": [ELEMENT_A],
        }
        model_ = model(applied=applied, declared={*applied, "SYS002"})

        verdict = self.judge(model_, tree(item("SYS003", active=False)))

        self.assert_fails_with_stderr(
            verdict,
            (
                "check-arch: 5 tag(s) do not resolve:\n"
                "  SYS002: declared and applied to nothing\n"
                "  SYS003: the item is retired (element 'A')\n"
                "  SYS999: no such item in the requirements tree (element 'A')\n"
                "  foo: not a requirement identifier (element 'A'). Every tag in this model carries "
                "one; a tag that carries something else is a decision, not an exemption to add here\n"
                "  sys001: mis-cased — items are upper-case (element 'A')\n"
            ),
        )


class TestTreeArms(JudgeFixture):
    def test_a_status_outside_the_vocabulary_is_unplaceable(self):
        verdict = self.judge(
            model(),
            tree(item("SYS002", status="draft"), item("SRS002", status="unset")),
        )

        self.assert_fails_with_stderr(
            verdict,
            (
                "check-arch: 2 item(s) this rule cannot place, leaving 2 in the population it judged:\n"
                "  SYS002: status draft is outside the vocabulary this rule reads, so whether it "
                "must bind is undecided rather than settled\n"
                "  SRS002: status unset is outside the vocabulary this rule reads, so whether it "
                "must bind is undecided rather than settled\n"
            ),
        )

    def test_status_is_checked_before_active(self):
        verdict = self.judge(model(), tree(item("SYS002", status="draft", active=False)))

        self.assert_fails_with_stderr(
            verdict,
            (
                "check-arch: 1 item(s) this rule cannot place, leaving 2 in the population it judged:\n"
                "  SYS002: status draft is outside the vocabulary this rule reads, so whether it "
                "must bind is undecided rather than settled\n"
            ),
        )

    def test_an_untagged_accepted_active_item_is_unbound(self):
        extra = (
            item("SYS003", header="third system need"),
            item("SRS003", header="third software need"),
        )

        verdict = self.judge(model(), tree(*extra))

        self.assert_fails_with_stderr(
            verdict,
            (
                "check-arch: 2 of 4 accepted, active item(s) are tagged nowhere in the model:\n"
                "  SRS003: third software need\n"
                "  SYS003: third system need\n"
            ),
        )

    def test_an_untagged_item_outside_the_population_is_not_unbound(self):
        extra = (
            item("SYS002", status="proposed"),
            item("SYS003", active=False),
            item("TST002"),
            item("TST003", status="weird", active=False),
        )

        verdict = self.judge(model(), tree(*extra))

        assert verdict.code == 0, f"returned {verdict.code}; stderr {verdict.err!r}"

    def test_the_three_reports_come_in_full_and_in_order(self):
        applied = {
            "SYS001": [ELEMENT_A],
            "SRS001": [RELATIONSHIP],
            "SYS999": [ELEMENT_A],
        }
        extra = (item("SYS002", status="draft"), item("SRS002", header="needs a tag"))

        verdict = self.judge(model(applied=applied), tree(*extra))

        self.assert_fails_with_stderr(
            verdict,
            (
                "check-arch: 1 tag(s) do not resolve:\n"
                "  SYS999: no such item in the requirements tree (element 'A')\n"
                "check-arch: 1 item(s) this rule cannot place, leaving 3 in the population it judged:\n"
                "  SYS002: status draft is outside the vocabulary this rule reads, so whether it "
                "must bind is undecided rather than settled\n"
                "check-arch: 1 of 3 accepted, active item(s) are tagged nowhere in the model:\n"
                "  SRS002: needs a tag\n"
            ),
        )


class TestSuccess(JudgeFixture):
    def test_a_passing_run_prints_the_three_success_lines_with_their_counts(self):
        applied = {"SYS001": [ELEMENT_A, RELATIONSHIP], "SRS001": ["element 'B'"]}
        model_ = model(applied=applied, subject_count=7, tagged_subject_count=2, links=(LINK_A, LINK_B))
        extra = (
            item("SYS002", status="proposed"),
            item("SYS003", status="proposed", active=False),
            item("SRS002", active=False),
            item("SRS003", active=False),
            item("TST002", status="weird", active=False),
        )

        verdict = self.judge(model_, tree(*extra))

        assert verdict.code == 0, f"returned {verdict.code}, expected 0"
        assert verdict.err == "", f"stderr carried {verdict.err!r}, expected nothing"
        assert verdict.out == (
            "check-arch: architecture → requirements holds: 3 tag application(s) on 2 of 7 "
            "element(s) and relationship(s), naming 2 accepted item(s).\n"
            "check-arch: requirements → architecture holds: all 2 accepted, active item(s) in an "
            "obliging tier are tagged, of 8 item(s) in the tree — 2 proposed, 2 retired and 2 "
            "verification item(s) are outside the population.\n"
            "check-arch: architecture links hold: 2 path link(s) resolve inside the repository.\n"
        ), f"stdout {verdict.out!r}"

    def test_a_model_with_no_links_still_prints_the_links_line_with_a_zero_count(self):
        verdict = self.judge(model(links=()), tree())

        assert verdict.code == 0, f"returned {verdict.code}; stderr {verdict.err!r}"
        lines = verdict.out.splitlines()
        assert len(lines) == 3, f"stdout {verdict.out!r}, expected three lines"
        assert lines[2] == (
            "check-arch: architecture links hold: 0 path link(s) resolve inside the repository."
        ), f"stdout {verdict.out!r}"


class TestLinkProblems(JudgeFixture):
    PROBLEMS = (
        "element 'A': link ./gone does not exist (docs/architecture/model/gone)",
        "view 'Overview': link ./out resolves outside the repository (/elsewhere/out)",
    )
    BLOCK = (
        "check-arch: 2 link(s) do not resolve:\n"
        "  element 'A': link ./gone does not exist (docs/architecture/model/gone)\n"
        "  view 'Overview': link ./out resolves outside the repository (/elsewhere/out)\n"
    )

    def test_the_links_block_alone_fails_with_no_success_line(self):
        code = trace.judge(model(links=(LINK_A,)), tree(), self.PROBLEMS)
        captured = self.capsys.readouterr()

        self.assert_fails_with_stderr(Verdict(code, captured.out, captured.err), self.BLOCK)

    def test_the_links_block_follows_a_tag_failure_in_the_same_run(self):
        applied = {"SYS001": [ELEMENT_A], "SRS001": [RELATIONSHIP], "SYS999": [ELEMENT_A]}

        code = trace.judge(model(applied=applied), tree(), self.PROBLEMS)
        captured = self.capsys.readouterr()

        self.assert_fails_with_stderr(
            Verdict(code, captured.out, captured.err),
            "check-arch: 1 tag(s) do not resolve:\n"
            "  SYS999: no such item in the requirements tree (element 'A')\n" + self.BLOCK,
        )

    def test_a_guard_still_exits_alone_when_links_are_dangling(self):
        code = trace.judge(model(element_count=0), tree(), self.PROBLEMS)
        captured = self.capsys.readouterr()

        self.assert_fails_with_stderr(Verdict(code, captured.out, captured.err), G1)

    @pytest.mark.parametrize(
        ("path", "where"),
        [
            pytest.param(("elements",), "element 'A'", id="element"),
            pytest.param(("relations",), "relationship 'uses'", id="relationship"),
            pytest.param(("deployments", "elements"), "deployment element 'Prod'", id="deployment element"),
            pytest.param(
                ("deployments", "relations"),
                "deployment relationship 'replicates'",
                id="deployment relationship",
            ),
            pytest.param(("views",), "view 'Overview'", id="view"),
        ],
    )
    def test_a_dangling_link_on_each_subject_kind_read_from_an_export_fails_the_run(
        self, path: tuple[str, ...], where: str, tmp_path
    ):
        link = {"url": "./gone", "relative": "gone"}
        export = {
            "elements": {"a": {"title": "A", "tags": ["SYS001"]}},
            "relations": {"r1": {"title": "uses", "tags": ["SRS001"]}},
            "specification": {"tags": {"SYS001": {}, "SRS001": {}}},
            "deployments": {
                "elements": {"prod": {"title": "Prod"}},
                "relations": {"d1": {"title": "replicates"}},
            },
            "views": {"index": {"title": "Overview"}},
        }
        target = export
        for part in path:
            target = target[part]
        key = next(iter(target))
        target[key]["links"] = [link, {"url": "https://example.com/x"}]
        model_dir = tmp_path / "docs" / "architecture" / "model"
        model_dir.mkdir(parents=True)

        model_ = trace.read_model(export)
        problems = trace.resolve_links(model_.links, model_dir, tmp_path)
        code = trace.judge(model_, tree(), problems)
        captured = self.capsys.readouterr()

        self.assert_fails_with_stderr(
            Verdict(code, captured.out, captured.err),
            "check-arch: 1 link(s) do not resolve:\n"
            f"  {where}: link ./gone does not exist (docs/architecture/model/gone)\n",
        )
