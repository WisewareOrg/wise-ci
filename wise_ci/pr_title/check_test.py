"""Specifies `pr_title`, which enforces PROC-009 by handing the pull request's title to the real commitlint.

PROC-009 is in WisewareOrg/.github PROCESS.md: the pull request title, which becomes the commit that reaches the
default branch under squash-merge, must be a Conventional Commit. The pull request comes from the event payload at
`GITHUB_EVENT_PATH` and its title from the pull request's API endpoint, mocked in place of `_github.request`. The title
cases run the real commitlint from the session's warm install (`npm_cache`), from a temporary directory that is not a
git repository.

A must-fail case asserts the verdict `FAILED` and that this suite's one pinned rule id appears in commitlint's own
output, read through `capfd`, which catches a child's inherited file descriptors. A second rule id commitlint also
reports for the same title is not asserted away, since this suite pins one id per title, not an exhaustive set.
"""

import json
import subprocess
from email.message import Message
from pathlib import Path

import pytest

from wise_ci import _github, _npm, _testing
from wise_ci._runner import Verdict
from wise_ci._testing.github import Call, GithubMock
from wise_ci.pr_title import check

REPO = "WisewareOrg/wise-ci"
PULL_NUMBER = 7
PULL_URL = f"https://api.github.com/repos/{REPO}/pulls/{PULL_NUMBER}"
FEATURE_BRANCH = "task_7-a_branch"

NO_PULL_REQUEST_EVENTS = [
    pytest.param({"ref": "refs/heads/main", "repository": {"default_branch": "main"}}, id="push"),
    pytest.param({"merge_group": {"head_ref": "gh-readonly-queue/main/pr-7"}}, id="merge_group"),
]

MUST_PASS_TITLES = [
    "feat: add a thing",
    "fix(scope): repair it",
    "chore(deps): update x",
    "feat(deps-dev): bump x",
    "feat!: breaking change",
    "fix: handle API errors",
    "feat: " + "x" * 94,  # a 100-character header
    "feat: add a thing\n",  # a trailing newline makes no difference
]

MUST_FAIL_TITLES = [
    ("nope", "type-empty"),
    ("Feat: x", "type-case"),
    ("foo: x", "type-enum"),
    ("feat(Scope): x", "scope-case"),
    ("feat(Backend): x", "scope-case"),
    ("feat: X Is Start Case", "subject-case"),
    ("feat: Add retry to the uploader", "subject-case"),
    ("feat: x.", "subject-full-stop"),
    ("feat: " + "x" * 95, "header-max-length"),  # 101 characters
    ("feat:no space", "subject-empty"),
    ("fixup! feat: x", "type-empty"),
    ("squash! feat: x", "type-empty"),
    ("Merge branch 'main' into x", "type-empty"),
    ("Merge pull request #1 from o/b", "type-empty"),
    ('Revert "feat: x"', "type-empty"),
]

COMMITLINT_PACKAGES = ("@commitlint/cli", "@commitlint/config-conventional")

SECRETS = {"GITHUB_TOKEN": "ghp_kept_out", "PR_TITLE_SENTINEL": "kept-out"}


