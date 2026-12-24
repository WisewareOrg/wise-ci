"""Fails on every open CodeQL alert of the run's commit and on a dismissal with no accepted record; see README.md."""

import json
import os
import sys
from collections.abc import Mapping
from typing import Any, NoReturn
from urllib.parse import urlencode

from wise_ci import _github
from wise_ci._runner import PACKAGE, Verdict, _repository_root, codeql_legs, discover

GITHUB_API = True
NAME = __name__.split(".")[1]

HOST = "https://api.github.com"
JSON_ACCEPT = "application/vnd.github+json"
SARIF_ACCEPT = "application/sarif+json"
DIFF_RANGE_EXTENSION = "codeql-action/pr-diff-range"
SECURITY_DISMISSAL_REASONS = ("false positive", "used in tests", "mitigated")


def _not_judged(message: str) -> NoReturn:
    """Print why the check cannot judge and exit not judged.

    Args:
        message: The cause.
    """
    print(f"{NAME}: {message}", file=sys.stderr)
    sys.exit(Verdict.NOT_JUDGED)


def _variable(name: str) -> str:
    """Read a variable the run must set.

    Args:
        name: The variable's name.

    Returns:
        Its value.
    """
    value = os.environ.get(name, "")
    if not value:
        _not_judged(f"{name} is not set")
    return value


def _read(url: str, accept: str = JSON_ACCEPT) -> tuple[Any, str | None]:
    """Read one URL, which must answer 200.

    Args:
        url: The URL.
        accept: The `Accept` header.

    Returns:
        The parsed body and the next page's URL, if any.
    """
    status, headers, body = _github.request(url, accept=accept)
    if status != 200:
        _not_judged(f"GitHub answered {status} for {url}")
    return body, _github.next_page(headers)


def _read_list(url: str) -> list[dict[str, Any]]:
    """Read every page of a list, following `next_page`.

    Args:
        url: The first page's URL.

    Returns:
        The items of every page.
    """
    items: list[dict[str, Any]] = []
    page: str | None = url
    while page is not None:
        body, page = _read(page)
        if not isinstance(body, list):
            _not_judged(f"the reply from {url} is not a list")
        items.extend(body)
    return items


def _analysis_key() -> str:
    """Build the key the run's analyses carry: the workflow's path and `:codeql`.

    Returns:
        The key.
    """
    workflow = _variable("GITHUB_WORKFLOW_REF")
    repository = _variable("GITHUB_REPOSITORY")
    return f"{workflow.removeprefix(f'{repository}/').partition('@')[0]}:codeql"


def _environment_of(analysis: Mapping[str, Any], url: str) -> object:
    """Read an analysis's or instance's environment as the JSON it holds.

    Exits not judged, naming the URL read, when the environment is present and is not JSON.

    Args:
        analysis: The analysis or instance.
        url: The list's URL it was read from.

    Returns:
        The parsed environment, or None when it holds none.
    """
    text = analysis.get("environment")
    if not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        _not_judged(f"the environment of an entry read from {url} is not JSON: {text!r}")


def _check_legs(api: str, ref: str, sha: str, key: str, legs: tuple[dict[str, str], ...]) -> None:
    """Require, for each leg, a full analysis of this run's commit and key, or exit not judged.

    Args:
        api: The code-scanning API's base URL.
        ref: The run's ref.
        sha: The run's commit.
        key: The run's analysis key.
        legs: The legs the repository expects.
    """
    url = f"{api}/analyses?{urlencode({'ref': ref, 'per_page': 100})}"
    analyses = _read_list(url)
    for leg in legs:
        where = f"leg {json.dumps(leg)} at {ref} ({sha})"
        newest = next(
            (found for found in analyses if found.get("analysis_key") == key and _environment_of(found, url) == leg),
            None,
        )
        if newest is None:
            _not_judged(f"no analysis of {where} with key {key}; the leg may have failed or not yet been processed")
        if newest.get("commit_sha") != sha:
            _not_judged(
                f"the newest analysis of {where} is of {newest.get('commit_sha')}: it is still processing, "
                "the leg failed, or a later run supersedes this one; re-running the wise-ci job is the remedy "
                "for the first"
            )
        if newest.get("error"):
            _not_judged(f"the analysis of {where} recorded an error: {newest['error']}")
        document, _ = _read(f"{api}/analyses/{newest['id']}", SARIF_ACCEPT)
        extensions = [
            extension.get("name")
            for run in document.get("runs", [])
            for extension in run.get("tool", {}).get("extensions", [])
        ]
        if DIFF_RANGE_EXTENSION in extensions:
            _not_judged(f"the analysis of {where} judged only the changed lines ({DIFF_RANGE_EXTENSION})")


