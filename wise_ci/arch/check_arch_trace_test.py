"""Specifies the trace stage (README § The trace half).

`read_tree` and `resolve_links` read the requirements tree and the model's path links; `judge` gives the verdict over a
model and a tree; `read_model` reads the real LikeC4 export; `main` runs the stage.

The `judge` tables take `Model` and `Tree` values built by `model` and `item` below, built in place of the readers'
output: `TREE_READS` backs `Tree` against real files, and `TestAgainstTheRealLikeC4` backs `Model` against the real
pinned LikeC4. Failure lines go to stderr and success lines to stdout.
"""

import json
import shutil
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import cast

import pytest

from wise_ci._runner import Verdict
from wise_ci._testing.repo import FixtureRepo
from wise_ci.arch import check_arch_trace as trace
from wise_ci.arch import likec4
from wise_ci.arch.fixtures import MODEL_DIR, MODEL_FILE, Outcome

ELEMENT_A = "element 'A'"
RELATIONSHIP = "relationship 'uses'"
DIRECTORY = object()

UNPLACEABLE_TAIL = "is outside the vocabulary this rule reads, so whether it must bind is undecided rather than settled"
NOT_AN_IDENTIFIER_TAIL = (
    "Every tag in this model carries one; a tag that carries something else is a decision, not an exemption to add here"
)

G1 = "arch: the export names no element, so nothing here judged the model\n"
G2 = "arch: the model names no requirement, so the architecture → requirements link is absent rather than holding\n"
G3 = "arch: the requirements tree loaded no item from docs/requirements/{sys,srs,tst}, so nothing here judged a tag\n"
G4 = "arch: no document carries an obliging tier, so nothing here judged allocation\n"
G5 = "arch: no item is accepted and active, so nothing here judged allocation\n"

LINK_A = trace.Link("element 'A'", "./notes", "notes")
LINK_B = trace.Link("element 'B'", "../../ARCHITECTURE.md", "file:///repo/docs/ARCHITECTURE.md")
GONE = "element 'A': link ./gone does not exist (docs/architecture/model/gone)"
OUT = "view 'Overview': link ./out resolves outside the repository (/elsewhere/out)"
LINK_BLOCK = f"arch: 2 link(s) do not resolve:\n  {GONE}\n  {OUT}\n"


def item(uid: str, status: str = "accepted", active: bool = True, header: str = "") -> trace.Item:
    """A tree item whose tier is the first three characters of its identifier.

    Args:
        uid: The identifier.
        status: The status.
        active: Whether the item is active.
        header: The header; derived from the identifier when empty.

    Returns:
        The item.
    """
    return trace.Item(uid[:3], uid, active, status, header or f"header of {uid}")


def model(
    applied: dict[str, list[str]] | None = None,
    declared: set[str] | None = None,
    element_count: int = 2,
    subject_count: int = 3,
    tagged_subject_count: int = 2,
    links: tuple[trace.Link, ...] = (),
) -> trace.Model:
    """A model; by default two tags applied to one element and one relationship, all declared.

    Args:
        applied: The tags applied to subjects; the default two when None.
        declared: The declared tags; the applied ones when None.
        element_count: The number of elements.
        subject_count: The number of subjects that can carry a tag.
        tagged_subject_count: How many subjects carry a tag.
        links: The path links to resolve.

    Returns:
        The model.
    """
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


def tree(*extra: trace.Item, items: tuple[trace.Item, ...] = BASE_ITEMS) -> trace.Tree:
    """A tree of the base items plus `extra`, or of exactly `items`.

    Args:
        *extra: Items added to the base items.
        items: The base items.

    Returns:
        The tree.
    """
    return trace.Tree(items=(*items, *extra))


def tagged(tag: str, *applied_to: str) -> dict[str, list[str]]:
    """The base applications plus `tag` applied to `applied_to`.

    Args:
        tag: The extra tag.
        *applied_to: The subjects the tag is applied to.

    Returns:
        The tag applications.
    """
    applied = {"SYS001": [ELEMENT_A], "SRS001": [RELATIONSHIP]}
    if applied_to:
        applied[tag] = list(applied_to)
    return applied


def unplaceable(uid: str, status: str) -> str:
    """The finding line for an item whose status the rule cannot place.

    Args:
        uid: The identifier.
        status: The status.

    Returns:
        The expected line.
    """
    return f"  {uid}: status {status} {UNPLACEABLE_TAIL}\n"


