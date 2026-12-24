"""Specifies `code_scanning`: every open CodeQL alert of the run's commit fails it, and a dismissal is judged.

The check runs in-process over a fixture repository, whose tracked files decide the CodeQL legs the check expects,
and `_testing.github.GithubMock`, which answers each read by host, path and query and records its `Accept` header.
Each expected verdict and line is written from the rule in SD section 7.8, never read from the check's constants.
"""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import parse_qs, urlsplit

import pytest

from wise_ci._runner import Verdict
from wise_ci._testing.github import Reply, install, reply
from wise_ci._testing.repo import FixtureRepo
from wise_ci.code_scanning import check

REPO = "WisewareOrg/wise-ci"
API = f"https://api.github.com/repos/{REPO}/code-scanning"
WORKFLOW = ".github/workflows/wise-ci.yml"
KEY = f"{WORKFLOW}:codeql"
SHA = "c7a08e7c7a08e7c7a08e7c7a08e7c7a08e7c7a0"
PULL_REF = "refs/pull/7/merge"
MAIN_REF = "refs/heads/main"
JSON_ACCEPT = "application/vnd.github+json"
SARIF_ACCEPT = "application/sarif+json"
PYTHON_LEG = {"language": "python", "build-mode": "none"}
ACTIONS_LEG = {"language": "actions", "build-mode": "none"}
SECURITY_REASONS = ("false positive", "used in tests", "mitigated")
CLOSING_ADVICE = (
    "fix each, or dismiss it with a reason and a comment (a security alert: false positive, used in tests or mitigated)"
)


class Run(NamedTuple):
    """What one run of the check did.

    Attributes:
        verdict: The check's verdict.
        stdout: Standard output.
        stderr: Standard error.
    """

    verdict: Verdict
    stdout: str
    stderr: str


def environment_of(leg: Mapping[str, str]) -> str:
    """Write a leg as GitHub reports an analysis's environment: compact JSON with sorted keys.

    Args:
        leg: The leg's matrix values.

    Returns:
        The environment string.
    """
    return json.dumps(leg, sort_keys=True, separators=(",", ":"))


def analysis(
    number: int, leg: Mapping[str, str], *, ref: str = PULL_REF, sha: str = SHA, key: str = KEY, error: str = ""
) -> dict[str, Any]:
    """Build one analysis as the analyses endpoint lists it.

    Args:
        number: The analysis's id.
        leg: The leg's matrix values.
        ref: The analysis's ref.
        sha: The analysis's commit.
        key: The analysis's key.
        error: The analysis's processing error.

    Returns:
        The analysis.
    """
    return {
        "id": number,
        "ref": ref,
        "commit_sha": sha,
        "analysis_key": key,
        "environment": environment_of(leg),
        "error": error,
        "category": f"/language:{leg['language']}",
    }


def sarif(*extensions: str) -> dict[str, Any]:
    """Build the SARIF document of an analysis.

    Args:
        *extensions: The names of the tool's extensions.

    Returns:
        The document.
    """
    return {"runs": [{"tool": {"driver": {"name": "CodeQL"}, "extensions": [{"name": name} for name in extensions]}}]}


def alert(
    number: int = 6,
    *,
    state: str = "open",
    rule_id: str = "py/clear-text-logging-sensitive-data",
    severity: str = "error",
    level: str | None = None,
    tags: tuple[str, ...] = (),
    reason: str | None = None,
    comment: str | None = None,
) -> dict[str, Any]:
    """Build one alert as the alerts endpoint lists it.

    Args:
        number: The alert's number.
        state: The alert's state.
        rule_id: The rule's id.
        severity: The rule's severity.
        level: The rule's security severity level, none when None.
        tags: The rule's tags.
        reason: The dismissal's reason, none when None.
        comment: The dismissal's comment, none when None.

    Returns:
        The alert.
    """
    return {
        "number": number,
        "state": state,
        "rule": {"id": rule_id, "severity": severity, "security_severity_level": level, "tags": list(tags)},
        "html_url": f"https://github.com/{REPO}/security/code-scanning/{number}",
        "dismissed_reason": reason,
        "dismissed_comment": comment,
    }


