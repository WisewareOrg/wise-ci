"""Specifies the shared coverage rules: stated locations, the words of a path and the one decision of test code."""

from pathlib import Path

import pytest

from wise_ci import _coverage
from wise_ci._coverage import FileReach, Unreached
from wise_ci._testing.repo import FixtureRepo, Untracked

PYTHON_NAMES = ("*_test.py", "conftest.py")
# README LANG-17's row: the words that make a path test code.
README_TEST_WORDS = ("mock", "mocks", "test", "tests", "testing", "fixture", "fixtures")


class TestDescribe:
    """`describe`, the one printing form of an unreached finding."""

    @pytest.mark.parametrize(
        ("item", "expected"),
        [
            pytest.param(
                _coverage.Unreached("src/a.py", "absent", ""),
                "src/a.py: absent from the coverage report (not built or not loaded in the measured run)",
                id="absent",
            ),
            pytest.param(_coverage.Unreached("src/a.py", "line", "12"), "src/a.py:12: line not reached", id="line"),
            pytest.param(
                _coverage.Unreached("src/a.py", "branch", "3->5"), "src/a.py: branch 3->5 not taken", id="branch"
            ),
            pytest.param(
                _coverage.Unreached("tests/system/a.py", "system", ""),
                "tests/system/a.py: a system-tier file ran in the measured run",
                id="system",
            ),
        ],
    )
    def test_each_kind_of_finding_has_its_one_line(self, item: _coverage.Unreached, expected: str) -> None:
        """A finding prints as SD section 7.11 writes its kind.

        Args:
            item: The finding.
            expected: Its line.
        """
        found = _coverage.describe(item)

        assert found == expected, f"describe({item!r}) was {found!r}, expected {expected!r}"


class TestWords:
    """`words` over a path."""

    @pytest.mark.parametrize(
        ("path", "expected"),
        [
            pytest.param("a/b.c_d-e", ("a", "b", "c", "d", "e"), id="split-at-slash-dot-underscore-and-hyphen"),
            pytest.param("MockClock.hpp", ("mock", "clock", "hpp"), id="split-before-an-upper-case-after-a-lower-case"),
            pytest.param("HTTPTest.cpp", ("httptest", "cpp"), id="not-split-inside-an-upper-case-run"),
            pytest.param("Tests/X.py", ("tests", "x", "py"), id="every-word-lower-cased"),
            pytest.param(
                "wise_ci/_testing/repo.py", ("wise", "ci", "testing", "repo", "py"), id="empty-words-are-dropped"
            ),
        ],
    )
    def test_a_path_is_split_into_its_lower_cased_words(self, path: str, expected: tuple[str, ...]) -> None:
        """A path splits at its separators and before a capital following a lower-case letter, into lower-case words.

        Args:
            path: The path.
            expected: Its words.
        """
        found = _coverage.words(path)

        assert found == expected, f"words({path!r}) was {found!r}, expected {expected!r}"