def accepted(**fields: str) -> str:
    """Build item-file text with status `accepted` and further fields.

    Args:
        **fields: The fields written to the item file, by key.

    Returns:
        The file text.
    """
    return "".join(f"{key}: {value}\n" for key, value in {"status": "accepted", **fields}.items())


TREE_READS = [
    pytest.param(
        {"sys/SYS001.yml": "active: false\nstatus: proposed\nheader: The head\n"},
        (trace.Item("SYS", "SYS001", False, "proposed", "The head"),),
        id="P20 an item reads as its tier, id, active, status and header",
    ),
    pytest.param(
        {"sys/SYS001.yml": accepted(), "sys/SYS002.yaml": "status: proposed\n"},
        (
            trace.Item("SYS", "SYS001", True, "accepted", ""),
            trace.Item("SYS", "SYS002", True, "proposed", ""),
        ),
        id="P21 yml and yaml are both read",
    ),
    pytest.param(
        {"sys/SYS001.YML": accepted()},
        (trace.Item("SYS", "SYS001", True, "accepted", ""),),
        id="P22 an upper-case suffix is read",
    ),
    pytest.param(
        {"sys/SYS001.yml": accepted(), "sys/.doorstop.yml": "- not\n- a mapping\n"},
        (trace.Item("SYS", "SYS001", True, "accepted", ""),),
        id="P23 a dot-stem file is skipped",
    ),
    pytest.param(
        {"sys/sub/SYS009.yml": accepted()},
        (trace.Item("SYS", "SYS009", True, "accepted", ""),),
        id="P24 a subdirectory item keeps the top-level tier",
    ),
    pytest.param(
        {
            "sys/SYS001.yml": accepted(),
            "sys/sub/.doorstop.yml": "settings: {}\n",
            "sys/sub/SYS010.yml": accepted(),
        },
        (trace.Item("SYS", "SYS001", True, "accepted", ""),),
        id="P25 an embedded document is not read",
    ),
    pytest.param(
        {"sys/SYS001.yml": accepted(), "srs/SRS001.yml": accepted()},
        (
            trace.Item("SYS", "SYS001", True, "accepted", ""),
            trace.Item("SRS", "SRS001", True, "accepted", ""),
        ),
        id="P26 a missing tst directory is not an error",
    ),
    pytest.param(
        {"sys/SYS001.yml": "other: 1\n"},
        (trace.Item("SYS", "SYS001", True, "unset", ""),),
        id="P27 no status, active or header",
    ),
    pytest.param(
        {
            "sys/SYS001.yml": accepted(),
            "sys/README.md": "- not\n- a mapping\n",
            "sys/.gitkeep": "",
        },
        (trace.Item("SYS", "SYS001", True, "accepted", ""),),
        id="G03 a non-YAML file is ignored",
    ),
    pytest.param({}, (), id="T16 the tree loads no item"),
]

TREE_REJECTS = [
    pytest.param(
        "sys/SYS001.yml",
        'active: "yes"\nstatus: accepted\n',
        "arch: docs/requirements/sys/SYS001.yml: active is not true or false",
        id="P28 non-bool active",
    ),
    pytest.param(
        "srs/SRS001.yml",
        "key: [unclosed\n",
        "arch: docs/requirements/srs/SRS001.yml: not valid YAML",
        id="P29 unparseable file",
    ),
    pytest.param(
        "tst/TST001.yml",
        "- a\n- list\n",
        "arch: docs/requirements/tst/TST001.yml: not a YAML mapping",
        id="P30 not a mapping",
    ),
]

LINK_RESOLUTIONS = [
    pytest.param(
        {"docs/architecture/model/sub/file.txt": "x"},
        [trace.Link("element 'A'", "./sub/file.txt", "sub/file.txt")],
        [],
        id="P14 an existing file",
    ),
    pytest.param(
        {"docs/architecture/model/sub": DIRECTORY},
        [trace.Link("element 'A'", "./sub", "sub")],
        [],
        id="P15 an existing directory",
    ),
    pytest.param({}, [trace.Link("element 'A'", "./gone", "gone")], [GONE], id="P17 a path that does not exist"),
    pytest.param({}, [], [], id="P19 no links"),
]