def instance(
    leg: Mapping[str, str] = PYTHON_LEG,
    *,
    state: str = "open",
    key: str = KEY,
    sha: str = SHA,
    path: str = "scripts/image/no_deployment_content.py",
    line: int = 182,
    text: str = "This expression logs sensitive data (secret) as clear text.\nSecond line.",
) -> dict[str, Any]:
    """Build one alert instance as the instances endpoint lists it.

    Args:
        leg: The leg's matrix values.
        state: The instance's state.
        key: The instance's analysis key.
        sha: The instance's commit.
        path: The instance's file.
        line: The instance's first line.
        text: The instance's message.

    Returns:
        The instance.
    """
    return {
        "analysis_key": key,
        "environment": environment_of(leg),
        "state": state,
        "commit_sha": sha,
        "location": {"path": path, "start_line": line, "end_line": line},
        "message": {"text": text},
    }


def alert_line(alert_: Mapping[str, Any], where: Mapping[str, Any]) -> str:
    """Write the line a counted alert prints, from the rule in SD section 7.8.

    Args:
        alert_: The alert.
        where: The counted instance.

    Returns:
        The line.
    """
    rule = alert_["rule"]
    security = f", security {rule['security_severity_level']}" if rule["security_severity_level"] else ""
    location = where["location"]
    first_line = where["message"]["text"].splitlines()[0]
    return (
        f"code_scanning: open alert {alert_['number']} {rule['id']} ({rule['severity']}{security}) "
        f"at {location['path']}:{location['start_line']}: {first_line} {alert_['html_url']}"
    )


def closing_line(count: int, ref: str = PULL_REF) -> str:
    """Write the closing line of a failed run, from the rule in SD section 7.8.

    Args:
        count: How many alerts were counted.
        ref: The run's ref.

    Returns:
        The line.
    """
    return f"code_scanning: {count} open alert(s) at {SHA} on {ref}; {CLOSING_ADVICE}"


def link(url: str) -> dict[str, str]:
    """Build the headers of a page that has a next page.

    Args:
        url: The next page's URL.

    Returns:
        The headers.
    """
    return {"Link": f'<{url}>; rel="next"'}