class TestTestCode:
    """`test_code` over paths with Python's `names`, each row observed as membership of the one path."""

    def is_test_code(self, path: str, product: frozenset[str] = frozenset()) -> bool:
        """Say whether `test_code` counts the one path as test code.

        Args:
            path: The path.
            product: The files under the repository's stated product locations.

        Returns:
            True when the path is in the set `test_code` returns.
        """
        return path in _coverage.test_code({path}, PYTHON_NAMES, product)

    @pytest.mark.parametrize(
        ("path", "product"),
        [
            pytest.param("deep/er/x_test.py", frozenset(), id="a-postfix-anywhere"),
            pytest.param(
                "fixtures/conftest.py",
                frozenset({"fixtures/conftest.py"}),
                id="the-frameworks-file-under-a-product-location",
            ),
        ],
    )
    def test_a_basename_matching_the_names_is_test_code_wherever_it_sits(
        self, path: str, product: frozenset[str]
    ) -> None:
        """A path whose basename matches the language's names is test code, whatever the product locations say.

        Args:
            path: The path.
            product: The files under the stated product locations.
        """
        assert self.is_test_code(path, product), f"{path} was not test code with product {set(product)}"

    @pytest.mark.parametrize("word", README_TEST_WORDS)
    def test_each_test_word_in_a_path_makes_it_test_code(self, word: str) -> None:
        """A file with one of the test words as a word of its path is test code.

        Args:
            word: The test word.
        """
        path = f"pkg/{word}/helper.py"

        assert self.is_test_code(path), f"{path} was not test code"

    @pytest.mark.parametrize(
        "path",
        [
            pytest.param("latest.py", id="test-inside-latest"),
            pytest.param("contest.py", id="test-inside-contest"),
            pytest.param("pytest_plugin.py", id="pytest-is-not-test"),
            pytest.param("canarytest/x.go", id="test-inside-canarytest"),
        ],
    )
    def test_a_test_word_inside_another_word_is_not_test_code(self, path: str) -> None:
        """A path holding `test` only inside a longer word is product code.

        Args:
            path: The path.
        """
        assert not self.is_test_code(path), f"{path} was test code"

    def test_a_path_word_file_under_a_product_location_is_product(self) -> None:
        """A file stated as product code stays product whatever word its path holds."""
        path = "fixtures/plugin.py"

        assert not self.is_test_code(path, frozenset({path})), f"{path} was test code though stated as product"

    def test_a_file_with_no_test_word_is_product(self) -> None:
        """A file with no test word and no matching name is product code."""
        assert not self.is_test_code("src/app.py"), "src/app.py was test code"