GUARDS = [
    pytest.param(
        model(applied={}, declared=set(), element_count=0),
        tree(items=()),
        G1,
        id="P09 G1 wins over G2 and G3",
    ),
    pytest.param(model(applied={}, declared=set()), tree(), G2, id="T07 G2 no tag at all"),
    pytest.param(model(applied={"SYS999": [ELEMENT_A]}), tree(items=()), G3, id="T16 G3 the tree loads no item"),
    pytest.param(
        model(applied={"SYS999": [ELEMENT_A]}),
        tree(items=(item("TST001"),)),
        G4,
        id="T17 G4 no obliging tier",
    ),
    pytest.param(
        model(applied={"SYS999": [ELEMENT_A]}),
        tree(items=(item("SYS001", status="proposed"), item("SRS001", active=False), item("TST001"))),
        G5,
        id="T18 G5 an empty population",
    ),
]

TAG_ARMS = [
    pytest.param(
        "SYS999", [ELEMENT_A], (), "SYS999: no such item in the requirements tree (element 'A')", id="T01 no such item"
    ),
    pytest.param(
        "sys001", [ELEMENT_A], (), "sys001: mis-cased — items are upper-case (element 'A')", id="T02 mis-cased"
    ),
    pytest.param("SYS002", [], (), "SYS002: declared and applied to nothing", id="T03 declared, applied to nothing"),
    pytest.param(
        "SYS002",
        [ELEMENT_A],
        (item("SYS002", status="proposed"),),
        "SYS002: the item is proposed, not accepted (element 'A')",
        id="T04 proposed",
    ),
    pytest.param(
        "SYS002",
        [ELEMENT_A],
        (item("SYS002", active=False),),
        "SYS002: the item is retired (element 'A')",
        id="T05 retired",
    ),
    pytest.param(
        "SYS002",
        [ELEMENT_A],
        (item("SYS002", status="proposed", active=False),),
        "SYS002: the item is retired (element 'A')",
        id="P06 retired is read before status",
    ),
    pytest.param(
        "foo",
        [ELEMENT_A],
        (),
        f"foo: not a requirement identifier (element 'A'). {NOT_AN_IDENTIFIER_TAIL}",
        id="T06 not an identifier",
    ),
]

TREE_ARMS = [
    pytest.param(
        (item("SRS002", header="needs a tag"),),
        1,
        "arch: 1 of 3 accepted, active item(s) are tagged nowhere in the model:\n  SRS002: needs a tag\n",
        id="T15 an accepted, active item bound nowhere",
    ),
    pytest.param(
        (item("SYS002", status="draft"),),
        1,
        "arch: 1 item(s) this rule cannot place, leaving 2 in the population it judged:\n"
        + unplaceable("SYS002", "draft"),
        id="T20 an untagged item outside the vocabulary",
    ),
    pytest.param(
        (item("SYS002", status="draft", active=False),),
        1,
        "arch: 1 item(s) this rule cannot place, leaving 2 in the population it judged:\n"
        + unplaceable("SYS002", "draft"),
        id="P08 status is checked before active",
    ),
    pytest.param((item("SYS002", active=False),), 0, "", id="T21 a retired item bound nowhere"),
    pytest.param((item("SYS002", status="proposed"),), 0, "", id="T22 a proposed item bound nowhere"),
    pytest.param((item("TST002"),), 0, "", id="T23 a verification-tier item is excluded by tier"),
]

REPORTS = [
    pytest.param(
        model(applied={**tagged("SYS002", RELATIONSHIP)}),
        tree(item("SYS002", status="unset")),
        (),
        "arch: 1 tag(s) do not resolve:\n"
        "  SYS002: the item is unset, not accepted (relationship 'uses')\n"
        "arch: 1 item(s) this rule cannot place, leaving 2 in the population it judged:\n"
        + unplaceable("SYS002", "unset"),
        id="T19 an unset tagged item is reported by both arms",
    ),
    pytest.param(
        model(
            applied={
                **tagged("sys001", ELEMENT_A),
                "foo": [ELEMENT_A],
                "SYS999": [ELEMENT_A],
                "SYS003": [ELEMENT_A],
            },
            declared={"SYS001", "SRS001", "sys001", "foo", "SYS999", "SYS003", "SYS002"},
        ),
        tree(
            item("SYS003", active=False),
            item("SYS004", status="draft"),
            item("SYS005", header="fifth need"),
            item("SRS002", header="needs a tag"),
        ),
        (GONE, OUT),
        "arch: 5 tag(s) do not resolve:\n"
        "  SYS002: declared and applied to nothing\n"
        "  SYS003: the item is retired (element 'A')\n"
        "  SYS999: no such item in the requirements tree (element 'A')\n"
        f"  foo: not a requirement identifier (element 'A'). {NOT_AN_IDENTIFIER_TAIL}\n"
        "  sys001: mis-cased — items are upper-case (element 'A')\n"
        "arch: 1 item(s) this rule cannot place, leaving 4 in the population it judged:\n"
        + unplaceable("SYS004", "draft")
        + "arch: 2 of 4 accepted, active item(s) are tagged nowhere in the model:\n"
        "  SRS002: needs a tag\n"
        "  SYS005: fifth need\n" + LINK_BLOCK,
        id="P10 the four reports in full and in order",
    ),
    pytest.param(model(), tree(), (GONE, OUT), LINK_BLOCK, id="P11 the links block alone fails"),
]

