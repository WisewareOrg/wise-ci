"""Specifies the SARIF edits the runner's `--codeql-sarif` applies to a CodeQL leg's analysis."""

import copy
from pathlib import Path
from typing import Any

import pytest

from wise_ci import _sarif
from wise_ci._testing.sarif import document, result

TRACKED = frozenset({"src/a.py", "src/b.py", "a b.py"})
NOT_EXTRACTED = "wise-ci/cpp/not-extracted"
SCOPED_RULE = "wise-ci/fprime/implicit-this"
FLIGHT_FILES = frozenset({"flight/a.cpp"})


class TestLoad:
    """`_sarif.load` over files on disk."""

    @pytest.mark.parametrize(
        "text",
        [
            pytest.param("{not json", id="not-json"),
            pytest.param('{"runs": 1}', id="runs-not-a-list"),
            pytest.param('{"runs": [{"tool": {}}]}', id="a-run-with-no-results-list"),
        ],
    )
    def test_a_document_that_is_not_sarif_is_refused_naming_the_path(self, tmp_path: Path, text: str) -> None:
        """Text that is not JSON, `runs` that is not a list, or a run with no `results` list raises `SarifError`.

        Args:
            tmp_path: The case's temporary directory.
            text: The file's content.
        """
        path = tmp_path / "actions.sarif"
        path.write_text(text)

        with pytest.raises(_sarif.SarifError) as refused:
            _sarif.load(path)

        assert refused.value.path == str(path), f"the error named {refused.value.path!r}, expected {str(path)!r}"
        assert refused.value.cause, "the error carried no cause"


class TestDropUntracked:
    """`_sarif.drop_untracked` over constructed documents, observed as the mapping and the count it returns."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Name the repository root the results' paths are read against.

        Args:
            tmp_path: The case's temporary directory, the root.
        """
        self.root = tmp_path

    def drop(self, sarif: dict[str, Any]) -> int:
        """Drop the results outside `TRACKED`.

        Args:
            sarif: The document, edited in place.

        Returns:
            The count `drop_untracked` returned.
        """
        return _sarif.drop_untracked(sarif, tracked=TRACKED, root=self.root)

    def test_a_result_in_a_tracked_file_is_kept(self) -> None:
        """A result whose primary location is a tracked file stays."""
        sarif = document([result("src/a.py")])

        dropped = self.drop(sarif)

        assert dropped == 0, f"{dropped} results were dropped, expected 0"
        assert sarif == document([result("src/a.py")]), f"the document was {sarif}"

    def test_a_result_in_an_untracked_file_is_dropped_and_counted(self) -> None:
        """A result whose primary location is not a tracked file is removed and counted."""
        sarif = document([result("src/a.py", "kept"), result("src/new.py", "gone")])

        dropped = self.drop(sarif)

        assert dropped == 1, f"{dropped} results were dropped, expected 1"
        assert sarif == document([result("src/a.py", "kept")]), f"the document was {sarif}"

    def test_each_run_is_filtered(self) -> None:
        """Results across two runs are each filtered, and the count is their total."""
        sarif = document([result("src/a.py"), result("x.py")], [result("y.py"), result("src/b.py")])

        dropped = self.drop(sarif)

        assert dropped == 2, f"{dropped} results were dropped, expected 2"
        assert sarif == document([result("src/a.py")], [result("src/b.py")]), f"the document was {sarif}"

    def test_a_relative_uri_under_the_source_root_is_a_repository_path(self) -> None:
        """A relative URI with `uriBaseId` `%SRCROOT%` is matched by its repository path."""
        kept = [result("src/a.py", base="%SRCROOT%"), result("a%20b.py", base="%SRCROOT%")]
        sarif = document([*kept, result("src/new.py", base="%SRCROOT%")])

        dropped = self.drop(sarif)

        assert dropped == 1, f"{dropped} results were dropped, expected 1"
        assert sarif == document(kept), f"the document was {sarif}"

    def test_every_other_member_of_the_document_is_unchanged(self) -> None:
        """The tool, its rules and the invocations are left as they were."""
        sarif = document([result("src/new.py")])
        before = copy.deepcopy(sarif)

        self.drop(sarif)

        assert sarif["runs"][0]["tool"] == before["runs"][0]["tool"], f"the tool became {sarif['runs'][0]['tool']}"
        assert sarif["runs"][0]["invocations"] == before["runs"][0]["invocations"], "the invocations changed"
        assert sarif["version"] == before["version"], "the version changed"

    def test_a_document_with_no_results_is_returned_unchanged(self) -> None:
        """With no results nothing is dropped and the document stays."""
        sarif = document([])

        dropped = self.drop(sarif)

        assert dropped == 0, f"{dropped} results were dropped, expected 0"
        assert sarif == document([]), f"the document was {sarif}"

    def test_a_result_with_no_location_is_kept_and_not_counted(self) -> None:
        """A result with no `locations` stays, since nothing shows it outside tracked code."""
        sarif = document([result(None)])

        dropped = self.drop(sarif)

        assert dropped == 0, f"{dropped} results were dropped, expected 0"
        assert sarif == document([result(None)]), f"the document was {sarif}"

    def test_a_result_whose_location_names_an_index_and_no_uri_is_kept_and_not_counted(self) -> None:
        """A primary `artifactLocation` holding `index` and no `uri` stays, since it names no untracked file."""
        sarif = document([result("src/a.py")])
        sarif["runs"][0]["results"][0]["locations"][0]["physicalLocation"]["artifactLocation"] = {"index": 0}
        before = copy.deepcopy(sarif)

        dropped = self.drop(sarif)

        assert dropped == 0, f"{dropped} results were dropped, expected 0"
        assert sarif == before, f"the document was {sarif}"

    @pytest.mark.parametrize(
        ("uri", "kept"),
        [
            pytest.param("file://{root}/src/a.py", True, id="under-the-root"),
            pytest.param("file:///elsewhere/src/a.py", False, id="outside-the-root"),
            pytest.param("file://localhost{root}/src/a.py", True, id="localhost-authority-under-the-root"),
            pytest.param("file://elsewhere{root}/src/a.py", False, id="another-host-under-the-same-path"),
            pytest.param("file://{root}/a%20b.py", True, id="an-escaped-space-in-a-tracked-name"),
        ],
    )
    def test_a_file_uri_is_a_repository_path_only_under_the_root(self, uri: str, kept: bool) -> None:
        """A `file:` URI on this host under the root is matched by its relative path; any other is untracked.

        Args:
            uri: The result's URI, with `{root}` the repository root.
            kept: Whether the result stays.
        """
        located = uri.format(root=self.root)
        sarif = document([result(located)])

        dropped = self.drop(sarif)

        assert dropped == (0 if kept else 1), f"{dropped} results were dropped for {located}"
        assert sarif == document([result(located)] if kept else []), f"the document was {sarif}"


