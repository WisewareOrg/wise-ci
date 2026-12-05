"""Specifies `check_arch_trace.judge`, the verdict over a model and a requirements tree
(check-arch/README.md): five guards in order, then the tag arms, the unplaceable items and the
unbound items reported in full, then the two success lines.

Pure: `Model` and `Tree` are built by hand from the readers' own output types; the boundary
tests (test_trace_model.py) prove the real export and the real files read into exactly these.
Failure lines go to stderr and success lines to stdout.
"""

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

ALL_TIERS = frozenset({"SYS", "SRS", "TST"})


def item(uid: str, status: str = "accepted", active: bool = True, header: str = "") -> trace.Item:
    return trace.Item(uid[:3], uid, active, status, header or f"header of {uid}")


def model(
    applied: dict[str, list[str]] | None = None,
    declared: set[str] | None = None,
    element_count: int = 2,
    subject_count: int = 3,
    tagged_subject_count: int = 2,
) -> trace.Model:
    if applied is None:
        applied = {"SYS001": [ELEMENT_A], "SRS001": [RELATIONSHIP]}
    return trace.Model(
        element_count=element_count,
        declared=frozenset(applied if declared is None else declared),
        applied=applied,
        subject_count=subject_count,
        tagged_subject_count=tagged_subject_count,
    )


BASE_ITEMS = (item("SYS001"), item("SRS001"), item("TST001"))


def tree(*extra: trace.Item, items: tuple[trace.Item, ...] = BASE_ITEMS, tiers=ALL_TIERS):
    return trace.Tree(tiers=frozenset(tiers), items=(*items, *extra))


def judged(
    capsys: pytest.CaptureFixture[str], model_: trace.Model, tree_: trace.Tree
) -> tuple[int, str, str]:
    code = trace.judge(model_, tree_)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


class TestGuards:
    @pytest.mark.parametrize(
        ("model_", "tree_", "expected"),
        [
            pytest.param(
                model(applied={}, declared=set(), element_count=0),
                tree(items=(), tiers=()),
                G1,
                id="G1 wins over G2 and G3",
            ),
            pytest.param(
                model(applied={}, declared=set()),
                tree(items=(), tiers=()),
                G2,
                id="G2 wins over G3",
            ),
            pytest.param(
                model(applied={"SYS999": [ELEMENT_A]}),
                tree(items=(), tiers=()),
                G3,
                id="G3 on a tree with no item, discarding the unresolved tag",
            ),
            pytest.param(
                model(applied={"SYS999": [ELEMENT_A]}),
                tree(items=(item("TST001"),), tiers={"TST"}),
                G4,
                id="G4 on no SYS or SRS tier, discarding the unresolved tag, winning over G5",
            ),
            pytest.param(
                model(applied={"SYS999": [ELEMENT_A]}),
                tree(items=(item("TST001"),)),
                G5,
                id="G5 on an empty population in a tree with a SYS tier, discarding the tag",
            ),
            pytest.param(
                model(applied={"SYS999": [ELEMENT_A]}),
                tree(items=(item("SYS001", status="proposed"), item("SRS001", active=False))),
                G5,
                id="G5 when the only obliging items are proposed or retired",
            ),
        ],
    )
    def test_a_guard_prints_its_message_alone_and_returns_one(
        self,
        capsys: pytest.CaptureFixture[str],
        model_: trace.Model,
        tree_: trace.Tree,
        expected: str,
    ):
        code, out, err = judged(capsys, model_, tree_)

        assert (code, out, err) == (1, "", expected), (
            f"returned {code}; stdout {out!r}; stderr {err!r}"
        )

    def test_a_srs_tier_alone_is_an_obliging_tier(self, capsys: pytest.CaptureFixture[str]):
        code, out, err = judged(
            capsys,
            model(applied={"SRS001": [RELATIONSHIP]}),
            tree(items=(item("SRS001"),), tiers={"SRS"}),
        )

        assert code == 0, f"returned {code}; stderr {err!r}"


class TestTagArms:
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
                "SYS002", [], (), "SYS002: declared and applied to nothing", id="declared only"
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
        capsys: pytest.CaptureFixture[str],
        tag: str,
        applied_to: list[str],
        extra: tuple[trace.Item, ...],
        problem: str,
    ):
        applied = {"SYS001": [ELEMENT_A], "SRS001": [RELATIONSHIP]}
        if applied_to:
            applied[tag] = applied_to
        model_ = model(applied=applied, declared={*applied, tag})

        code, out, err = judged(capsys, model_, tree(*extra))

        assert (code, out) == (1, ""), f"returned {code}; stdout {out!r}"
        assert err == f"check-arch: 1 tag(s) do not resolve:\n  {problem}\n", f"stderr {err!r}"

    def test_a_tagged_unset_item_is_both_an_unresolved_tag_and_unplaceable(
        self, capsys: pytest.CaptureFixture[str]
    ):
        applied = {"SYS001": [ELEMENT_A], "SRS001": [RELATIONSHIP], "SYS002": [RELATIONSHIP]}

        code, out, err = judged(capsys, model(applied=applied), tree(item("SYS002", status="unset")))

        assert (code, out) == (1, ""), f"returned {code}; stdout {out!r}"
        assert err == (
            "check-arch: 1 tag(s) do not resolve:\n"
            "  SYS002: the item is unset, not accepted (relationship 'uses')\n"
            "check-arch: 1 item(s) this rule cannot place, leaving 2 in the population it judged:\n"
            "  SYS002: status unset is outside the vocabulary this rule reads, so whether it "
            "must bind is undecided rather than settled\n"
        ), f"stderr {err!r}"

    def test_the_tags_report_in_sorted_order(self, capsys: pytest.CaptureFixture[str]):
        applied = {
            "SYS001": [ELEMENT_A],
            "SRS001": [RELATIONSHIP],
            "sys001": [ELEMENT_A],
            "foo": [ELEMENT_A],
            "SYS999": [ELEMENT_A],
            "SYS003": [ELEMENT_A],
        }
        model_ = model(applied=applied, declared={*applied, "SYS002"})

        code, out, err = judged(capsys, model_, tree(item("SYS003", active=False)))

        assert (code, out) == (1, ""), f"returned {code}; stdout {out!r}"
        assert err == (
            "check-arch: 5 tag(s) do not resolve:\n"
            "  SYS002: declared and applied to nothing\n"
            "  SYS003: the item is retired (element 'A')\n"
            "  SYS999: no such item in the requirements tree (element 'A')\n"
            "  foo: not a requirement identifier (element 'A'). Every tag in this model carries "
            "one; a tag that carries something else is a decision, not an exemption to add here\n"
            "  sys001: mis-cased — items are upper-case (element 'A')\n"
        ), f"stderr {err!r}"