SUCCESS_LINES = [
    pytest.param(
        model(
            applied={"SYS001": [ELEMENT_A, RELATIONSHIP], "SRS001": ["element 'B'"]},
            subject_count=7,
            tagged_subject_count=2,
            links=(LINK_A, LINK_B),
        ),
        tree(
            item("SYS002", status="proposed"),
            item("SYS003", status="proposed", active=False),
            item("SRS002", active=False),
            item("SRS003", active=False),
            item("TST002"),
        ),
        "arch: architecture → requirements holds: 3 tag application(s) on 2 of 7 "
        "element(s) and relationship(s), naming 2 accepted item(s).\n"
        "arch: requirements → architecture holds: all 2 accepted, active item(s) in an "
        "obliging tier are tagged, of 8 item(s) in the tree — 2 proposed, 2 retired and 2 "
        "verification item(s) are outside the population.\n"
        "arch: architecture links hold: 2 path link(s) resolve inside the repository.\n",
        id="T14 T24 the counts, an item bound on two subjects",
    ),
    pytest.param(
        model(links=()),
        tree(),
        "arch: architecture → requirements holds: 2 tag application(s) on 2 of 3 "
        "element(s) and relationship(s), naming 2 accepted item(s).\n"
        "arch: requirements → architecture holds: all 2 accepted, active item(s) in an "
        "obliging tier are tagged, of 3 item(s) in the tree — 0 proposed, 0 retired and 1 "
        "verification item(s) are outside the population.\n"
        "arch: architecture links hold: 0 path link(s) resolve inside the repository.\n",
        id="P12 zero links still print the links line",
    ),
]

EXPORT_MODEL = """\
specification {
  element system
  deploymentNode host
  tag SYS001
  tag SYS002
  tag SRS001
  tag SRS002
  tag SRS003
  tag SYS099
  tag SYS777
}
model {
  a = system 'A' {
    #SYS001 #SYS002
    link ./in-element
    link https://example.com/a
  }
  b = system 'B'
  a -> b 'uses' {
    #SRS001
    link ../out-relation
  }
  a -> b 'also'
  b -> a {
    #SRS002
  }
}
deployment {
  prod = host 'Prod' {
    #SYS001
    link ./in-node
  }
  dr = host 'DR'
  prod -> dr 'replicates' {
    #SRS003
    link ./in-replicates
  }
}
views {
  view index {
    title 'Overview'
    link ./in-view
    #SYS777
    include *
  }
}
"""


def undefined_target(repo: FixtureRepo) -> None:
    """Make the model reference an undefined relationship target, unstaged.

    Args:
        repo: The copy of the valid repository.
    """
    model = (repo.root / MODEL_FILE).read_text().replace("a -> b", "a -> missing")
    repo.write(MODEL_FILE, model, tracked=False)


def empty_model_directory(repo: FixtureRepo) -> None:
    """Empty the model directory.

    Args:
        repo: The copy of the valid repository.
    """
    shutil.rmtree(repo.root / MODEL_DIR)
    (repo.root / MODEL_DIR).mkdir()


def removed_model_directory(repo: FixtureRepo) -> None:
    """Remove the model directory.

    Args:
        repo: The copy of the valid repository.
    """
    shutil.rmtree(repo.root / MODEL_DIR)


TRACE_STAGE_FAILURES = [
    pytest.param(
        undefined_target,
        "arch: the model does not validate (likec4 exit 1)\n",
        id="T08 a model that does not parse",
    ),
    pytest.param(empty_model_directory, G1, id="T25 an emptied model directory"),
    pytest.param(removed_model_directory, G1, id="T26 a removed model directory"),
]