class TestAddNotAnalysed:
    """`_sarif.add_not_analysed` over constructed documents, observed as the mapping and the count it returns."""

    def entry(self, path: str) -> "_sarif.NotAnalysed":
        """Build the entry for one file.

        Args:
            path: The file's repository-relative path.

        Returns:
            The entry, its message the design's words.
        """
        return _sarif.NotAnalysed(path, NOT_EXTRACTED, f"{path} was not analysed: CodeQL did not extract it")

    def test_one_entry_adds_one_result_at_line_1_and_one_error_rule_the_result_points_at(self) -> None:
        """The result is at line 1; the driver gains an `error` rule, with no security tag, which it points at."""
        sarif = document([])

        added = _sarif.add_not_analysed(sarif, files=[self.entry("a.cpp")])

        run = sarif["runs"][0]
        rules = run["tool"]["driver"]["rules"]
        (found,) = run["results"]
        location = found["locations"][0]["physicalLocation"]
        assert added == 1, f"{added} was returned, expected 1"
        assert (found["ruleId"], found["message"]["text"]) == (NOT_EXTRACTED, self.entry("a.cpp").message), (
            f"result {found}"
        )
        assert (location["artifactLocation"]["uri"], location["region"]["startLine"]) == ("a.cpp", 1), f"at {location}"
        assert rules[found["rule"]["index"]]["id"] == NOT_EXTRACTED, f"the result points at {found['rule']} in {rules}"
        assert rules[found["rule"]["index"]]["properties"]["problem.severity"] == "error", f"the rule is {rules}"
        assert "security" not in rules[found["rule"]["index"]]["properties"].get("tags", []), f"the rule is {rules}"
        assert "extensions" not in run["tool"], f"the tool was {run['tool']}"

    def test_two_entries_of_one_rule_add_one_rule_and_two_results(self) -> None:
        """The rule is appended once, however many files carry it."""
        sarif = document([])
        before = len(sarif["runs"][0]["tool"]["driver"]["rules"])

        added = _sarif.add_not_analysed(sarif, files=[self.entry("a.cpp"), self.entry("b.cpp")])

        run = sarif["runs"][0]
        rules = run["tool"]["driver"]["rules"]
        assert added == 2, f"{added} was returned, expected 2"
        assert [found["id"] for found in rules].count(NOT_EXTRACTED) == 1 and len(rules) == before + 1, f"rules {rules}"
        assert len(run["results"]) == 2, f"results {run['results']}"
        assert {found["rule"]["index"] for found in run["results"]} == {len(rules) - 1}, f"results {run['results']}"

    def test_an_empty_collection_changes_nothing(self) -> None:
        """No entry leaves the document as it was and returns 0."""
        sarif = document([result("a.cpp")])
        before = copy.deepcopy(sarif)

        added = _sarif.add_not_analysed(sarif, files=[])

        assert added == 0, f"{added} was returned, expected 0"
        assert sarif == before, f"the document was {sarif}"


class TestDropOutOfScope:
    """`_sarif.drop_out_of_scope` over constructed documents, observed as the mapping and the count it returns."""

    @pytest.mark.parametrize(
        ("uri", "rule", "kept"),
        [
            pytest.param("test/b.cpp", SCOPED_RULE, False, id="a-scoped-rule-outside-the-files-is-dropped"),
            pytest.param("flight/a.cpp", SCOPED_RULE, True, id="a-scoped-rule-inside-the-files-is-kept"),
            pytest.param("test/b.cpp", "cpp/jsf/av-rule-3", True, id="another-rule-outside-the-files-is-kept"),
            pytest.param(None, SCOPED_RULE, True, id="a-scoped-rule-with-no-location-is-kept"),
        ],
    )
    def test_only_a_result_of_the_scoped_rules_outside_the_files_is_dropped_and_counted(
        self, uri: str | None, rule: str, kept: bool
    ) -> None:
        """A result goes only when its rule has the prefix and its file is not flight code.

        Args:
            uri: The result's repository-relative path, none for a result with no location.
            rule: The result's `ruleId`.
            kept: Whether the result stays.
        """
        sarif = document([result(uri, rule)])

        dropped = _sarif.drop_out_of_scope(sarif, scope=_sarif.Scope("wise-ci/fprime/", FLIGHT_FILES))

        assert dropped == (0 if kept else 1), f"{dropped} results were dropped for {rule} at {uri}"
        assert sarif == document([result(uri, rule)] if kept else []), f"the document was {sarif}"
