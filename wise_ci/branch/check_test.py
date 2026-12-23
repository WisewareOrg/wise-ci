"""Specifies `branch`, which enforces the organization's branch process (PROC-001 to PROC-008 and PROC-010).

The process is stated once in WisewareOrg/.github PROCESS.md. The pull request comes from the event payload at
`GITHUB_EVENT_PATH` and the GitHub API from `_testing.github.GithubMock`, which answers the issue, pull request and
GraphQL calls from a table. Every failure case asserts the `FAILED` verdict, except the cases where a read cannot be
completed, which assert `NOT_JUDGED`. Each asserts either a `PROC-NNN` substring (the requirement enforced) or, for a
fault that is no contributor's violation, the plain `branch: <message>` form with no PROC tag. Message text beyond the
PROC-NNN substring is asserted only where the process pins it.
"""

import json
from email.message import Message
from pathlib import Path

import pytest

from wise_ci import _github
from wise_ci._runner import Verdict
from wise_ci._testing.github import GithubMock
from wise_ci.branch import check

REPO = "WisewareOrg/wise-ci"
BASE_BRANCH = "main"
API = f"https://api.github.com/repos/{REPO}"
GRAPHQL_URL = "https://api.github.com/graphql"
TOKEN = "test-token-abc123"  # noqa: S105 -- a fixture value, never a real credential
BRANCH = "task_42-sample_name"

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
        self.answers: dict[str, tuple[int, Message, object]] = {}
        self.github = GithubMock(self.answers)
        monkeypatch.setattr(_github, "request", self.github.request)
        monkeypatch.setenv("GITHUB_REPOSITORY", REPO)

    def answer(self, url: str, status: int, body: object) -> None:
        """Make the API answer a URL.

        Args:
            url: The URL answered.
            status: The reply's status.
            body: The reply's parsed body.
        """
        self.answers[url] = (status, Message(), body)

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
        self.answer(f"{API}/issues/{number}", 200, body)

    def give_pull(self, *, number: int = 7, base_ref: str = BASE_BRANCH) -> None:
        """Make the API answer the pull request lookup, with no `base.repo` since the event names the default branch.

        Args:
            number: The pull request's number.
            base_ref: The pull request's base branch.
        """
        self.answer(f"{API}/pulls/{number}", 200, {"number": number, "base": {"ref": base_ref}})

    def give_graphql(
        self, *, closing: tuple[tuple[int, str], ...] = (), parent: dict[str, object] | None = None
    ) -> None:
        """Make the API answer the GraphQL lookup.

        Args:
            closing: The (number, repository) pairs the pull request closes.
            parent: The issue's GraphQL `parent` object, or None for no parent.
        """
        nodes = [{"number": n, "repository": {"nameWithOwner": r}} for n, r in closing]
        body = {
            "data": {
                "repository": {
                    "pullRequest": {"closingIssuesReferences": {"nodes": nodes}},
                    "issue": {"parent": parent},
                }
            }
        }
        self.answer(GRAPHQL_URL, 200, body)

    def give_conforming_pull_request(self, *, labels: tuple[str, ...] = ("task",)) -> None:
        """Make the API answer every lookup as a fully conforming branch's pull request would.

        Args:
            labels: The issue's label names.
        """
        self.give_issue(labels=labels)
        self.give_pull(base_ref=BASE_BRANCH)
        self.give_graphql(closing=((42, REPO),), parent=None)

    def write_event(self, event: dict[str, object]) -> None:
        """Write the event payload and point `GITHUB_EVENT_PATH` at it.

        Args:
            event: The payload.
        """
        path = self.tmp_path / "event.json"
        path.write_text(json.dumps(event))
        self.monkeypatch.setenv("GITHUB_EVENT_PATH", str(path))

    def run(
        self,
        head_ref: str = BRANCH,
        *,
        default_branch: str = BASE_BRANCH,
        number: int = 7,
        token: str | None = TOKEN,
    ) -> Verdict:
        """Write a `pull_request` event and run `main`.

        Args:
            head_ref: The pull request's head branch.
            default_branch: The repository's default branch.
            number: The pull request's number.
            token: The `GITHUB_TOKEN`, or None for none.

        Returns:
            What `main` returned.
        """
        self.write_event(
            {
                "pull_request": {"number": number, "head": {"ref": head_ref, "sha": "0" * 40}},
                "repository": {"default_branch": default_branch},
            }
        )
        if token is None:
            self.monkeypatch.delenv("GITHUB_TOKEN", raising=False)
        else:
            self.monkeypatch.setenv("GITHUB_TOKEN", token)
        return check.main()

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

    # PROC-001 (branch name shape) and PROC-010 (the ticket-type set the shape is built from)

    @pytest.mark.parametrize("branch", NON_CONFORMING_BRANCHES)
    def test_non_conforming_branch_name_fails_before_any_api_call(self, branch: str) -> None:
        """PROC-001: a branch name off the shape fails before any API call.

        Args:
            branch: The branch name.
        """
        verdict = self.run(branch)

        self.assert_verdict(verdict, Verdict.FAILED, "PROC-001")
        assert self.github.calls == [], f"the API was called: {self.github.calls}"

    @pytest.mark.parametrize("branch_type", ["task", "bug", "design", "process"])
    def test_each_builtin_ticket_type_is_an_accepted_shape(self, branch_type: str) -> None:
        """PROC-001 accepts a conforming name for each of PROC-010's four ticket types, each labelled so.

        Args:
            branch_type: The ticket type, as the branch's prefix and the pull request's label.
        """
        self.give_conforming_pull_request(labels=(branch_type,))

        verdict = self.run(f"{branch_type}_42-sample_name")

        assert verdict == Verdict.PASSED, f"verdict was {verdict!r}, expected PASSED"

    # PROC-001 (exemptions)

    def test_default_branch_is_exempt_even_when_not_named_main(self) -> None:
        """PROC-001: the exemption follows the event's default branch, not a hardcoded `main`."""
        verdict = self.run("trunk", default_branch="trunk")

        assert verdict == Verdict.PASSED, f"verdict was {verdict!r}, expected PASSED"
        assert self.github.calls == [], f"the API was called: {self.github.calls}"

    def test_main_is_not_exempt_when_default_branch_is_not_main(self) -> None:
        """PROC-001: `main` gets no special treatment when the default branch is another name."""
        verdict = self.run("main", default_branch="trunk")

        self.assert_verdict(verdict, Verdict.FAILED, "PROC-001")

    def test_renovate_prefixed_branch_is_exempt(self) -> None:
        """PROC-001: a `renovate/` branch is exempt whatever its shape."""
        verdict = self.run("renovate/x")

        assert verdict == Verdict.PASSED, f"verdict was {verdict!r}, expected PASSED"
        assert self.github.calls == [], f"the API was called: {self.github.calls}"

    def test_dependabot_prefixed_branch_is_exempt(self) -> None:
        """PROC-001: a `dependabot/` branch is exempt whatever its shape."""
        verdict = self.run("dependabot/npm_and_yarn/x")

        assert verdict == Verdict.PASSED, f"verdict was {verdict!r}, expected PASSED"
        assert self.github.calls == [], f"the API was called: {self.github.calls}"

    def test_other_bot_prefixed_branch_is_not_exempt(self) -> None:
        """PROC-001: only the default branch, `renovate/*` and `dependabot/*` are exempt."""
        verdict = self.run("snyk/x")

        self.assert_verdict(verdict, Verdict.FAILED, "PROC-001")

    # PROC-003 (open issue, not a pull request, in the same repository)

    def test_issue_not_found_fails(self) -> None:
        """PROC-003: a 404 for the issue lookup fails."""
        self.answer(f"{API}/issues/42", 404, None)

        verdict = self.run()

        self.assert_verdict(verdict, Verdict.FAILED, "PROC-003", "does not exist")

    def test_issue_lookup_other_non_200_is_not_judged(self) -> None:
        """PROC-003: a non-404, non-200 status for the issue lookup is also a lookup the check cannot complete."""
        self.answer(f"{API}/issues/42", 500, None)

        verdict = self.run()

        self.assert_verdict(verdict, Verdict.NOT_JUDGED, "PROC-003", "GitHub API returned 500")

    def test_issue_number_names_a_pull_request_fails(self) -> None:
        """PROC-003: the branch's number resolving to a pull request, which shares the issue counter, fails."""
        self.give_issue(pull_request=True)

        verdict = self.run()

        self.assert_verdict(verdict, Verdict.FAILED, "PROC-003", "is a pull request, not an issue")

    def test_closed_issue_fails(self) -> None:
        """PROC-003: the issue must be open."""
        self.give_issue(state="closed")

        verdict = self.run()

        self.assert_verdict(verdict, Verdict.FAILED, "PROC-003", "not open")

    def test_issue_transferred_to_another_repository_fails(self) -> None:
        """PROC-003: an issue whose repository is another repository fails."""
        self.give_issue(repository="OtherOrg/other-repo")

        verdict = self.run()

        self.assert_verdict(verdict, Verdict.FAILED, "PROC-003")

    def test_fully_conforming_branch_passes_case_insensitively_on_repository(self) -> None:
        """PROC-003: the same-repository comparison ignores case."""
        self.give_issue(repository="WisewareOrg/Wise-CI")
        self.give_pull(base_ref=BASE_BRANCH)
        self.give_graphql(closing=((42, REPO),), parent=None)

        verdict = self.run()

        assert verdict == Verdict.PASSED, f"verdict was {verdict!r}, expected PASSED"

    # PROC-004 (type label)

    def test_missing_branch_type_label_fails(self) -> None:
        """PROC-004: an issue with no label naming the branch's type fails."""
        self.give_issue(labels=())

        verdict = self.run()

        self.assert_verdict(verdict, Verdict.FAILED, "PROC-004", "is not labeled")

    def test_two_type_labels_fails(self) -> None:
        """PROC-004: a second type label makes the type ambiguous even with the branch's own among them."""
        self.give_issue(labels=("task", "design"))

        verdict = self.run()

        self.assert_verdict(verdict, Verdict.FAILED, "PROC-004", "carries 2 type labels")

    def test_companion_non_type_label_passes(self) -> None:
        """PROC-004: a label outside the ticket types is permitted beside the matching one."""
        self.give_conforming_pull_request(labels=("task", "needs-triage"))

        verdict = self.run()

        assert verdict == Verdict.PASSED, f"verdict was {verdict!r}, expected PASSED"

    # PROC-005 (milestone)

    def test_no_milestone_fails(self) -> None:
        """PROC-005: an issue with no milestone fails."""
        self.give_issue(milestone=None)

        verdict = self.run()

        self.assert_verdict(verdict, Verdict.FAILED, "PROC-005", "has no milestone")

    def test_closed_milestone_fails(self) -> None:
        """PROC-005: a closed milestone fails, not only a missing one."""
        self.give_issue(milestone="closed")

        verdict = self.run()

        self.assert_verdict(verdict, Verdict.FAILED, "PROC-005")

    # PROC-006 (Development link), and the transport and auth faults met on the way to it

    def test_pull_request_lookup_non_200_is_not_judged(self) -> None:
        """PROC-006: the pull request whose Development field is checked must be fetchable."""
        self.give_issue()
        self.answer(f"{API}/pulls/7", 500, None)

        verdict = self.run()

        self.assert_verdict(verdict, Verdict.NOT_JUDGED, "PROC-006", "GitHub API returned 500")

    def test_no_token_is_not_judged_without_a_proc_tag(self) -> None:
        """A missing token is an auth fault of the check, not a PROC violation, so it carries no PROC tag."""
        self.give_issue()
        self.give_pull(base_ref=BASE_BRANCH)

        verdict = self.run(token=None)

        stderr = self.assert_verdict(verdict, Verdict.NOT_JUDGED, "branch:", "needs GraphQL auth")
        self.assert_no_proc_tag(stderr)

    def test_graphql_non_200_is_not_judged(self) -> None:
        """PROC-006: the GraphQL call must itself succeed."""
        self.give_issue()
        self.give_pull(base_ref=BASE_BRANCH)
        self.answer(GRAPHQL_URL, 502, None)

        verdict = self.run()

        self.assert_verdict(verdict, Verdict.NOT_JUDGED, "PROC-006", "GitHub GraphQL returned 502")

    def test_graphql_errors_field_is_not_judged(self) -> None:
        """PROC-006: a 200 GraphQL reply can still carry an `errors` array."""
        self.give_issue()
        self.give_pull(base_ref=BASE_BRANCH)
        self.answer(GRAPHQL_URL, 200, {"errors": [{"message": "field not found"}]})

        verdict = self.run()

        self.assert_verdict(verdict, Verdict.NOT_JUDGED, "PROC-006", "GitHub GraphQL errors")

    def test_issue_not_linked_from_a_pr_targeting_the_default_branch_fails(self) -> None:
        """PROC-006: the branch's issue absent from the Development field fails."""
        self.give_issue()
        self.give_pull(base_ref=BASE_BRANCH)
        self.give_graphql(closing=(), parent=None)

        verdict = self.run()

        self.assert_verdict(verdict, Verdict.FAILED, "PROC-006", "does not link")

    def test_issue_not_linked_from_a_pr_targeting_an_integration_branch_fails(self) -> None:
        """PROC-006: the link check runs before PROC-007 and PROC-008, so an unrelated base does not skip it."""
        self.give_issue()
        self.give_pull(base_ref="some-integration-branch")
        self.give_graphql(closing=(), parent=None)

        verdict = self.run()

        self.assert_verdict(verdict, Verdict.FAILED, "PROC-006")

    def test_development_link_to_the_same_number_in_another_repository_fails(self) -> None:
        """PROC-006: a closing reference to the same number in another repository does not satisfy the link."""
        self.give_issue()
        self.give_pull(base_ref=BASE_BRANCH)
        self.give_graphql(closing=((42, "OtherOrg/other-repo"),), parent=None)

        verdict = self.run()

        self.assert_verdict(verdict, Verdict.FAILED, "PROC-006")

    def test_development_link_passes_alongside_unrelated_extra_links(self) -> None:
        """PROC-006: other linked issues are permitted when the branch's own appears among them."""
        self.give_issue()
        self.give_pull(base_ref=BASE_BRANCH)
        self.give_graphql(closing=((42, REPO), (999, "OtherOrg/other-repo"), (13, REPO)), parent=None)

        verdict = self.run()

        assert verdict == Verdict.PASSED, f"verdict was {verdict!r}, expected PASSED"

    # The check's own fault over a GraphQL reply whose `parent` it cannot read: no PROC tag

    def test_parent_keyed_databaseid_instead_of_number_is_not_judged(self) -> None:
        """A `parent` with no `number` is not read as no parent, and carries no PROC tag."""
        self.give_issue()
        self.give_pull(base_ref=BASE_BRANCH)
        self.give_graphql(closing=((42, REPO),), parent={"databaseId": 10, "repository": {"nameWithOwner": REPO}})

        verdict = self.run()

        stderr = self.assert_verdict(
            verdict, Verdict.NOT_JUDGED, "branch:", "a check that reads nothing must not report success"
        )
        self.assert_no_proc_tag(stderr)

    def test_parent_missing_repository_field_is_not_judged(self) -> None:
        """A `parent` with a `number` and no `repository` is not read as a repository match, and carries no PROC tag."""
        self.give_issue()
        self.give_pull(base_ref=BASE_BRANCH)
        self.give_graphql(closing=((42, REPO),), parent={"number": 10})

        verdict = self.run()

        stderr = self.assert_verdict(
            verdict, Verdict.NOT_JUDGED, "branch:", "a check that reads nothing must not report success"
        )
        self.assert_no_proc_tag(stderr)

    # PROC-007 (default-branch parent)

    def test_parented_issue_targeting_default_branch_fails(self) -> None:
        """PROC-007: a pull request targeting the default branch must come from an issue with no parent."""
        self.give_issue()
        self.give_pull(base_ref=BASE_BRANCH)
        self.give_graphql(closing=((42, REPO),), parent={"number": 10, "repository": {"nameWithOwner": REPO}})

        verdict = self.run()

        self.assert_verdict(verdict, Verdict.FAILED, "PROC-007", "targets the default branch")

    # PROC-008 (integration-branch parent)

    def test_integration_base_not_itself_conforming_fails(self) -> None:
        """PROC-008: a base other than the default branch must itself be named per PROC-001."""
        self.give_issue()
        self.give_pull(base_ref="not-a-conforming-branch")
        self.give_graphql(closing=((42, REPO),), parent=None)

        verdict = self.run()

        self.assert_verdict(verdict, Verdict.FAILED, "PROC-008", "neither the default branch")

    def test_integration_base_with_no_parent_fails(self) -> None:
        """PROC-008: an unparented issue is no sub-issue of the integration branch's anchor."""
        self.give_issue()
        self.give_pull(base_ref="task_10-anchor")
        self.give_graphql(closing=((42, REPO),), parent=None)

        verdict = self.run()

        self.assert_verdict(verdict, Verdict.FAILED, "PROC-008", "has no parent")

    def test_integration_base_with_wrong_parent_number_fails(self) -> None:
        """PROC-008: the parent's number must be the integration branch's anchor number."""
        self.give_issue()
        self.give_pull(base_ref="task_10-anchor")
        self.give_graphql(closing=((42, REPO),), parent={"number": 99, "repository": {"nameWithOwner": REPO}})

        verdict = self.run()

        self.assert_verdict(verdict, Verdict.FAILED, "PROC-008", "anchored at")

    def test_integration_base_with_parent_in_another_repository_fails(self) -> None:
        """PROC-008: a parent with the right number in another repository does not satisfy the sub-issue requirement."""
        self.give_issue()
        self.give_pull(base_ref="task_10-anchor")
        self.give_graphql(
            closing=((42, REPO),),
            parent={"number": 10, "repository": {"nameWithOwner": "OtherOrg/other-repo"}},
        )

        verdict = self.run()

        self.assert_verdict(verdict, Verdict.FAILED, "PROC-008")

    def test_integration_base_with_correct_parent_passes(self) -> None:
        """PROC-008: a parent matching the anchor by number and repository passes."""
        self.give_issue()
        self.give_pull(base_ref="task_10-anchor")
        self.give_graphql(closing=((42, REPO),), parent={"number": 10, "repository": {"nameWithOwner": REPO}})

        verdict = self.run()

        assert verdict == Verdict.PASSED, f"verdict was {verdict!r}, expected PASSED"

    # An empty head ref, and the check order that puts PROC-001 first

    def test_empty_head_ref_fails_on_shape(self) -> None:
        """PROC-001: an empty head ref fails on shape before any API call."""
        verdict = self.run("")

        self.assert_verdict(verdict, Verdict.FAILED, "PROC-001")
        assert self.github.calls == [], f"the API was called: {self.github.calls}"

    def test_empty_head_ref_and_default_branch_is_not_exempt(self) -> None:
        """PROC-001: an empty head ref is not exempt by equalling an empty default branch."""
        verdict = self.run("", default_branch="")

        self.assert_verdict(verdict, Verdict.FAILED, "PROC-001")

    # An event with no pull request

    def test_merge_group_event_has_nothing_to_judge(self) -> None:
        """An event with no pull request has nothing to judge and makes no API call."""
        self.write_event({"merge_group": {"head_ref": "refs/heads/gh-readonly-queue/main/pr-7-abc"}})

        verdict = check.main()

        assert verdict == Verdict.NOTHING_TO_JUDGE, f"verdict was {verdict!r}, expected NOTHING_TO_JUDGE"
        assert self.github.calls == [], f"the API was called: {self.github.calls}"
