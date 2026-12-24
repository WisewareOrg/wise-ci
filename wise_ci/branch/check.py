"""Enforces PROCESS.md's PROC-001-008 and PROC-010; see README.md."""

import json
import os
import re
import sys
from typing import Any, cast

from wise_ci import _github
from wise_ci._runner import Verdict

GITHUB_API = True
NAME = __name__.split(".")[1]

TYPES = ("task", "bug", "design", "process")
TYPES_LABEL = "|".join(TYPES)
BRANCH_PATTERN = re.compile(rf"^({TYPES_LABEL})_[1-9][0-9]*-[a-z0-9]+(_[a-z0-9]+)*$")


def fail(message: str, proc: str | None = None) -> Verdict:
    """Print a `branch:` line to stderr and return the failed verdict.

    Args:
        message: The text printed after the `branch:` prefix.
        proc: The PROC id tagged on the line, if any.

    Returns:
        FAILED.
    """
    tag = f"{proc}: " if proc else ""
    print(f"{NAME}: {tag}{message}", file=sys.stderr)
    return Verdict.FAILED


def not_judged(message: str, proc: str | None = None) -> Verdict:
    """Print a `branch:` line to stderr and return the not-judged verdict.

    Args:
        message: The text printed after the `branch:` prefix.
        proc: The PROC id tagged on the line, if any.

    Returns:
        NOT_JUDGED.
    """
    tag = f"{proc}: " if proc else ""
    print(f"{NAME}: {tag}{message}", file=sys.stderr)
    return Verdict.NOT_JUDGED


def matches_shape(name: str) -> bool:
    """Report whether a branch name has the work-branch shape.

    Args:
        name: The branch name.

    Returns:
        True when the name matches the shape.
    """
    return bool(BRANCH_PATTERN.match(name))


def is_number(value: object) -> bool:
    """Report whether a value is a number other than a bool.

    Args:
        value: The value to test.

    Returns:
        True for an int or float that is not a bool.
    """
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _issue_problem(
    status: int, issue: dict[str, Any], repo: str, api_base: str, number: int, branch_type: str
) -> Verdict | None:
    """Judge the branch's issue: it exists, is open, is labeled for the branch type and sits in a milestone.

    Args:
        status: The status GitHub answered the issue read with.
        issue: The issue as read.
        repo: The repository, as owner/name.
        api_base: The repository's REST base URL.
        number: The issue number.
        branch_type: The branch's type.

    Returns:
        The failing or not-judged verdict, or None when the issue meets every rule.
    """
    if status == 404:
        return fail(f"issue #{number} does not exist in {repo}", proc="PROC-003")
    if status != 200:
        return not_judged(f"GitHub API returned {status} for {api_base}/issues/{number}", proc="PROC-003")
    if "pull_request" in issue:
        return fail(f"#{number} is a pull request, not an issue", proc="PROC-003")
    if issue.get("repository_url", "").lower() != api_base.lower():
        return fail(f"issue #{number} is not in {repo} (transferred to another repository?)", proc="PROC-003")
    state = issue.get("state")
    if state != "open":
        return fail(f"issue #{number} is {state}, not open", proc="PROC-003")

    label_names = [label["name"] for label in issue.get("labels", [])]
    if branch_type not in label_names:
        labels = ", ".join(label_names)
        return fail(
            f"issue #{number} is not labeled '{branch_type}' (labels: {labels or 'none'}) "
            "— the branch type must match the ticket's template label",
            proc="PROC-004",
        )
    type_labels = [name for name in label_names if name in TYPES]
    if len(type_labels) != 1:
        return fail(
            f"issue #{number} carries {len(type_labels)} type labels "
            f"({', '.join(type_labels) or 'none'}) — exactly one of {TYPES_LABEL} "
            "names the template it was opened from, and a second makes the branch type "
            "ambiguous",
            proc="PROC-004",
        )

    milestone = issue.get("milestone")
    if milestone is None:
        return fail(
            f"issue #{number} has no milestone — the milestone is this repo's phase axis, "
            "and a ticket outside it is absent from the definition of done it belongs to",
            proc="PROC-005",
        )
    if milestone.get("state") != "open":
        return fail(f"issue #{number}'s milestone is {milestone.get('state')}, not open", proc="PROC-005")
    return None


def _parent_readable(issue_data: dict[str, Any]) -> bool:
    """Say whether the GraphQL reply carries a parent this check can read.

    Args:
        issue_data: The reply's `issue` object.

    Returns:
        True when the `parent` key is present and is null or holds a number and a repository name.
    """
    parent = issue_data.get("parent")
    return "parent" in issue_data and (
        parent is None
        or (
            is_number(parent.get("number"))
            and isinstance(parent.get("repository"), dict)
            and isinstance(parent["repository"].get("nameWithOwner"), str)
        )
    )


def _integration_verdict(
    base_ref: str, pr_number: int, number: int, repo: str, parent_number: int | None, parent_repo: str | None
) -> Verdict:
    """Judge a pull request whose base is not the default branch: its issue must be a sub-issue of the base's anchor.

    Args:
        base_ref: The pull request's base branch.
        pr_number: The pull request's number.
        number: The branch's issue number.
        repo: The repository, as owner/name.
        parent_number: The issue's parent, or None.
        parent_repo: The parent's repository, or None.

    Returns:
        FAILED when the base is not a conforming integration branch or the issue is not its anchor's sub-issue,
        else PASSED.
    """
    if not matches_shape(base_ref):
        return fail(
            f"PR #{pr_number}'s base '{base_ref}' is neither the default branch nor a "
            "conforming integration branch — an integration branch is a branch, so it links "
            "a ticket of its own",
            proc="PROC-008",
        )
    anchor = int(base_ref.partition("_")[2].partition("-")[0])
    if parent_number is None:
        return fail(
            f"PR #{pr_number} targets integration branch '{base_ref}' but issue #{number} "
            f"has no parent — a ticket whose PR targets an integration branch is a sub-issue "
            f"of that branch's anchor #{anchor}",
            proc="PROC-008",
        )
    if parent_number != anchor or (parent_repo or "").lower() != repo.lower():
        return fail(
            f"issue #{number} is not a sub-issue of #{anchor} in {repo} — PR #{pr_number} "
            f"targets '{base_ref}', which is anchored at #{anchor} in {repo}; membership "
            "tracks the merge target",
            proc="PROC-008",
        )
    print(f"Issue #{number} is a sub-issue of #{anchor}, which anchors base branch '{base_ref}'.")
    return Verdict.PASSED