def _dismissal_fault(alert: Mapping[str, Any]) -> str | None:
    """Say what is wrong with a dismissed alert's record.

    Args:
        alert: The dismissed alert.

    Returns:
        What is missing, or None when the dismissal meets its rule.
    """
    rule = alert["rule"]
    security = rule.get("security_severity_level") is not None or "security" in (rule.get("tags") or [])
    if not (alert.get("dismissed_comment") or "").strip():
        return "has no dismissal comment"
    if security and alert.get("dismissed_reason") not in SECURITY_DISMISSAL_REASONS:
        accepted = ", ".join(SECURITY_DISMISSAL_REASONS)
        return f"is a security alert dismissed as {alert.get('dismissed_reason')!r}, not one of {accepted}"
    if not alert.get("dismissed_reason"):
        return "has no dismissal reason"
    return None


def main() -> Verdict:
    """Fail on every open alert of the run's commit and on every dismissal that records no accepted reason.

    Returns:
        FAILED on a counted alert or a faulty dismissal, NOT_JUDGED when the analyses or alerts cannot be read
        in full, else PASSED.
    """
    repository = _variable("GITHUB_REPOSITORY")
    ref = _variable("GITHUB_REF")
    sha = _variable("GITHUB_SHA")
    key = _analysis_key()
    api = f"{HOST}/repos/{repository}/code-scanning"
    legs = codeql_legs(discover(PACKAGE).checks, _repository_root())
    _check_legs(api, ref, sha, key, legs)

    failed = False
    counted = 0
    for alert in _read_list(f"{api}/alerts?{urlencode({'ref': ref, 'per_page': 100})}"):
        if alert["state"] == "dismissed":
            fault = _dismissal_fault(alert)
            if fault:
                print(
                    f"{NAME}: dismissed alert {alert['number']} {alert['rule']['id']} {fault} {alert['html_url']}",
                    file=sys.stderr,
                )
                failed = True
            continue
        if alert["state"] != "open":
            continue
        instances_url = f"{api}/alerts/{alert['number']}/instances?{urlencode({'ref': ref})}"
        instances = _read_list(instances_url)
        mine = [
            instance
            for instance in instances
            if instance.get("state") == "open"
            and instance.get("analysis_key") == key
            and _environment_of(instance, instances_url) in legs
        ]
        if not mine:
            others = {
                (instance.get("analysis_key"), instance.get("environment"))
                for instance in instances
                if instance.get("state") == "open"
            }
            for other_key, other_environment in sorted(others, key=str):
                print(
                    f"{NAME}: alert {alert['number']} is open only in {other_key} {other_environment}, "
                    "not this run's analysis; not counted",
                    file=sys.stderr,
                )
            continue
        stale = [instance for instance in mine if instance.get("commit_sha") != sha]
        if stale:
            _not_judged(f"alert {alert['number']} is open at {stale[0].get('commit_sha')}, not at {sha}")
        rule = alert["rule"]
        level = rule.get("security_severity_level")
        security = f", security {level}" if level else ""
        where = mine[0]["location"]
        first_line = mine[0]["message"]["text"].splitlines()[0]
        print(
            f"{NAME}: open alert {alert['number']} {rule['id']} ({rule['severity']}{security}) "
            f"at {where['path']}:{where['start_line']}: {first_line} {alert['html_url']}",
            file=sys.stderr,
        )
        counted += 1
    if counted:
        print(
            f"{NAME}: {counted} open alert(s) at {sha} on {ref}; fix each, or dismiss it with a reason and a comment "
            "(a security alert: false positive, used in tests or mitigated)",
            file=sys.stderr,
        )
    return Verdict.FAILED if counted or failed else Verdict.PASSED