class TestTreeArms:
    def test_a_status_outside_the_vocabulary_is_unplaceable(
        self, capsys: pytest.CaptureFixture[str]
    ):
        code, out, err = judged(
            capsys, model(), tree(item("SYS002", status="draft"), item("SRS002", status="unset"))
        )

        assert (code, out) == (1, ""), f"returned {code}; stdout {out!r}"
        assert err == (
            "check-arch: 2 item(s) this rule cannot place, leaving 2 in the population it judged:\n"
            "  SYS002: status draft is outside the vocabulary this rule reads, so whether it "
            "must bind is undecided rather than settled\n"
            "  SRS002: status unset is outside the vocabulary this rule reads, so whether it "
            "must bind is undecided rather than settled\n"
        ), f"stderr {err!r}"

    def test_status_is_checked_before_active(self, capsys: pytest.CaptureFixture[str]):
        code, out, err = judged(capsys, model(), tree(item("SYS002", status="draft", active=False)))

        assert (code, out) == (1, ""), f"returned {code}; stdout {out!r}"
        assert err == (
            "check-arch: 1 item(s) this rule cannot place, leaving 2 in the population it judged:\n"
            "  SYS002: status draft is outside the vocabulary this rule reads, so whether it "
            "must bind is undecided rather than settled\n"
        ), f"stderr {err!r}"

    def test_an_untagged_accepted_active_item_is_unbound(self, capsys: pytest.CaptureFixture[str]):
        extra = (
            item("SYS003", header="third system need"),
            item("SRS003", header="third software need"),
        )

        code, out, err = judged(capsys, model(), tree(*extra))

        assert (code, out) == (1, ""), f"returned {code}; stdout {out!r}"
        assert err == (
            "check-arch: 2 of 4 accepted, active item(s) are tagged nowhere in the model:\n"
            "  SRS003: third software need\n"
            "  SYS003: third system need\n"
        ), f"stderr {err!r}"

    def test_an_untagged_item_outside_the_population_is_not_unbound(
        self, capsys: pytest.CaptureFixture[str]
    ):
        extra = (
            item("SYS002", status="proposed"),
            item("SYS003", active=False),
            item("TST002"),
            item("TST003", status="weird", active=False),
        )

        code, _out, err = judged(capsys, model(), tree(*extra))

        assert code == 0, f"returned {code}; stderr {err!r}"

    def test_the_three_reports_come_in_full_and_in_order(self, capsys: pytest.CaptureFixture[str]):
        applied = {"SYS001": [ELEMENT_A], "SRS001": [RELATIONSHIP], "SYS999": [ELEMENT_A]}
        extra = (item("SYS002", status="draft"), item("SRS002", header="needs a tag"))

        code, out, err = judged(capsys, model(applied=applied), tree(*extra))

        assert (code, out) == (1, ""), f"returned {code}; stdout {out!r}"
        assert err == (
            "check-arch: 1 tag(s) do not resolve:\n"
            "  SYS999: no such item in the requirements tree (element 'A')\n"
            "check-arch: 1 item(s) this rule cannot place, leaving 3 in the population it judged:\n"
            "  SYS002: status draft is outside the vocabulary this rule reads, so whether it "
            "must bind is undecided rather than settled\n"
            "check-arch: 1 of 3 accepted, active item(s) are tagged nowhere in the model:\n"
            "  SRS002: needs a tag\n"
        ), f"stderr {err!r}"


class TestSuccess:
    def test_a_passing_run_prints_the_two_success_lines_with_their_counts(
        self, capsys: pytest.CaptureFixture[str]
    ):
        applied = {"SYS001": [ELEMENT_A, RELATIONSHIP], "SRS001": ["element 'B'"]}
        model_ = model(applied=applied, subject_count=7, tagged_subject_count=2)
        extra = (
            item("SYS002", status="proposed"),
            item("SYS003", status="proposed", active=False),
            item("SRS002", active=False),
            item("SRS003", active=False),
            item("TST002", status="weird", active=False),
        )

        code, out, err = judged(capsys, model_, tree(*extra))

        assert (code, err) == (0, ""), f"returned {code}; stderr {err!r}"
        assert out == (
            "check-arch: architecture → requirements holds: 3 tag application(s) on 2 of 7 "
            "element(s) and relationship(s), naming 2 accepted item(s).\n"
            "check-arch: requirements → architecture holds: all 2 accepted, active item(s) in an "
            "obliging tier are tagged, of 8 item(s) in the tree — 2 proposed, 2 retired and 2 "
            "verification item(s) are outside the population.\n"
        ), f"stdout {out!r}"