def main() -> Verdict:
    """Enforce the branch process against the pull request's branch.

    Returns:
        NOTHING_TO_JUDGE when the event holds no pull request, FAILED on a violation,
        NOT_JUDGED on a GitHub read it cannot complete, else PASSED.
    """
    pull = _github.pull_request()
    if pull is None:
        print(f"{NAME}: the event holds no pull request")
        return Verdict.NOTHING_TO_JUDGE
    branch = pull.head_ref
    default_branch = pull.default_branch

    if branch and (branch == default_branch or branch.startswith(("renovate/", "dependabot/"))):
        print(
            f"Branch '{branch}' is exempt: the default branch and the dependency updaters' own "
            "branches are not work branches."
        )
        return Verdict.PASSED

    if not matches_shape(branch):
        return fail(
            f"branch '{branch}' does not match type_number-snake_name — type one of "
            f"{TYPES_LABEL}, number a GitHub issue number, name lowercase "
            "snake_case (e.g. task_27-process_gates)",
            proc="PROC-001",
        )
    branch_type = branch.partition("_")[0]
    number = int(branch.partition("_")[2].partition("-")[0])

    pr_number = pull.number

    repo = os.environ.get("GITHUB_REPOSITORY", "")
    api_base = f"https://api.github.com/repos/{repo}"

    status, _, body = _github.request(f"{api_base}/issues/{number}")
    issue = cast("dict[str, Any]", body)
    problem = _issue_problem(status, issue, repo, api_base, number, branch_type)
    if problem is not None:
        return problem

    print(f"Branch '{branch}' links open issue #{number} ('{issue.get('title')}', labeled '{branch_type}').")

    status, _, body = _github.request(f"{api_base}/pulls/{pr_number}")
    pr = cast("dict[str, Any]", body)
    if status != 200:
        return not_judged(f"GitHub API returned {status} for {api_base}/pulls/{pr_number}", proc="PROC-006")
    base_ref = pr["base"]["ref"]

    if not os.environ.get("GITHUB_TOKEN"):
        return not_judged(
            f"PR #{pr_number} requires the recorded-linkage check, which needs GraphQL "
            "auth — a silently skipped gate is a false pass"
        )

    owner, _, name = repo.partition("/")
    query = (
        "query($owner:String!,$repo:String!,$number:Int!,$issue:Int!)"
        "{repository(owner:$owner,name:$repo)"
        "{pullRequest(number:$number){closingIssuesReferences(first:20)"
        "{nodes{number repository{nameWithOwner}}}}"
        " issue(number:$issue){parent{number repository{nameWithOwner}}}}}"
    )
    payload = json.dumps(
        {
            "query": query,
            "variables": {"owner": owner, "repo": name, "number": pr_number, "issue": number},
        }
    ).encode()
    status, _, body = _github.request("https://api.github.com/graphql", payload)
    reply = cast("dict[str, Any]", body)
    if status != 200:
        return not_judged(f"GitHub GraphQL returned {status}", proc="PROC-006")
    if "errors" in reply:
        return not_judged(
            "GitHub GraphQL errors: " + "; ".join(error["message"] for error in reply["errors"]),
            proc="PROC-006",
        )

    repository_data = (reply.get("data") or {}).get("repository") or {}
    pull_request_data = repository_data.get("pullRequest") or {}
    closing = (pull_request_data.get("closingIssuesReferences") or {}).get("nodes") or []
    if not any(
        node.get("number") == number and (node.get("repository") or {}).get("nameWithOwner", "").lower() == repo.lower()
        for node in closing
    ):
        return fail(
            f"PR #{pr_number}'s Development field does not link issue #{number} in {repo} — "
            f"link it there (a 'Closes #{number}' body keyword writes the same record against "
            "the default branch; other bases need the manual link)",
            proc="PROC-006",
        )
    print(f"PR #{pr_number} records a closing reference to issue #{number}.")

    issue_data = repository_data.get("issue") or {}
    parent = issue_data.get("parent")
    parent_readable = _parent_readable(issue_data)
    if not parent_readable:
        return not_judged(
            f"the GraphQL response carries no readable parent for issue #{number} — the "
            "membership check read nothing, and a check that reads nothing must not report "
            "success. A present key with a null value is how 'no parent' arrives; anything "
            "else means the query stopped naming what is read below"
        )
    parent_number = None if parent is None else parent["number"]
    parent_repo = None if parent is None else parent["repository"]["nameWithOwner"]

    if base_ref == default_branch:
        if parent_number is not None:
            return fail(
                f"issue #{number} is a sub-issue of #{parent_number}, but PR #{pr_number} "
                "targets the default branch — sub-issue membership means a shared merge "
                "target, not topical grouping; the milestone is what groups",
                proc="PROC-007",
            )
        print(f"Issue #{number} has no parent, and PR #{pr_number} targets the default branch.")
        return Verdict.PASSED

    return _integration_verdict(base_ref, pr_number, number, repo, parent_number, parent_repo)