class TestReadTree:
    """The reader over real files; the shown file name is relative to the working directory."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
        """Root a fixture repository in the temporary directory and run from there.

        Args:
            tmp_path: A fresh temporary directory.
            monkeypatch: The pytest monkeypatch fixture.
            capsys: The pytest fixture capturing stdout and stderr.
        """
        self.capsys = capsys
        self.repo = FixtureRepo(tmp_path / "repo")
        monkeypatch.chdir(self.repo.root)

    def write(self, files: dict[str, str]) -> None:
        """Write item files under docs/requirements/.

        Args:
            files: The item files to write, keyed by path under docs/requirements/.
        """
        for relative, text in files.items():
            self.repo.write(f"docs/requirements/{relative}", text, tracked=False)

    @pytest.mark.parametrize(("files", "expected"), TREE_READS)
    def test_the_tree_reads_the_items_in_order(self, files: dict[str, str], expected: tuple[trace.Item, ...]):
        """The tree reads the items in order.

        Args:
            files: The item files to write, keyed by path under docs/requirements/.
            expected: The items read, in order.
        """
        self.write(files)

        read = trace.read_tree(self.repo.root / "docs/requirements")

        assert read.items == expected, f"read {read.items!r}, expected {expected!r}"

    @pytest.mark.parametrize(("relative", "text", "message"), TREE_REJECTS)
    def test_an_unreadable_file_exits_naming_the_file(self, relative: str, text: str, message: str):
        """An unreadable file exits with the `FAILED` verdict and names the file on standard error.

        Args:
            relative: The item file's path under docs/requirements/.
            text: The file's text.
            message: The exit message.
        """
        self.write({relative: text})

        with pytest.raises(SystemExit) as raised:
            trace.read_tree(self.repo.root / "docs/requirements")

        assert raised.value.code == Verdict.FAILED, f"exited with {raised.value.code!r}, expected FAILED"
        stderr = self.capsys.readouterr().err
        assert stderr.strip() == message, f"standard error was {stderr!r}, expected {message!r}"


class TestResolveLinks:
    """Link resolution over a real directory tree."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Create the fixture repository, an outside directory's path and the model directory.

        Args:
            tmp_path: A fresh temporary directory.
        """
        self.repo = FixtureRepo(tmp_path.resolve() / "repo")
        self.root = self.repo.root
        self.outside = tmp_path.resolve() / "outside"
        self.model_dir = self.root / MODEL_DIR
        self.model_dir.mkdir(parents=True)

    def arrange(self, targets: dict[str, object]) -> None:
        """Create the link targets.

        Args:
            targets: The paths to create, mapping to the file text or DIRECTORY.
        """
        for relative, kind in targets.items():
            if kind is DIRECTORY:
                (self.root / relative).mkdir(parents=True, exist_ok=True)
            else:
                self.repo.write(relative, cast(str, kind), tracked=False)

    @pytest.mark.parametrize(("targets", "links", "expected"), LINK_RESOLUTIONS)
    def test_each_link_resolves_or_reports_one_problem(
        self, targets: dict[str, object], links: list[trace.Link], expected: list[str]
    ):
        """Each link resolves or reports one problem.

        Args:
            targets: The paths to create, mapping to the file text or DIRECTORY.
            links: The path links to resolve.
            expected: The problems reported.
        """
        self.arrange(targets)

        problems = trace.resolve_links(links, self.model_dir, self.root)

        assert problems == expected, f"problems {problems!r}, expected {expected!r}"

    def test_a_file_url_inside_the_repository_resolves(self):
        """P16: the target name carries a space, so `url2pathname` must decode it."""
        self.arrange({"src/dir with space": DIRECTORY})
        link = trace.Link(
            "relationship 'uses'",
            "../../../src/dir%20with%20space",
            (self.root / "src/dir with space").as_uri(),
        )

        problems = trace.resolve_links([link], self.model_dir, self.root)

        assert problems == [], f"problems {problems!r}, expected none"

    def test_a_symlink_leaving_the_repository_is_reported_with_its_realpath(self):
        """P18: a symlink leaving the repository is reported with its realpath."""
        self.outside.mkdir()
        (self.model_dir / "escape").symlink_to(self.outside)
        link = trace.Link("element 'A'", "./escape", "escape")

        problems = trace.resolve_links([link], self.model_dir, self.root)

        expected = [f"element 'A': link ./escape resolves outside the repository ({self.outside})"]
        assert problems == expected, f"problems {problems!r}, expected {expected!r}"


class TestJudge:
    """The verdict over built models and trees."""

    @pytest.fixture(autouse=True)
    def setup(self, capsys: pytest.CaptureFixture[str]):
        """Bind the capture fixture to the test.

        Args:
            capsys: The pytest fixture capturing stdout and stderr.
        """
        self.capsys = capsys

    def judge(self, model_: trace.Model, tree_: trace.Tree, problems: Sequence[str] = ()) -> Outcome:
        """Run `judge` and capture what it printed.

        Args:
            model_: The model to judge.
            tree_: The requirements tree to judge against.
            problems: The link problems to pass to `judge`.

        Returns:
            The code and captured output.
        """
        code = trace.judge(model_, tree_, problems)
        captured = self.capsys.readouterr()
        return Outcome(code, captured.out, captured.err)

    def assert_fails_with_stderr(self, verdict: Outcome, expected_err: str) -> None:
        """Assert a verdict failed with exactly this stderr and no stdout.

        Args:
            verdict: The verdict returned by `judge`.
            expected_err: The stderr the verdict must carry.
        """
        assert verdict.code == 1, f"returned {verdict.code}, expected 1; stderr {verdict.err!r}"
        assert verdict.out == "", f"stdout carried {verdict.out!r}, expected nothing"
        assert verdict.err == expected_err, f"stderr {verdict.err!r}, expected {expected_err!r}"

    @pytest.mark.parametrize(("model_", "tree_", "guard_line"), GUARDS)
    def test_a_guard_prints_its_line_alone_and_drops_the_collected_problems(
        self, model_: trace.Model, tree_: trace.Tree, guard_line: str
    ):
        """A guard prints its line alone and drops the collected problems.

        Args:
            model_: The model to judge.
            tree_: The requirements tree to judge against.
            guard_line: The guard's line, the only stderr output.
        """
        verdict = self.judge(model_, tree_, (GONE,))

        self.assert_fails_with_stderr(verdict, guard_line)

    @pytest.mark.parametrize(("tag", "applied_to", "extra_items", "problem"), TAG_ARMS)
    def test_each_tag_arm_reports_its_problem_and_nothing_else(
        self, tag: str, applied_to: list[str], extra_items: tuple[trace.Item, ...], problem: str
    ):
        """Each tag arm reports its problem and nothing else.

        Args:
            tag: The tag.
            applied_to: The subjects the tag is applied to.
            extra_items: Items added to the base tree.
            problem: The problem line the tag must produce.
        """
        applied = tagged(tag, *applied_to)
        model_ = model(applied=applied, declared={*applied, tag})

        verdict = self.judge(model_, tree(*extra_items))

        self.assert_fails_with_stderr(verdict, f"arch: 1 tag(s) do not resolve:\n  {problem}\n")

    @pytest.mark.parametrize(("extra_items", "expected_code", "expected_err"), TREE_ARMS)
    def test_each_tree_arm_reports_or_passes(
        self, extra_items: tuple[trace.Item, ...], expected_code: int, expected_err: str
    ):
        """Each tree arm reports or passes.

        Args:
            extra_items: Items added to the base tree.
            expected_code: The exit code the verdict must carry.
            expected_err: The stderr the verdict must carry.
        """
        verdict = self.judge(model(), tree(*extra_items))

        assert verdict.code == expected_code, f"returned {verdict.code}, expected {expected_code}"
        assert verdict.err == expected_err, f"stderr {verdict.err!r}, expected {expected_err!r}"

    @pytest.mark.parametrize(("model_", "tree_", "link_problems", "expected_err"), REPORTS)
    def test_the_reports_come_in_full_and_in_order(
        self, model_: trace.Model, tree_: trace.Tree, link_problems: tuple[str, ...], expected_err: str
    ):
        """The reports come in full and in order.

        Args:
            model_: The model to judge.
            tree_: The requirements tree to judge against.
            link_problems: The link problems passed to `judge`.
            expected_err: The stderr the verdict must carry.
        """
        verdict = self.judge(model_, tree_, link_problems)

        self.assert_fails_with_stderr(verdict, expected_err)

    @pytest.mark.parametrize(("model_", "tree_", "expected_out"), SUCCESS_LINES)
    def test_a_passing_run_prints_the_three_success_lines(
        self, model_: trace.Model, tree_: trace.Tree, expected_out: str
    ):
        """A passing run prints the three success lines.

        Args:
            model_: The model to judge.
            tree_: The requirements tree to judge against.
            expected_out: The stdout the verdict must carry.
        """
        verdict = self.judge(model_, tree_)

        assert verdict.code == 0, f"returned {verdict.code}; stderr {verdict.err!r}"
        assert verdict.err == "", f"stderr carried {verdict.err!r}, expected nothing"
        assert verdict.out == expected_out, f"stdout {verdict.out!r}, expected {expected_out!r}"


class TestAgainstTheRealLikeC4:
    """Runs in-process against the real LikeC4, on a copy of the valid repository."""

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

    def test_the_real_export_reads_into_the_expected_model(self) -> None:
        """T10 T11 T12 T13 P07 P13 T27 G04.

        A tag on each of the four subject kinds, one identifier on two subjects, two on one, an untagged
        relationship, a declared-unused tag, links on all five kinds, a tag that sits only on a view and so is
        declared but applied to nothing, and an untitled tagged relationship, which is named by its key.
        """
        model_dir = self.tmp_path / "model"
        model_dir.mkdir()
        (model_dir / "model.likec4").write_text(EXPORT_MODEL)
        export = self.tmp_path / "export.json"
        likec4.run("export", "json", str(model_dir), "-o", str(export))

        exported = json.loads(export.read_text())
        untitled_key = next(
            key for key, relation in exported["relations"].items() if "SRS002" in relation.get("tags", [])
        )

        read = trace.read_model(exported)

        assert read == trace.Model(
            element_count=2,
            declared=frozenset({"SYS001", "SYS002", "SRS001", "SRS002", "SRS003", "SYS099", "SYS777"}),
            applied={
                "SYS001": ["element 'A'", "deployment element 'Prod'"],
                "SYS002": ["element 'A'"],
                "SRS001": ["relationship 'uses'"],
                "SRS002": [f"relationship '{untitled_key}'"],
                "SRS003": ["deployment relationship 'replicates'"],
            },
            subject_count=8,
            tagged_subject_count=5,
            links=(
                trace.Link("element 'A'", "./in-element", "in-element"),
                trace.Link("relationship 'uses'", "../out-relation", (self.tmp_path / "out-relation").as_uri()),
                trace.Link("deployment element 'Prod'", "./in-node", "in-node"),
                trace.Link("deployment relationship 'replicates'", "./in-replicates", "in-replicates"),
                trace.Link("view 'Overview'", "./in-view", "in-view"),
            ),
        ), f"read {read!r}"

    def test_a_clean_repository_passes(self) -> None:
        """T09: the model as it stands passes, and the index is unaffected."""
        before = self.repo.run("git", "ls-files", "-s")

        code = trace.main(self.repo.root)

        out = self.capfd.readouterr().out
        assert code == 0, f"the stage returned {code}, expected 0"
        assert [line for line in out.splitlines() if line.startswith("arch: ")] == [
            "arch: architecture → requirements holds: 2 tag application(s) on 2 of 3 "
            "element(s) and relationship(s), naming 2 accepted item(s).",
            "arch: requirements → architecture holds: all 2 accepted, active item(s) in an "
            "obliging tier are tagged, of 3 item(s) in the tree — 0 proposed, 0 retired and 1 "
            "verification item(s) are outside the population.",
            "arch: architecture links hold: 2 path link(s) resolve inside the repository.",
        ], f"stdout {out!r}"
        assert self.repo.run("git", "ls-files", "-s") == before, "the stage changed the index"

    @pytest.mark.parametrize(("prepare", "line"), TRACE_STAGE_FAILURES)
    def test_a_model_the_export_cannot_judge_fails_with_its_line_and_no_verdict(
        self, prepare: Callable[[FixtureRepo], None], line: str
    ):
        """A model the export cannot judge fails with its line and no verdict.

        Args:
            prepare: Puts the fixture repository into the state under test.
            line: The line stderr must contain.
        """
        prepare(self.repo)

        code = trace.main(self.repo.root)

        captured = self.capfd.readouterr()
        assert code == 1, f"the stage returned {code}, expected 1"
        assert line in captured.err, f"stderr lacks {line!r}: {captured.err!r}"
        assert "holds" not in captured.out, f"stdout carried a success line: {captured.out!r}"
        assert "tag(s)" not in captured.err + captured.out, "a broken model was judged"