@pytest.mark.usefixtures("npm_cache")
class TestPrTitle:
    """`pr_title`'s `main` over a mocked pull request endpoint, running the real commitlint."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]) -> None:
        """Work from a directory that is not a git repository, name the repository and keep what the check prints.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
            capfd: Captures what the check and its children print.
        """
        self.tmp_path = tmp_path
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        self.github = GithubMock({})
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("GITHUB_REPOSITORY", REPO)

    def write_event(self, event: dict[str, object]) -> None:
        """Write an event payload and point `GITHUB_EVENT_PATH` at it.

        Args:
            event: The payload.
        """
        path = self.tmp_path / "event.json"
        path.write_text(json.dumps(event))
        self.monkeypatch.setenv("GITHUB_EVENT_PATH", str(path))

    def judge(self, reply: tuple[int, object] | None, head_ref: str = FEATURE_BRANCH) -> Verdict:
        """Run `main` on a pull request event whose endpoint answers `reply`.

        Args:
            reply: The pull request endpoint's status and body, or None for no answer at all.
            head_ref: The pull request's head branch.

        Returns:
            What `main` returned.
        """
        answers = {} if reply is None else {PULL_URL: (reply[0], Message(), reply[1])}
        self.github = GithubMock(answers)
        self.monkeypatch.setattr(_github, "request", self.github.request)
        self.write_event(
            {
                "pull_request": {"number": PULL_NUMBER, "head": {"ref": head_ref, "sha": "abc123"}},
                "repository": {"default_branch": "main"},
            }
        )
        return check.main()

    def judge_title(self, title: str, head_ref: str = FEATURE_BRANCH) -> Verdict:
        """Run `main` on a pull request whose endpoint answers a title.

        Args:
            title: The pull request's title.
            head_ref: The pull request's head branch.

        Returns:
            What `main` returned.
        """
        return self.judge((200, {"title": title}), head_ref)

    @pytest.mark.parametrize("title", MUST_PASS_TITLES)
    def test_a_title_commitlint_accepts_passes(self, title: str) -> None:
        """A title commitlint accepts passes, read from the pull request's endpoint.

        Args:
            title: The pull request title.
        """
        verdict = self.judge_title(title)

        assert verdict is Verdict.PASSED, f"{title!r} was judged {verdict.name}, expected PASSED"
        assert self.github.calls == [Call(PULL_URL, None)], "the title was not read from the pull request's endpoint"

    @pytest.mark.parametrize(("title", "rule_id"), MUST_FAIL_TITLES)
    def test_a_title_commitlint_rejects_fails_with_its_rule_id(self, title: str, rule_id: str) -> None:
        """A title commitlint rejects fails, and its rule id appears in commitlint's output.

        Args:
            title: The pull request title.
            rule_id: The rule id the output must report.
        """
        verdict = self.judge_title(title)

        assert verdict is Verdict.FAILED, f"{title!r} was judged {verdict.name}, expected FAILED"
        output = self.capfd.readouterr().out
        assert f"[{rule_id}]" in output, f"commitlint's output for {title!r} did not report [{rule_id}]: {output!r}"

    def test_a_dependabot_branch_is_exempt_without_reading_the_title(self) -> None:
        """An exempt branch passes and its title is never fetched."""
        verdict = self.judge(None, head_ref="dependabot/npm_and_yarn/x")

        assert verdict is Verdict.PASSED, f"an exempt branch was judged {verdict.name}"
        assert "exempt" in self.capfd.readouterr().out, "the exemption was not stated"
        assert self.github.calls == [], "an exempt branch's title was read"

    def test_a_dependabot_branch_is_exempt_even_with_a_failing_title(self) -> None:
        """An exempt branch passes whatever its title."""
        verdict = self.judge_title("nope", head_ref="dependabot/npm_and_yarn/x")

        assert verdict is Verdict.PASSED, f"an exempt branch with a failing title was judged {verdict.name}"

    def test_a_renovate_branch_is_not_exempt(self) -> None:
        """PROC-009 exempts only `dependabot/*`: Renovate's titles are still checked."""
        verdict = self.judge_title("nope", head_ref="renovate/x")

        assert verdict is Verdict.FAILED, f"PROC-009 exempts only dependabot/*; renovate/x was judged {verdict.name}"
        assert "[type-empty]" in self.capfd.readouterr().out, "the renovate branch's title was not judged by commitlint"

    @pytest.mark.parametrize("event", NO_PULL_REQUEST_EVENTS)
    def test_an_event_with_no_pull_request_has_nothing_to_judge(self, event: dict[str, object]) -> None:
        """An event with no pull request has nothing to judge and reaches no API.

        Args:
            event: The payload.
        """
        self.monkeypatch.setattr(_github, "request", self.github.request)
        self.write_event(event)

        verdict = check.main()

        assert verdict is Verdict.NOTHING_TO_JUDGE, f"an event with no pull request was judged {verdict.name}"
        assert self.github.calls == [], "an event with no pull request reached the API"

    @pytest.mark.parametrize("title", ["", "   "], ids=["empty", "whitespace-only"])
    def test_an_empty_title_fails(self, title: str) -> None:
        """An empty or whitespace-only title fails with the empty-title message.

        Args:
            title: The pull request title.
        """
        verdict = self.judge_title(title)

        assert verdict is Verdict.FAILED, f"the title {title!r} was judged {verdict.name}"
        assert self.capfd.readouterr().err.strip() == "pr_title: the pull request title is empty"

    def test_an_api_error_fetching_the_title_is_not_a_pass(self) -> None:
        """An API error fetching the title is no pass; only that it fails closed is pinned."""
        verdict = self.judge((500, None))

        assert verdict in (Verdict.FAILED, Verdict.NOT_JUDGED), f"an API error was judged {verdict.name}"

    def test_commitlint_runs_under_the_npm_child_environment_alone(self) -> None:
        """Commitlint's child receives exactly `_npm.child_env()`, with secrets in the caller's environment."""
        environments: list[dict[str, str]] = []

        def record_run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            """Record the `env` of a child start; answer success.

            Args:
                args: The command.
                **kwargs: The call's keyword arguments.

            Returns:
                A successful completed process.
            """
            env = kwargs["env"]
            assert isinstance(env, dict), f"subprocess.run was called with env={env!r}, expected a mapping"
            environments.append(dict(env))
            return subprocess.CompletedProcess(args, 0)

        self.monkeypatch.setattr(subprocess, "run", record_run)
        for name, value in SECRETS.items():
            self.monkeypatch.setenv(name, value)

        self.judge_title("feat: add a thing")

        received = [sorted(environment) for environment in environments]
        assert environments == [_npm.child_env()], (
            f"commitlint was started with the variables {received}, expected one child with {sorted(_npm.child_env())}"
        )

    def test_the_tool_runs_from_its_own_install_not_the_callers_node(self) -> None:
        """With a decoy `node` first on `PATH`, commitlint still runs, so it runs from its own install."""
        self.monkeypatch.setenv("PATH", _testing.decoy_path(self.tmp_path / "decoy"))

        verdict = self.judge_title("feat: add a thing")

        assert verdict is Verdict.PASSED, f"commitlint did not run from its install under a decoy node: {verdict.name}"


def test_commitlint_packages_are_production_dependencies() -> None:
    """Commitlint's packages are production dependencies, so an install that omits dev ones still has them."""
    package = json.loads(Path(check.__file__).with_name("package.json").read_text())

    for name in COMMITLINT_PACKAGES:
        assert name in package.get("dependencies", {}), f"{name} is not a production dependency"
        assert name not in package.get("devDependencies", {}), f"{name} is also a development dependency"
