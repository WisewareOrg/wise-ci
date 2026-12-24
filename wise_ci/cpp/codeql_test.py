"""Specifies `cpp`'s CodeQL hooks: the query set against the real CLI, and the review of the analysis's SARIF.

`TestSarifReview` is unit over the seed run's SARIF, captured from CodeQL 2.27.7 at `_testing/captures/cpp/seeds.sarif`:
one run holding the `cpp/baseline/expected-extracted-files` and `cpp/diagnostics/successfully-extracted-files`
notifications and the five `wise-ci/` results. The review reads the tracked C and C++ files of a repository root.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from wise_ci import _testing
from wise_ci._sarif import NotAnalysed, Review, SarifError, Scope
from wise_ci._testing import cpp_project
from wise_ci._testing.repo import FixtureRepo
from wise_ci.cpp import codeql, fixtures

CAPTURE = Path(__file__).resolve().parents[1] / "_testing" / "captures" / "cpp" / "seeds.sarif"
EXTRACTED = "cpp/diagnostics/successfully-extracted-files"
EXPECTED = "cpp/baseline/expected-extracted-files"
NOT_EXTRACTED = "wise-ci/cpp/not-extracted"
FPRIME = "wise-ci/fprime/"
NO_DIAGNOSTICS = "no extracted-files diagnostics"
NO_COMPILE_COMMANDS = "results of F´ rules need [cpp] compile-commands to tell flight code"


def seeds() -> dict[str, Any]:
    """Read the captured SARIF.

    Returns:
        The document.
    """
    document: dict[str, Any] = json.loads(CAPTURE.read_text(encoding="utf-8"))
    return document


def listed(document: dict[str, Any], descriptor: str) -> list[str]:
    """Read the files a notification descriptor lists.

    Args:
        document: The SARIF document.
        descriptor: The notification's descriptor ID.

    Returns:
        The files' repository-relative paths, in the order the run lists them.
    """
    notifications = document["runs"][0]["invocations"][0]["toolExecutionNotifications"]
    return [
        item["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
        for item in notifications
        if item["descriptor"]["id"] == descriptor
    ]


def without_notifications(document: dict[str, Any], descriptor: str) -> dict[str, Any]:
    """Remove every notification of one descriptor.

    Args:
        document: The SARIF document, changed in place.
        descriptor: The notification's descriptor ID.

    Returns:
        The same document.
    """
    invocation = document["runs"][0]["invocations"][0]
    invocation["toolExecutionNotifications"] = [
        item for item in invocation["toolExecutionNotifications"] if item["descriptor"]["id"] != descriptor
    ]
    return document


def without_fprime_results(document: dict[str, Any]) -> dict[str, Any]:
    """Remove every result of a `wise-ci/fprime/` rule.

    Args:
        document: The SARIF document, changed in place.

    Returns:
        The same document.
    """
    run = document["runs"][0]
    run["results"] = [result for result in run["results"] if not result["ruleId"].startswith(FPRIME)]
    return document


def not_extracted(path: str) -> NotAnalysed:
    """Name the entry the review makes for a file CodeQL did not extract.

    Args:
        path: The file's repository-relative path.

    Returns:
        The entry, its rule and message as the design words them.
    """
    return NotAnalysed(path, NOT_EXTRACTED, f"{path} was not analysed: CodeQL did not extract it")


class TestSarifReview:
    """`cpp.codeql.sarif_review(root, sarif)`: the files CodeQL did not extract, and the flight scope."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Make the repository of the extracted files, which a case adds to.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        for path in listed(seeds(), EXTRACTED):
            self.repo.write(path, "")

    @pytest.mark.parametrize(
        "path",
        [
            pytest.param(
                sorted(set(listed(seeds(), EXPECTED)) - set(listed(seeds(), EXTRACTED)))[0],
                id="the-captures-lacking-file",
            ),
            pytest.param("flight/Extra.C", id="a-dot-C-file-codeql-never-extracts"),
        ],
    )
    def test_a_tracked_c_or_cpp_file_the_extracted_list_lacks_is_one_not_analysed_entry(self, path: str) -> None:
        """The file is in `file_set(root)` and in the extracted list's complement: one entry, rule and message whole.

        Args:
            path: The tracked file the extracted list lacks.
        """
        self.repo.write(path, "")

        review = codeql.sarif_review(self.repo.root, seeds())

        assert review.not_analysed == (not_extracted(path),), f"the review was {review!r}"

    def test_a_file_the_extracted_list_lacks_that_is_not_in_the_file_set_is_no_entry(self) -> None:
        """The expected list names `flight/Unextracted.cpp`, which the repository does not track: no entry."""
        review = codeql.sarif_review(self.repo.root, seeds())

        assert review.not_analysed == (), f"the review was {review!r}"

    def test_no_extracted_list_is_refused_with_no_path(self) -> None:
        """Without the `successfully-extracted-files` diagnostics every file would read as not analysed."""
        document = without_notifications(seeds(), EXTRACTED)

        with pytest.raises(SarifError) as raised:
            codeql.sarif_review(self.repo.root, document)

        assert (raised.value.path, raised.value.cause) == (None, NO_DIAGNOSTICS), f"raised {raised.value!r}"

    def test_no_expected_list_raises_nothing(self) -> None:
        """The review does not read the baseline's expected list."""
        document = without_notifications(seeds(), EXPECTED)

        review = codeql.sarif_review(self.repo.root, document)

        assert isinstance(review, Review), f"the review was {review!r}"

    @pytest.mark.parametrize("fprime_result", [True, False], ids=["a-result-of-an-fprime-rule", "no-such-result"])
    def test_a_repository_naming_no_compile_commands_refuses_a_result_of_an_fprime_rule_and_otherwise_has_no_scope(
        self, fprime_result: bool
    ) -> None:
        """Flight code cannot be told without `[cpp] compile-commands`: an F´ result refuses, none leaves no scope.

        Args:
            fprime_result: Whether the SARIF holds a result of a `wise-ci/fprime/` rule.
        """
        document = seeds() if fprime_result else without_fprime_results(seeds())

        if fprime_result:
            with pytest.raises(SarifError) as raised:
                codeql.sarif_review(self.repo.root, document)
            assert (raised.value.path, raised.value.cause) == (None, NO_COMPILE_COMMANDS), f"raised {raised.value!r}"
        else:
            review = codeql.sarif_review(self.repo.root, document)
            assert review.scope is None, f"the review was {review!r}"

    def test_over_the_prepared_builder_the_scope_is_the_fprime_prefix_and_the_builders_flight_files(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The flight files are `deps.flight`'s over the project's compile database, which `FLIGHT_FILES` names once.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
        """
        repo = FixtureRepo(tmp_path / "prepared")
        fixtures.build_valid(repo)
        cpp_project.assert_toolchain()
        repo.commit()
        cpp_project.Compiled(repo).prepare()
        monkeypatch.chdir(repo.root)
        _testing.set_environ(monkeypatch, repo.env)

        review = codeql.sarif_review(repo.root, seeds())

        assert review.scope == Scope(FPRIME, cpp_project.FLIGHT_FILES), f"the review was {review!r}"