class TestLocations:
    """`locations` over a committed fixture repository."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build a repository holding a tracked directory of two files, a file beside it and a Go-only directory.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.seed(
            {
                "tests/system/a.py": "",
                "tests/system/deep/b.py": "",
                "tests/system/untracked.py": Untracked(""),
                "tests/unit.py": "",
                "single.py": "",
                "web/e2e/main.go": "",
                "web/e2e/helper.go": "",
            }
        )
        self.repo.commit()

    def test_a_tracked_directory_gives_its_tracked_files(self) -> None:
        """A directory entry gives every tracked file under it, an untracked one and a sibling left out."""
        found = _coverage.locations(self.repo.root, ["tests/system"])

        assert found == _coverage.Locations(frozenset({"tests/system/a.py", "tests/system/deep/b.py"}), (), ()), (
            f"locations was {found!r}"
        )

    def test_a_file_entry_gives_that_file(self) -> None:
        """A file entry gives that one file."""
        found = _coverage.locations(self.repo.root, ["single.py"])

        assert found == _coverage.Locations(frozenset({"single.py"}), (), ()), f"locations was {found!r}"

    def test_a_directory_holding_only_another_languages_files_gives_those_files(self) -> None:
        """An entry holding only Go files gives them: the language that reads it takes its own."""
        found = _coverage.locations(self.repo.root, ["web/e2e"])

        assert found == _coverage.Locations(frozenset({"web/e2e/main.go", "web/e2e/helper.go"}), (), ()), (
            f"locations was {found!r}"
        )

    def test_no_entries_give_nothing_and_fail_nothing(self) -> None:
        """An empty list gives no files, no failure and no entry not judged."""
        found = _coverage.locations(self.repo.root, [])

        assert found == _coverage.Locations(frozenset(), (), ()), f"locations was {found!r}"

    @pytest.mark.parametrize(
        "entry",
        [
            pytest.param("absent", id="an-absent-entry"),
            pytest.param("empty", id="an-untracked-empty-directory"),
            pytest.param("-rf", id="an-entry-beginning-with-a-hyphen"),
            pytest.param(":(glob)*", id="pathspec-magic"),
        ],
    )
    def test_an_entry_git_cannot_find_tracked_fails_naming_it(self, entry: str) -> None:
        """An absent entry, an untracked empty directory, an option-like entry and pathspec magic each fail, named.

        Args:
            entry: The stated entry.
        """
        (self.repo.root / "empty").mkdir()

        found = _coverage.locations(self.repo.root, [entry])

        assert found.not_judged == (), f"{entry!r} was not judged: {found.not_judged!r}"
        assert len(found.failed) == 1 and entry in found.failed[0], f"failed was {found.failed!r}, expected {entry!r}"

    @pytest.mark.parametrize(
        "entry",
        [
            pytest.param("../outside", id="outside-the-repository"),
            pytest.param("/etc/hostname", id="an-absolute-path"),
        ],
    )
    def test_an_entry_outside_the_repository_is_not_judged_naming_it(self, entry: str) -> None:
        """An entry outside the repository, or absolute, is not judged, and fails nothing.

        Args:
            entry: The stated entry.
        """
        found = _coverage.locations(self.repo.root, [entry])

        assert found.failed == (), f"{entry!r} failed: {found.failed!r}"
        assert len(found.not_judged) == 1 and entry in found.not_judged[0], (
            f"not_judged was {found.not_judged!r}, expected {entry!r}"
        )


class TestUnreached:
    """`unreached` over hand-built reports: which files, lines and branches of the population are not reached."""

    @pytest.mark.parametrize(
        ("report", "population", "system", "expected"),
        [
            pytest.param({"a.go": FileReach({1: 1, 2: 4}, {"1->2": 1})}, ["a.go"], [], (), id="all-above-zero"),
            pytest.param({}, ["a.go"], [], (Unreached("a.go", "absent", ""),), id="file-absent-from-the-report"),
            pytest.param(
                {"a.go": FileReach({1: 1, 7: 0}, {})},
                ["a.go"],
                [],
                (Unreached("a.go", "line", "7"),),
                id="line-at-zero",
            ),
            pytest.param(
                {"a.go": FileReach({}, {"3->5": 0, "3->6": 2})},
                ["a.go"],
                [],
                (Unreached("a.go", "branch", "3->5"),),
                id="branch-at-zero",
            ),
            pytest.param(
                {"a.go": FileReach({3: 1, 4: 0}, {"4->5": 1})},
                ["a.go"],
                [],
                (Unreached("a.go", "line", "4"),),
                id="one-above-beside-a-zero",
            ),
            pytest.param(
                {"a.go": FileReach({1: 1}, {})},
                [],
                ["a.go"],
                (Unreached("a.go", "system", ""),),
                id="system-file-above-zero",
            ),
            pytest.param({"a.go": FileReach({1: 0}, {"1->2": 0})}, [], ["a.go"], (), id="system-file-at-zero"),
            pytest.param(
                {"a.go": FileReach({1: 0}, {})},
                ["b.go"],
                [],
                (Unreached("b.go", "absent", ""),),
                id="report-file-in-neither-set",
            ),
            pytest.param(
                {},
                ["b.go", "a.go"],
                [],
                (Unreached("a.go", "absent", ""), Unreached("b.go", "absent", "")),
                id="empty-report",
            ),
            pytest.param(
                {"b.go": FileReach({1: 0}, {}), "a.go": FileReach({2: 0}, {})},
                ["a.go", "b.go"],
                [],
                (Unreached("a.go", "line", "2"), Unreached("b.go", "line", "1")),
                id="files-out-of-order-in-the-report",
            ),
        ],
    )
    def test_the_population_is_judged_against_the_report(
        self,
        report: dict[str, FileReach],
        population: list[str],
        system: list[str],
        expected: tuple[Unreached, ...],
    ) -> None:
        """Each file of the population absent or holding a count of 0 is reported; a system file above 0 too.

        Args:
            report: The report, file to its counts.
            population: The files that must be reached.
            system: The system-tier files, which must not be.
            expected: What `unreached` returns.
        """
        found = _coverage.unreached(report, population, system)

        assert found == expected, f"unreached was {found}, expected {expected}"

    def test_a_line_and_a_branch_both_at_zero_are_both_reported_lines_first(self) -> None:
        """A line and a branch of one line, both 0: both, the line before the branch, as the report lists them."""
        report = {"a.go": FileReach({5: 0}, {"5->6": 0})}

        found = _coverage.unreached(report, ["a.go"], [])

        assert found == (Unreached("a.go", "line", "5"), Unreached("a.go", "branch", "5->6")), f"unreached was {found}"
