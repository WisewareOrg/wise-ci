"""Specifies `branch`, which enforces the organization's branch process (PROC-001 to PROC-008 and PROC-010).

The process is stated once in WisewareOrg/.github PROCESS.md. The pull request comes from the event payload at
`GITHUB_EVENT_PATH` and the GitHub API from `_testing.github.GithubMock`, which answers the issue, pull request and
GraphQL calls from a table. Every case asserts the verdict. A failure also asserts a message substring: the `PROC-NNN`
tag of the rule violated, and the check's own words where they tell apart two failures of one tag (for example "does
not exist" against "is a pull request, not an issue" under PROC-003). A fault of the check's own, where a read cannot
be completed, asserts `NOT_JUDGED` and the plain `branch: <message>` form with no PROC tag; a non-200 status for a
lookup is `NOT_JUDGED` with the PROC tag of the rule the lookup serves.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple

import pytest

from wise_ci._runner import Verdict
from wise_ci._testing.github import Reply, install, merge_group_event, pull_request_event, reply, write_event
from wise_ci.branch import check

REPO = "WisewareOrg/wise-ci"
BASE_BRANCH = "main"
API = f"https://api.github.com/repos/{REPO}"
GRAPHQL_URL = "https://api.github.com/graphql"
TOKEN = "test-token-abc123"  # noqa: S105 -- a fixture value, never a real credential
BRANCH = "task_42-sample_name"
ISSUE_URL = f"{API}/issues/42"
PULL_URL = f"{API}/pulls/7"

NON_CONFORMING_BRANCHES = [
    "nodashes",
    "task-87-name",
    "feature_87-name",
    "task_0-name",
    "task_087-name",
    "task_87-Name",
    "task_87-name_",
    "task_87--name",
    "task_87-",
    "task_-name",
    "module_5-x",  # not one of the built-in types, so also a PROC-010 violation
]


EXEMPTION_CASES = [
    pytest.param("trunk", "trunk", Verdict.PASSED, (), id="default-branch-not-named-main"),
    pytest.param("main", "trunk", Verdict.FAILED, ("PROC-001",), id="main-not-exempt-when-default-is-trunk"),
    pytest.param("renovate/x", "main", Verdict.PASSED, (), id="renovate-prefix"),
    pytest.param("dependabot/npm_and_yarn/x", "main", Verdict.PASSED, (), id="dependabot-prefix"),
    pytest.param("snyk/x", "main", Verdict.FAILED, ("PROC-001",), id="other-bot-prefix-not-exempt"),
    pytest.param("", "main", Verdict.FAILED, ("PROC-001",), id="empty-head-ref"),
    pytest.param("", "", Verdict.FAILED, ("PROC-001",), id="empty-head-ref-not-exempt-as-empty-default-branch"),
]


class Case(NamedTuple):
    """One pull request's lookups and what the check must make of them.

    Attributes:
        verdict: The verdict `main` must return.
        needles: The substrings standard error must hold.
        head_ref: The pull request's head branch.
        issue: Overrides of the conforming issue lookup.
        pull: Overrides of the conforming pull request lookup.
        graphql: Overrides of the conforming GraphQL lookup.
        replies: Answers that replace the built ones, by URL.
        token: The `GITHUB_TOKEN`, or None for none.
    """

    verdict: Verdict
    needles: tuple[str, ...] = ()
    head_ref: str = BRANCH
    issue: Mapping[str, Any] = {}  # noqa: RUF012 -- read only, never mutated
    pull: Mapping[str, Any] = {}  # noqa: RUF012
    graphql: Mapping[str, Any] = {}  # noqa: RUF012
    replies: Mapping[str, Reply] = {}  # noqa: RUF012
    token: str | None = TOKEN


OTHER_REPO = "OtherOrg/other-repo"
PARENT_OF_ANCHOR = {"number": 10, "repository": {"nameWithOwner": REPO}}

RULE_CASES = [
    # The four type names are a deliberate pin of the types PROC-010 allows, not read from the check.
    pytest.param(Case(Verdict.PASSED, issue={"labels": (kind,)}, head_ref=f"{kind}_42-sample_name"), id=f"{kind}-type")
    for kind in ("task", "bug", "design", "process")
] + [
    pytest.param(Case(Verdict.PASSED), id="fully-conforming"),
    # PROC-003
    pytest.param(
        Case(Verdict.FAILED, ("PROC-003", "does not exist"), replies={ISSUE_URL: reply(None, 404)}),
        id="issue-not-found",
    ),
    pytest.param(
        Case(Verdict.NOT_JUDGED, ("PROC-003", "GitHub API returned 500"), replies={ISSUE_URL: reply(None, 500)}),
        id="issue-lookup-other-non-200",
    ),
    pytest.param(
        Case(Verdict.FAILED, ("PROC-003", "is a pull request, not an issue"), issue={"pull_request": True}),
        id="issue-number-names-a-pull-request",
    ),
    pytest.param(Case(Verdict.FAILED, ("PROC-003", "not open"), issue={"state": "closed"}), id="closed-issue"),
    pytest.param(
        Case(Verdict.FAILED, ("PROC-003",), issue={"repository": OTHER_REPO}),
        id="issue-transferred-to-another-repository",
    ),
    pytest.param(
        Case(Verdict.PASSED, issue={"repository": "WisewareOrg/Wise-CI"}), id="repository-compared-case-insensitively"
    ),
    # PROC-004
    pytest.param(Case(Verdict.FAILED, ("PROC-004", "is not labeled"), issue={"labels": ()}), id="no-type-label"),
    pytest.param(
        Case(Verdict.FAILED, ("PROC-004", "carries 2 type labels"), issue={"labels": ("task", "design")}),
        id="two-type-labels",
    ),
    pytest.param(Case(Verdict.PASSED, issue={"labels": ("task", "needs-triage")}), id="companion-non-type-label"),
    # PROC-005
    pytest.param(Case(Verdict.FAILED, ("PROC-005", "has no milestone"), issue={"milestone": None}), id="no-milestone"),
    pytest.param(Case(Verdict.FAILED, ("PROC-005",), issue={"milestone": "closed"}), id="closed-milestone"),
    # PROC-006
    pytest.param(
        Case(Verdict.NOT_JUDGED, ("PROC-006", "GitHub API returned 500"), replies={PULL_URL: reply(None, 500)}),
        id="pull-request-lookup-non-200",
    ),
    pytest.param(
        Case(Verdict.NOT_JUDGED, ("PROC-006", "GitHub GraphQL returned 502"), replies={GRAPHQL_URL: reply(None, 502)}),
        id="graphql-non-200",
    ),
    pytest.param(
        Case(
            Verdict.NOT_JUDGED,
            ("PROC-006", "GitHub GraphQL errors"),
            replies={GRAPHQL_URL: reply({"errors": [{"message": "field not found"}]})},
        ),
        id="graphql-errors-field",
    ),
    pytest.param(
        Case(Verdict.FAILED, ("PROC-006", "does not link"), graphql={"closing": ()}), id="not-linked-default-base"
    ),
    pytest.param(
        Case(Verdict.FAILED, ("PROC-006",), pull={"base_ref": "some-integration-branch"}, graphql={"closing": ()}),
        id="not-linked-integration-base",
    ),
    pytest.param(
        Case(Verdict.FAILED, ("PROC-006",), graphql={"closing": ((42, OTHER_REPO),)}), id="linked-in-another-repository"
    ),
    pytest.param(
        Case(Verdict.PASSED, graphql={"closing": ((42, REPO), (999, OTHER_REPO), (13, REPO))}),
        id="linked-alongside-unrelated-links",
    ),
    # PROC-007
    pytest.param(
        Case(Verdict.FAILED, ("PROC-007", "targets the default branch"), graphql={"parent": PARENT_OF_ANCHOR}),
        id="parented-issue-targets-default-branch",
    ),
    # PROC-008
    pytest.param(
        Case(Verdict.FAILED, ("PROC-008", "neither the default branch"), pull={"base_ref": "not-a-conforming-branch"}),
        id="integration-base-not-itself-conforming",
    ),
    pytest.param(
        Case(Verdict.FAILED, ("PROC-008", "has no parent"), pull={"base_ref": "task_10-anchor"}),
        id="integration-base-no-parent",
    ),
    pytest.param(
        Case(
            Verdict.FAILED,
            ("PROC-008", "anchored at"),
            pull={"base_ref": "task_10-anchor"},
            graphql={"parent": {"number": 99, "repository": {"nameWithOwner": REPO}}},
        ),
        id="integration-base-wrong-parent-number",
    ),
    pytest.param(
        Case(
            Verdict.FAILED,
            ("PROC-008",),
            pull={"base_ref": "task_10-anchor"},
            graphql={"parent": {"number": 10, "repository": {"nameWithOwner": OTHER_REPO}}},
        ),
        id="integration-base-parent-in-another-repository",
    ),
    pytest.param(
        Case(Verdict.PASSED, pull={"base_ref": "task_10-anchor"}, graphql={"parent": PARENT_OF_ANCHOR}),
        id="integration-base-correct-parent",
    ),
]

UNREADABLE_PARENT = "a check that reads nothing must not report success"

CHECK_FAULT_CASES = [
    pytest.param(Case(Verdict.NOT_JUDGED, ("branch:", "needs GraphQL auth"), token=None), id="no-token"),
    pytest.param(
        Case(
            Verdict.NOT_JUDGED,
            ("branch:", UNREADABLE_PARENT),
            graphql={"parent": {"databaseId": 10, "repository": {"nameWithOwner": REPO}}},
        ),
        id="parent-keyed-databaseid-instead-of-number",
    ),
    pytest.param(
        Case(Verdict.NOT_JUDGED, ("branch:", UNREADABLE_PARENT), graphql={"parent": {"number": 10}}),
        id="parent-missing-repository-field",
    ),
    pytest.param(
        Case(Verdict.NOT_JUDGED, ("branch:", UNREADABLE_PARENT), graphql={"parent_key": False}),
        id="reply-with-no-parent-key",
    ),
]


class TestBranch:
    """`main` over an event payload and a GitHub API mock, with the environment from `isolated_env`."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
        """Install the GitHub API mock over `_github.request` and name the repository.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
            capsys: Captures what the check prints.
        """
        self.tmp_path = tmp_path
        self.monkeypatch = monkeypatch
        self.capsys = capsys
        self.answers: dict[str, Reply] = {}
        self.github = install(monkeypatch, self.answers)
        monkeypatch.setenv("GITHUB_REPOSITORY", REPO)

    def give_issue(
        self,
        *,
        number: int = 42,
        state: str = "open",
        labels: tuple[str, ...] = ("task",),
        milestone: str | None = "open",
        repository: str = REPO,
        pull_request: bool = False,
    ) -> None:
        """Make the API answer the issue lookup with an issue.

        Args:
            number: The issue's number.
            state: The issue's state.
            labels: The issue's label names.
            milestone: The milestone's state, or None for no milestone.
            repository: The `owner/name` the issue's `repository_url` names.
            pull_request: Whether the issue is really a pull request.
        """
        body: dict[str, object] = {
            "number": number,
            "state": state,
            "labels": [{"name": name} for name in labels],
            "milestone": None if milestone is None else {"state": milestone},
            "repository_url": f"https://api.github.com/repos/{repository}",
        }
        if pull_request:
            body["pull_request"] = {"url": f"{API}/pulls/{number}"}
        self.answers[f"{API}/issues/{number}"] = reply(body)

    def give_pull(self, *, number: int = 7, base_ref: str = BASE_BRANCH) -> None:
        """Make the API answer the pull request lookup, with no `base.repo` since the event names the default branch.

        Args:
            number: The pull request's number.
            base_ref: The pull request's base branch.
        """
        self.answers[f"{API}/pulls/{number}"] = reply({"number": number, "base": {"ref": base_ref}})

    def give_graphql(
        self,
        *,
        closing: tuple[tuple[int, str], ...] = ((42, REPO),),
        parent: Mapping[str, object] | None = None,
        parent_key: bool = True,
    ) -> None:
        """Make the API answer the GraphQL lookup.

        Args:
            closing: The (number, repository) pairs the pull request closes.
            parent: The issue's GraphQL `parent` object, or None for no parent.
            parent_key: Whether the reply's `issue` object carries a `parent` key at all.
        """
        nodes = [{"number": n, "repository": {"nameWithOwner": r}} for n, r in closing]
        issue = {"parent": parent} if parent_key else {}
        body = {"data": {"repository": {"pullRequest": {"closingIssuesReferences": {"nodes": nodes}}, "issue": issue}}}
        self.answers[GRAPHQL_URL] = reply(body)

    def give_conforming_pull_request(
        self,
        *,
        issue: Mapping[str, Any] | None = None,
        pull: Mapping[str, Any] | None = None,
        graphql: Mapping[str, Any] | None = None,
    ) -> None:
        """Make the API answer every lookup as a fully conforming branch's pull request would, less the overrides.

        Args:
            issue: Keyword overrides of `give_issue`.
            pull: Keyword overrides of `give_pull`.
            graphql: Keyword overrides of `give_graphql`.
        """
        self.give_issue(**(issue or {}))
        self.give_pull(**(pull or {}))
        self.give_graphql(**(graphql or {}))

    def run(
        self,
        head_ref: str = BRANCH,
        *,
        default_branch: str = BASE_BRANCH,
        token: str | None = TOKEN,
    ) -> Verdict:
        """Write a `pull_request` event and run `main`.

        Args:
            head_ref: The pull request's head branch.
            default_branch: The repository's default branch.
            token: The `GITHUB_TOKEN`, or None for none.

        Returns:
            What `main` returned.
        """
        write_event(
            self.tmp_path, self.monkeypatch, pull_request_event(head_ref=head_ref, default_branch=default_branch)
        )
        if token is None:
            self.monkeypatch.delenv("GITHUB_TOKEN", raising=False)
        else:
            self.monkeypatch.setenv("GITHUB_TOKEN", token)
        return check.main()

    def run_case(self, case: Case) -> str:
        """Build the case's lookups, run `main` and assert the verdict and the needles.

        Args:
            case: The pull request and what `main` must make of it.

        Returns:
            Standard error.
        """
        self.give_conforming_pull_request(issue=case.issue, pull=case.pull, graphql=case.graphql)
        self.answers.update(case.replies)
        verdict = self.run(case.head_ref, token=case.token)
        return self.assert_verdict(verdict, case.verdict, *case.needles)

    def assert_verdict(self, verdict: Verdict, expected: Verdict, *needles: str) -> str:
        """Assert the verdict is the expected one and standard error holds every needle.

        Args:
            verdict: What `main` returned.
            expected: The verdict `main` must have returned.
            *needles: The substrings standard error must hold.

        Returns:
            Standard error.
        """
        stderr = self.capsys.readouterr().err
        assert verdict == expected, f"verdict was {verdict!r}, expected {expected.name}; stderr: {stderr!r}"
        for needle in needles:
            assert needle in stderr, f"stderr was {stderr!r}, expected it to hold {needle!r}"
        return stderr

    def assert_no_proc_tag(self, stderr: str) -> None:
        """Assert a fault is reported with no PROC tag.

        Args:
            stderr: What the check printed to standard error.
        """
        assert "PROC-" not in stderr, f"stderr was {stderr!r}, expected no PROC tag"

    @pytest.mark.parametrize("branch", NON_CONFORMING_BRANCHES)
    def test_non_conforming_branch_name_fails_before_any_api_call(self, branch: str) -> None:
        """PROC-001: a branch name off the shape fails before any API call.

        Args:
            branch: The branch name.
        """
        verdict = self.run(branch)

        self.assert_verdict(verdict, Verdict.FAILED, "PROC-001")
        assert self.github.calls == [], f"the API was called: {self.github.calls}"

    @pytest.mark.parametrize(("head_ref", "default_branch", "expected", "needles"), EXEMPTION_CASES)
    def test_a_head_ref_is_judged_on_its_name_and_the_default_branch_alone(
        self, head_ref: str, default_branch: str, expected: Verdict, needles: tuple[str, ...]
    ) -> None:
        """PROC-001: the default branch, `renovate/*` and `dependabot/*` are exempt, the rest judged, with no API call.

        Args:
            head_ref: The pull request's head branch.
            default_branch: The event's default branch.
            expected: The verdict `main` must return.
            needles: The substrings standard error must hold.
        """
        verdict = self.run(head_ref, default_branch=default_branch)

        self.assert_verdict(verdict, expected, *needles)
        assert self.github.calls == [], f"the API was called: {self.github.calls}"

    @pytest.mark.parametrize("case", RULE_CASES)
    def test_a_pull_request_is_judged_by_the_process_rules(self, case: Case) -> None:
        """PROC-001, PROC-003 to PROC-008 and PROC-010: a lookup's answer gives its verdict and the rule it names.

        Args:
            case: The pull request's lookups and the verdict and message they must give.
        """
        self.run_case(case)

    @pytest.mark.parametrize("case", CHECK_FAULT_CASES)
    def test_a_read_the_check_cannot_complete_is_not_judged_without_a_proc_tag(self, case: Case) -> None:
        """A missing token, or a `parent` the check cannot read, is its own fault: not judged, no PROC tag.

        Args:
            case: The pull request's lookups and the verdict and message they must give.
        """
        stderr = self.run_case(case)

        self.assert_no_proc_tag(stderr)

    def test_merge_group_event_has_nothing_to_judge(self) -> None:
        """An event with no pull request has nothing to judge and makes no API call."""
        write_event(self.tmp_path, self.monkeypatch, merge_group_event("refs/heads/gh-readonly-queue/main/pr-7-abc"))

        verdict = check.main()

        assert verdict == Verdict.NOTHING_TO_JUDGE, f"verdict was {verdict!r}, expected NOTHING_TO_JUDGE"
        assert self.github.calls == [], f"the API was called: {self.github.calls}"