class TestCodeScanning:
    """`main` over analyses, alerts and instances a mock serves, with the legs the fixture repository decides."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
        """Install the mock, name the run and start at a committed repository holding no CodeQL language but actions.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
            capsys: Captures what the check prints.
        """
        self.monkeypatch = monkeypatch
        self.capsys = capsys
        self.ref = PULL_REF
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.commit()
        monkeypatch.chdir(self.repo.root)
        self.answers: dict[str, Reply] = {}
        self.github = install(monkeypatch, self.answers, query_subset=True)
        monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
        monkeypatch.setenv("GITHUB_WORKFLOW_REF", f"{REPO}/{WORKFLOW}@{PULL_REF}")
        monkeypatch.setenv("GITHUB_SHA", SHA)
        monkeypatch.setenv("GITHUB_TOKEN", "tok-123")

    def track_python(self) -> None:
        """Track one Python file, so the expected legs are `python` and `actions`."""
        self.repo.write("module.py", "")
        self.repo.commit()

    def give_analyses(self, *analyses: Mapping[str, Any], status: int = 200, body: object = None) -> None:
        """Serve the analyses list, newest first, and each analysis's SARIF without the diff-range extension.

        Args:
            *analyses: The analyses of the page.
            status: The list's status.
            body: What the list holds in place of `analyses`, when given.
        """
        page = list(analyses) if body is None else body
        self.answers[f"{API}/analyses?ref={self.ref}&per_page=100"] = (
            reply(page) if status == 200 else reply(None, status)
        )
        for each in analyses:
            self.answers[f"{API}/analyses/{each['id']}"] = reply(sarif())

    def give_legs(self, *legs: Mapping[str, str]) -> None:
        """Serve one valid analysis per leg, ids from 101.

        Args:
            *legs: The legs of the run.
        """
        self.give_analyses(*(analysis(101 + index, leg, ref=self.ref) for index, leg in enumerate(legs)))

    def give_alerts(self, *alerts: Mapping[str, Any], next_page: tuple[Mapping[str, Any], ...] | None = None) -> None:
        """Serve the alerts list, and a second page when given.

        Args:
            *alerts: The alerts of the first page.
            next_page: The alerts of the second page, none when None.
        """
        url = f"{API}/alerts?ref={self.ref}&per_page=100"
        second = f"{url}&page=2"
        self.answers[url] = reply(list(alerts), headers=link(second) if next_page is not None else None)
        if next_page is not None:
            self.answers[second] = reply(list(next_page))

    def give_instances(
        self,
        number: int,
        *instances: Mapping[str, Any],
        next_page: tuple[Mapping[str, Any], ...] | None = None,
    ) -> None:
        """Serve one alert's instances, and a second page when given.

        Args:
            number: The alert's number.
            *instances: The instances of the first page.
            next_page: The instances of the second page, none when None.
        """
        url = f"{API}/alerts/{number}/instances?ref={self.ref}"
        second = f"{url}&page=2"
        self.answers[url] = reply(list(instances), headers=link(second) if next_page is not None else None)
        if next_page is not None:
            self.answers[second] = reply(list(next_page))

    def run(self, ref: str | None = None) -> Run:
        """Run `main` for a ref and read what it printed.

        Args:
            ref: The run's `GITHUB_REF`, the case's own when None.

        Returns:
            The verdict and both streams.
        """
        self.monkeypatch.setenv("GITHUB_REF", ref or self.ref)
        try:
            verdict = check.main()
        except SystemExit as stop:
            verdict = Verdict(stop.code)
        captured = self.capsys.readouterr()
        return Run(verdict, captured.out, captured.err)

    def assert_not_judged_naming(self, run: Run, *needles: str) -> None:
        """Assert the run was not judged, with every needle in one line on standard error.

        Args:
            run: What the check did.
            *needles: The texts one line must hold together.
        """
        assert run.verdict == Verdict.NOT_JUDGED, f"verdict was {run.verdict!r}; stderr: {run.stderr!r}"
        assert any(all(needle in line for needle in needles) for line in run.stderr.splitlines()), (
            f"no line of {run.stderr!r} named {needles}"
        )

    def calls_to(self, fragment: str) -> list[str]:
        """List the recorded URLs whose path holds a fragment.

        Args:
            fragment: The path fragment.

        Returns:
            The URLs, in order.
        """
        return [call.url for call in self.github.calls if fragment in urlsplit(call.url).path]

    @pytest.mark.parametrize(
        "ref",
        [
            pytest.param("refs/pull/7/merge", id="pull-request"),
            pytest.param("refs/heads/main", id="push-or-schedule"),
            pytest.param("refs/heads/gh-readonly-queue/main/pr-7-c7a08e7", id="merge-group"),
        ],
    )
    def test_every_leg_analysed_at_the_commit_with_no_alert_passes_after_the_four_reads(self, ref: str) -> None:
        """With each leg's newest analysis of the run's commit and key, no alerts passes, reading from `ref` only.

        Args:
            ref: The run's `GITHUB_REF`.
        """
        self.ref = ref
        self.track_python()
        self.give_legs(PYTHON_LEG, ACTIONS_LEG)
        self.give_alerts()

        run = self.run()

        reads = [
            (urlsplit(call.url).netloc, urlsplit(call.url).path, parse_qs(urlsplit(call.url).query), call.accept)
            for call in self.github.calls
        ]
        assert run.verdict == Verdict.PASSED, f"verdict was {run.verdict!r}; stderr: {run.stderr!r}"
        assert reads == [
            (
                "api.github.com",
                f"/repos/{REPO}/code-scanning/analyses",
                {"ref": [ref], "per_page": ["100"]},
                JSON_ACCEPT,
            ),
            ("api.github.com", f"/repos/{REPO}/code-scanning/analyses/101", {}, SARIF_ACCEPT),
            ("api.github.com", f"/repos/{REPO}/code-scanning/analyses/102", {}, SARIF_ACCEPT),
            ("api.github.com", f"/repos/{REPO}/code-scanning/alerts", {"ref": [ref], "per_page": ["100"]}, JSON_ACCEPT),
        ], f"the reads were {reads}"

    def test_a_leg_the_repository_expects_and_no_analysis_holds_is_not_judged_naming_it(self) -> None:
        """A tracked Python file makes `python` a leg; with only `actions` analysed the run is not judged."""
        self.track_python()
        self.give_legs(ACTIONS_LEG)
        self.give_alerts()

        run = self.run()

        self.assert_not_judged_naming(run, json.dumps(PYTHON_LEG), self.ref, SHA)
        assert not self.calls_to("/alerts"), "alerts were read though a leg had no analysis"

    def test_with_no_python_tracked_the_actions_leg_alone_is_expected(self) -> None:
        """With no Python file tracked the same analyses pass."""
        self.give_legs(ACTIONS_LEG)
        self.give_alerts()

        run = self.run()

        assert run.verdict == Verdict.PASSED, f"verdict was {run.verdict!r}; stderr: {run.stderr!r}"

    @pytest.mark.parametrize(
        ("severity", "level"),
        [
            pytest.param("note", None, id="note"),
            pytest.param("warning", None, id="warning"),
            pytest.param("error", None, id="error"),
            pytest.param("none", None, id="none"),
            pytest.param("error", "high", id="a-security-alert"),
        ],
    )
    def test_an_open_alert_of_any_severity_fails_with_its_line_and_the_count(
        self, severity: str, level: str | None
    ) -> None:
        """An open alert whose instance is this run's fails, at every severity, printing the alert and the count.

        Args:
            severity: The rule's severity.
            level: The rule's security severity level.
        """
        counted = alert(severity=severity, level=level)
        where = instance()
        self.track_python()
        self.give_legs(PYTHON_LEG, ACTIONS_LEG)
        self.give_alerts(counted)
        self.give_instances(6, where)

        run = self.run()

        lines = run.stderr.splitlines()
        assert run.verdict == Verdict.FAILED, f"verdict was {run.verdict!r}; stderr: {run.stderr!r}"
        assert alert_line(counted, where) in lines, f"the alert line was not in {lines}"
        assert closing_line(1) in lines, f"the closing line was not in {lines}"

    def test_an_alert_open_only_in_another_analysis_key_is_printed_and_not_counted(self) -> None:
        """An alert whose only open instance has another analysis key passes, with the not counted line."""
        other = instance(ACTIONS_LEG, key=".github/workflows/codeql.yml:codeql")
        self.give_legs(ACTIONS_LEG)
        self.give_alerts(alert())
        self.give_instances(6, other)

        run = self.run()

        expected = (
            f"code_scanning: alert 6 is open only in {other['analysis_key']} {other['environment']}, "
            "not this run's analysis; not counted"
        )
        assert run.verdict == Verdict.PASSED, f"verdict was {run.verdict!r}; stderr: {run.stderr!r}"
        assert expected in run.stderr.splitlines(), f"the not counted line was not in {run.stderr!r}"

    def test_an_alert_whose_run_instance_is_of_another_commit_is_not_judged(self) -> None:
        """An open instance of this run's key and leg at another commit makes the run not judged."""
        self.give_legs(ACTIONS_LEG)
        self.give_alerts(alert())
        self.give_instances(6, instance(ACTIONS_LEG, sha="0" * 40))

        run = self.run()

        assert run.verdict == Verdict.NOT_JUDGED, f"verdict was {run.verdict!r}; stderr: {run.stderr!r}"

    @pytest.mark.parametrize(
        "second_page",
        [
            pytest.param("alerts", id="the-alert-on-the-alerts-second-page"),
            pytest.param("instances", id="the-instance-on-the-instances-second-page"),
        ],
    )
    def test_a_counted_alert_on_a_second_page_fails(self, second_page: str) -> None:
        """The counted alert, or its counted instance, on a second page reached through `Link` fails the run.

        Args:
            second_page: Which list the counted item is on.
        """
        self.give_legs(ACTIONS_LEG)
        if second_page == "alerts":
            self.give_alerts(alert(1, state="fixed"), next_page=(alert(6),))
            self.give_instances(6, instance(ACTIONS_LEG))
        else:
            self.give_alerts(alert(6))
            self.give_instances(6, instance(ACTIONS_LEG, key="other:codeql"), next_page=(instance(ACTIONS_LEG),))

        run = self.run()

        assert run.verdict == Verdict.FAILED, f"verdict was {run.verdict!r}; stderr: {run.stderr!r}"

    def test_a_fixed_alert_passes_and_reads_no_instances(self) -> None:
        """A fixed alert is ignored: the run passes and no alert's instances are read."""
        self.give_legs(ACTIONS_LEG)
        self.give_alerts(alert(state="fixed"))

        run = self.run()

        assert run.verdict == Verdict.PASSED, f"verdict was {run.verdict!r}; stderr: {run.stderr!r}"
        assert not self.calls_to("/instances"), "instances were read for a fixed alert"

    @pytest.mark.parametrize(
        "fault",
        [
            pytest.param("another-commit", id="the-newest-analysis-is-of-another-commit"),
            pytest.param("another-key", id="only-another-analysis-key"),
            pytest.param("another-build-mode", id="only-another-build-mode"),
            pytest.param("error", id="processing-recorded-an-error"),
            pytest.param("pr-diff-range", id="the-sarif-lists-the-diff-range-pack"),
        ],
    )
    def test_an_analysis_that_is_not_the_runs_full_one_is_not_judged_naming_the_leg(self, fault: str) -> None:
        """A leg whose newest analysis is of another commit, key or build mode, has an error or judged the diff only.

        Args:
            fault: What is wrong with the leg's analysis.
        """
        good = analysis(101, ACTIONS_LEG, ref=self.ref)
        if fault == "another-commit":
            self.give_analyses(analysis(102, ACTIONS_LEG, ref=self.ref, sha="1" * 40), good)
        elif fault == "another-key":
            self.give_analyses(analysis(101, ACTIONS_LEG, ref=self.ref, key=".github/workflows/codeql.yml:codeql"))
        elif fault == "another-build-mode":
            self.give_analyses(analysis(101, {**ACTIONS_LEG, "build-mode": "autobuild"}, ref=self.ref))
        elif fault == "error":
            self.give_analyses(analysis(101, ACTIONS_LEG, ref=self.ref, error="processing failed"))
        else:
            self.give_analyses(good)
            self.answers[f"{API}/analyses/101"] = reply(sarif("codeql-action/pr-diff-range"))
        self.give_alerts()

        run = self.run()

        self.assert_not_judged_naming(run, json.dumps(ACTIONS_LEG), self.ref, SHA)
        assert not self.calls_to("/alerts"), "alerts were read though a leg had no full analysis"

    @pytest.mark.parametrize("read", ["analysis", "instance"])
    def test_an_environment_that_is_not_json_is_not_judged_naming_the_url_read(self, read: str) -> None:
        """An analysis's or an open alert's instance's `environment` that is not JSON is not judged, naming the read.

        Args:
            read: Whether the environment is an analysis's or an alert instance's.
        """
        if read == "analysis":
            self.give_analyses({**analysis(101, ACTIONS_LEG, ref=self.ref), "environment": "not json"})
            self.give_alerts()
            url = f"{API}/analyses?ref={self.ref}&per_page=100"
        else:
            self.give_legs(ACTIONS_LEG)
            self.give_alerts(alert())
            self.give_instances(6, {**instance(ACTIONS_LEG), "environment": "not json"})
            url = f"{API}/alerts/6/instances?ref={self.ref}"

        run = self.run()

        self.assert_not_judged_naming(run, url, "not JSON")

    def test_no_analysis_found_is_not_judged(self) -> None:
        """The analyses endpoint answering 404 is not judged, where it was once nothing to judge."""
        self.give_analyses(status=404)

        run = self.run()

        assert run.verdict == Verdict.NOT_JUDGED, f"verdict was {run.verdict!r}; stderr: {run.stderr!r}"

    @pytest.mark.parametrize(
        "failing",
        [
            pytest.param("analyses-403", id="403-on-the-analyses"),
            pytest.param("sarif-403", id="403-on-an-analysis-sarif"),
            pytest.param("alerts-403", id="403-on-the-alerts"),
            pytest.param("instances-403", id="403-on-the-instances"),
            pytest.param("analyses-503", id="503-on-the-analyses"),
            pytest.param("analyses-not-a-list", id="the-analyses-body-is-not-a-list"),
            pytest.param("alerts-not-a-list", id="the-alerts-body-is-not-a-list"),
        ],
    )
    def test_a_read_that_does_not_answer_with_its_list_is_not_judged(self, failing: str) -> None:
        """A 403 or 503 on a read, or a 200 body that is not a list, makes the run not judged.

        Args:
            failing: Which read fails and how.
        """
        self.give_legs(ACTIONS_LEG)
        self.give_alerts(alert())
        self.give_instances(6, instance(ACTIONS_LEG))
        analyses_url = f"{API}/analyses?ref={self.ref}&per_page=100"
        alerts_url = f"{API}/alerts?ref={self.ref}&per_page=100"
        failures: dict[str, tuple[str, Reply]] = {
            "analyses-403": (analyses_url, reply(None, 403)),
            "sarif-403": (f"{API}/analyses/101", reply(None, 403)),
            "alerts-403": (alerts_url, reply(None, 403)),
            "instances-403": (f"{API}/alerts/6/instances?ref={self.ref}", reply(None, 403)),
            "analyses-503": (analyses_url, reply(None, 503)),
            "analyses-not-a-list": (analyses_url, reply({"message": "no"})),
            "alerts-not-a-list": (alerts_url, reply({"message": "no"})),
        }
        url, answer = failures[failing]
        self.answers[url] = answer

        run = self.run()

        assert run.verdict == Verdict.NOT_JUDGED, f"verdict was {run.verdict!r}; stderr: {run.stderr!r}"

    @pytest.mark.parametrize("variable", ["GITHUB_REF", "GITHUB_SHA", "GITHUB_WORKFLOW_REF"])
    def test_a_run_variable_that_is_unset_is_not_judged_naming_it(self, variable: str) -> None:
        """A missing `GITHUB_REF`, `GITHUB_SHA` or `GITHUB_WORKFLOW_REF` is not judged, naming the variable.

        Args:
            variable: The variable left unset.
        """
        self.give_legs(ACTIONS_LEG)
        self.give_alerts()
        self.monkeypatch.setenv("GITHUB_REF", self.ref)
        self.monkeypatch.delenv(variable)
        try:
            verdict = check.main()
        except SystemExit as stop:
            verdict = Verdict(stop.code)
        stderr = self.capsys.readouterr().err

        assert verdict == Verdict.NOT_JUDGED, f"verdict was {verdict!r}; stderr: {stderr!r}"
        assert variable in stderr, f"standard error did not name {variable}: {stderr!r}"

    def test_the_analysis_key_comes_from_the_workflow_variable(self) -> None:
        """A workflow file of another name is the key the run's analyses carry."""
        self.monkeypatch.setenv("GITHUB_WORKFLOW_REF", f"{REPO}/.github/workflows/other.yml@refs/heads/main")
        self.give_analyses(analysis(101, ACTIONS_LEG, ref=self.ref, key=".github/workflows/other.yml:codeql"))
        self.give_alerts()

        run = self.run()

        assert run.verdict == Verdict.PASSED, f"verdict was {run.verdict!r}; stderr: {run.stderr!r}"

    def give_dismissed(
        self, *alerts: Mapping[str, Any], next_page: tuple[Mapping[str, Any], ...] | None = None
    ) -> None:
        """Serve the run's legs and the alerts, with no alert open.

        Args:
            *alerts: The alerts of the first page.
            next_page: The alerts of the second page, none when None.
        """
        self.give_legs(ACTIONS_LEG)
        self.give_alerts(*alerts, next_page=next_page)

    @pytest.mark.parametrize(
        ("level", "tags", "reason", "passes"),
        [
            pytest.param("high", ("security",), "false positive", True, id="security-false-positive"),
            pytest.param("high", ("security",), "used in tests", True, id="security-used-in-tests"),
            pytest.param("high", ("security",), "mitigated", True, id="security-mitigated"),
            pytest.param("high", ("security",), "won't fix", False, id="security-wont-fix"),
            pytest.param(None, ("security",), "won't fix", False, id="security-by-tags-alone-wont-fix"),
            pytest.param("medium", (), "won't fix", False, id="security-by-level-alone-wont-fix"),
            pytest.param(None, (), "won't fix", True, id="not-security-wont-fix"),
        ],
    )
    def test_a_dismissal_meets_the_rule_of_its_alert_class(
        self, level: str | None, tags: tuple[str, ...], reason: str, passes: bool
    ) -> None:
        """A security alert needs an accepted reason; any other alert passes with any reason and a comment.

        Args:
            level: The rule's security severity level.
            tags: The rule's tags.
            reason: The dismissal's reason.
            passes: Whether the run passes.
        """
        dismissed = alert(state="dismissed", level=level, tags=tags, reason=reason, comment="Reviewed by the owner.")
        self.give_dismissed(dismissed)

        run = self.run()

        assert run.verdict == (Verdict.PASSED if passes else Verdict.FAILED), (
            f"verdict was {run.verdict!r}; stderr: {run.stderr!r}"
        )
        if not passes:
            for needle in ("6", dismissed["rule"]["id"], "security", dismissed["html_url"]):
                assert needle in run.stderr, f"the failure did not name {needle!r}: {run.stderr!r}"

    @pytest.mark.parametrize("comment", [None, "", "   \n"], ids=["null", "empty", "whitespace"])
    def test_a_dismissal_without_a_comment_fails_naming_the_alert(self, comment: str | None) -> None:
        """A dismissal whose comment is null, empty or whitespace fails, naming the alert.

        Args:
            comment: The dismissal's comment.
        """
        self.give_dismissed(alert(state="dismissed", reason="false positive", comment=comment))

        run = self.run()

        assert run.verdict == Verdict.FAILED, f"verdict was {run.verdict!r}; stderr: {run.stderr!r}"
        assert "6" in run.stderr, f"the failure did not name alert 6: {run.stderr!r}"

    def test_a_dismissal_with_no_reason_fails(self) -> None:
        """A dismissal with a comment and no reason fails."""
        self.give_dismissed(alert(state="dismissed", reason=None, comment="Reviewed."))

        run = self.run()

        assert run.verdict == Verdict.FAILED, f"verdict was {run.verdict!r}; stderr: {run.stderr!r}"

    def test_a_failing_dismissal_on_the_second_page_fails(self) -> None:
        """A dismissal with no comment on the alerts' second page fails the run."""
        self.give_dismissed(
            alert(1, state="fixed"), next_page=(alert(6, state="dismissed", reason="false positive", comment=None),)
        )

        run = self.run()

        assert run.verdict == Verdict.FAILED, f"verdict was {run.verdict!r}; stderr: {run.stderr!r}"
