"""Specifies `secret_scan`: gitleaks' default rules over the commit range an event names, in three parts.

The parts run in the order `configuration`, `history`, `records`, each under a `secret_scan: <part>` header. A finding
is printed redacted with its file, line, commit and rule, so no secret text reaches either stream. The two secrets of
the seed are built from fragments, since wise-ci's own history is scanned and a literal would be a finding in it.
Every line the check words itself is asserted whole.
"""

import shutil
import subprocess
from pathlib import Path
from typing import Any, cast

import pytest

from wise_ci import _testing
from wise_ci._runner import Verdict
from wise_ci._testing import wiring
from wise_ci._testing.github import pull_request_event, write_event
from wise_ci._testing.gitleaks import MARKER
from wise_ci._testing.repo import FixtureRepo, Run
from wise_ci.secret_scan import check, fixtures

CHECK = "secret_scan"
PARTS = ("configuration", "history", "records")
SEED_FILE = "keys.txt"
AWS = "AKIA" + "Z7QXN4PLMW3KDJ5T"
GITHUB = "ghp_" + "wK3nQ8vL2xRt7YbZ5mC9dF4hJ6sA1eP0uXiB"
SECRETS = (AWS, GITHUB)
ALLOW = f"  # {MARKER} -- the documented example"
BARE_ALLOW = f"  # {MARKER}"
IGNORE_FILE = ".gitleaksignore"
REASON = "# the documented example key"
ALLOWLIST_TOML = "[extend]\nuseDefault = true\n\n[[allowlists]]\npaths = ['''keys\\.txt''']\n"
TOML_FILE = ".gitleaks.toml"
TOML_LINE = f"{TOML_FILE} is tracked: secret_scan runs gitleaks' default rules and never reads it (LANG-2); remove it"
UNTRACKED_IGNORE_LINE = (
    f"not judged: {IGNORE_FILE} is not tracked: gitleaks reads it from the working tree, "
    "so this run would be more lenient than CI's; track it or remove it"
)
MISSING_SHA = "f" * 40


def seed_text(first: str = "", second: str = "") -> str:
    """Write the two-finding seed: an AWS access key on line 1 and a GitHub token on line 2.

    Args:
        first: What follows the key on line 1.
        second: What follows the token on line 2.

    Returns:
        The seed file's text.
    """
    return f"aws = {AWS}{first}\ntoken = {GITHUB}{second}\n"


def findings(commit: str) -> list[str]:
    """Write the two lines the seed's findings print, in the order gitleaks reports them.

    Args:
        commit: The commit holding the seed.

    Returns:
        `<file>:<line>: <rule> in <commit>` for each.
    """
    return [f"{SEED_FILE}:1: aws-access-token in {commit}", f"{SEED_FILE}:2: github-pat in {commit}"]


def lines_of(run: Run, part: str) -> list[str]:
    """Read the lines of one part's section.

    Args:
        run: The run.
        part: The part.

    Returns:
        The section's non-empty lines.
    """
    return [line for line in _testing.sections(run.output, CHECK).get(part, "").splitlines() if line]


def fingerprint(commit: str, rule: str, line: int) -> str:
    """Write a `.gitleaksignore` fingerprint of a finding in the seed file.

    Args:
        commit: The commit holding the finding.
        rule: The rule's ID.
        line: The finding's line.

    Returns:
        `<commit>:<file>:<rule>:<line>`.
    """
    return f"{commit}:{SEED_FILE}:{rule}:{line}"


class TestSecretScan:
    """`secret_scan` launched over a repository whose history a case builds, with the event it names."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Start the valid repository, uncommitted, and a directory for the event file.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        self.directory = tmp_path / "event"
        self.directory.mkdir()
        self.monkeypatch = monkeypatch

    def head(self) -> str:
        """Read the commit the repository is on.

        Returns:
            Its full sha.
        """
        return self.repo.run("git", "rev-parse", "HEAD").strip()

    def history(self, seed_at: str, text: str | None = None) -> tuple[str, str, str]:
        """Commit a base, the seed and a head, the seed inside the range, before its base or in the first commit.

        Args:
            seed_at: `inside` for the order base, seed, head; `before` or `first` for the seed in the first commit,
                then the base and the head.
            text: The seed file's text; the two-finding seed when None.

        Returns:
            The shas of the base, the seed's commit and the head.
        """
        seed = seed_text() if text is None else text
        if seed_at == "inside":
            self.repo.commit()
            base = self.head()
            self.repo.write(SEED_FILE, seed)
            self.repo.commit()
            holder = self.head()
        else:
            self.repo.write(SEED_FILE, seed)
            self.repo.commit()
            holder = self.head()
            self.repo.commit()
            base = self.head()
        self.repo.commit()
        return base, holder, self.head()

    def event(self, name: str, payload: dict[str, object]) -> dict[str, str]:
        """Write an event file and name it for a launch.

        Args:
            name: The event's name.
            payload: Its payload.

        Returns:
            `GITHUB_EVENT_PATH` and `GITHUB_EVENT_NAME` for `launch`.
        """
        path = write_event(self.directory, self.monkeypatch, payload)
        return {"GITHUB_EVENT_PATH": str(path), "GITHUB_EVENT_NAME": name}

    def pull_request(self, base: str, head: str) -> dict[str, str]:
        """Write a pull request event over two commits.

        Args:
            base: The base commit.
            head: The head commit.

        Returns:
            The variables for `launch`.
        """
        return self.event("pull_request", pull_request_event(base_sha=base, head_sha=head))

    def assert_no_secret_printed(self, run: Run) -> None:
        """Assert neither stream holds either secret.

        Args:
            run: The run.
        """
        for secret in SECRETS:
            assert secret not in run.output, f"standard output holds a secret:\n{run.output}"
            assert secret not in run.stderr, f"standard error holds a secret:\n{run.stderr}"

    def test_a_repository_with_one_commit_and_no_secret_passes_with_every_part_in_order(self) -> None:
        """One commit holding no secret passes, each part printed under its own header."""
        self.repo.commit()

        run = self.repo.launch(CHECK)

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(_testing.sections(run.output, CHECK)) == list(PARTS), f"output:\n{run.output}"
        assert lines_of(run, "history") == [], f"history's section was {lines_of(run, 'history')!r}"

    def test_a_pull_request_with_the_seed_inside_its_range_fails_printing_both_findings_redacted(self) -> None:
        """Both findings print with file, line, commit and rule on one line each; no secret text is in either stream."""
        base, seed, head = self.history("inside")

        run = self.repo.launch(CHECK, **self.pull_request(base, head))

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        for line in findings(seed):
            assert line in lines_of(run, "history"), f"history's section was {lines_of(run, 'history')!r}"
        self.assert_no_secret_printed(run)

    def test_a_pull_request_whose_range_starts_after_the_seed_passes(self) -> None:
        """The same seed in a commit before the base is outside `<base>..<head>`, so nothing is found."""
        base, _seed, _head = self.history("before")
        self.repo.commit()
        head = self.head()

        run = self.repo.launch(CHECK, **self.pull_request(base, head))

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert lines_of(run, "history") == [f"{base}..{head}: 2 commits scanned"], (
            f"history's section was {lines_of(run, 'history')!r}"
        )

    @pytest.mark.parametrize(
        "pair",
        [
            pytest.param("base-equal-to-head", id="base-equal-to-head"),
            pytest.param("head-an-ancestor-of-its-base", id="head-an-ancestor-of-its-base"),
        ],
    )
    def test_a_range_holding_no_commit_is_not_judged_naming_it_and_the_history_is_not_scanned(self, pair: str) -> None:
        """Gitleaks over zero commits would pass as a scan does: the range is not judged, its section that one line.

        Args:
            pair: `base-equal-to-head` for the head as both ends; `head-an-ancestor-of-its-base` for the ends swapped.
        """
        base, _seed, head = self.history("inside")
        start, end = (head, head) if pair == "base-equal-to-head" else (head, base)

        run = self.repo.launch(CHECK, **self.pull_request(start, end))

        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert lines_of(run, "history") == [f"not judged: {start}..{end} holds no commit"], (
            f"history's section was {lines_of(run, 'history')!r}"
        )

    def test_a_local_run_with_the_seed_in_the_first_commit_walks_the_whole_history_and_fails(self) -> None:
        """With no event file the whole history reaches gitleaks, so the first commit's seed is found."""
        _base, seed, _head = self.history("first")

        run = self.repo.launch(CHECK)

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        for line in findings(seed):
            assert line in lines_of(run, "history"), f"history's section was {lines_of(run, 'history')!r}"
        self.assert_no_secret_printed(run)

    def test_a_secret_added_and_deleted_inside_the_range_still_fails(self) -> None:
        """The head's tree holds no secret, but a commit of the range added it, so the scan of commits finds it."""
        base, seed, _head = self.history("inside")
        self.repo.remove(SEED_FILE)
        self.repo.commit()

        run = self.repo.launch(CHECK, **self.pull_request(base, self.head()))

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        for line in findings(seed):
            assert line in lines_of(run, "history"), f"history's section was {lines_of(run, 'history')!r}"

    @pytest.mark.parametrize("clone", ["shallow", "unreachable"])
    def test_a_range_whose_base_the_clone_does_not_hold_is_not_judged_naming_the_commit(
        self, tmp_path: Path, clone: str
    ) -> None:
        """A depth-one clone, and a `before` no longer reachable, each lack the base: not judged, never a pass.

        Args:
            tmp_path: The case's temporary directory.
            clone: `shallow` for a depth-one clone whose base was never fetched; `unreachable` for a base that names
                a commit no clone holds.
        """
        base, _seed, head = self.history("inside")
        missing = base
        if clone == "shallow":
            shallow = tmp_path / "shallow"
            self.repo.run("git", "clone", "-q", "--depth", "1", f"file://{self.repo.root}", str(shallow))
            shutil.rmtree(self.repo.root)
            shutil.move(shallow, self.repo.root)
        else:
            missing = MISSING_SHA

        run = self.repo.launch(CHECK, **self.pull_request(missing, head))

        line = f"not judged: commit {missing} is not in this clone"
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert line in lines_of(run, "history"), f"history's section was {lines_of(run, 'history')!r}"

    def test_a_payload_missing_its_key_is_not_judged_and_gitleaks_does_not_run(self) -> None:
        """A pull request payload with no base sha ends `history` not judged; the seed inside is never scanned."""
        _base, _seed, head = self.history("inside")
        event = self.event("pull_request", {"pull_request": {"head": {"sha": head}, "base": {}}})

        run = self.repo.launch(CHECK, **event)

        line = "not judged: pull_request payload has no pull_request.base.sha"
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert lines_of(run, "history") == [line], f"history's section was {lines_of(run, 'history')!r}"

    def test_an_event_file_that_does_not_exist_is_not_judged(self) -> None:
        """`GITHUB_EVENT_PATH` naming no file ends the check not judged, on the line `_github` words."""
        self.repo.commit()
        missing = str(self.directory / "no-such-event.json")

        run = self.repo.launch(CHECK, GITHUB_EVENT_PATH=missing, GITHUB_EVENT_NAME="pull_request")

        line = f"cannot read the event at {missing}: [Errno 2] No such file or directory: '{missing}'"
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert line in run.stderr.splitlines(), f"standard error was {run.stderr!r}"

    def test_an_untracked_gitleaks_toml_allowlisting_the_seed_still_fails_with_both_findings(self) -> None:
        """Nothing reads the repository's `.gitleaks.toml`, so its allowlist hides nothing."""
        _base, seed, _head = self.history("first")
        self.repo.write(TOML_FILE, ALLOWLIST_TOML, tracked=False)

        run = self.repo.launch(CHECK)

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        for line in findings(seed):
            assert line in lines_of(run, "history"), f"history's section was {lines_of(run, 'history')!r}"

    @pytest.mark.parametrize("variable", ["GITLEAKS_CONFIG", "GITLEAKS_CONFIG_TOML"])
    def test_a_configuration_in_the_environment_allowlisting_the_seed_still_fails_with_both_findings(
        self, tmp_path: Path, variable: str
    ) -> None:
        """Neither `GITLEAKS_CONFIG` nor `GITLEAKS_CONFIG_TOML` reaches gitleaks, so the allowlist hides nothing.

        Args:
            tmp_path: The case's temporary directory.
            variable: The variable that names or holds the allowlisting configuration.
        """
        _base, seed, _head = self.history("first")
        allowlist = tmp_path / "allowlist.toml"
        allowlist.write_text(ALLOWLIST_TOML)
        value = str(allowlist) if variable == "GITLEAKS_CONFIG" else ALLOWLIST_TOML

        run = self.repo.launch(CHECK, **{variable: value})

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        for line in findings(seed):
            assert line in lines_of(run, "history"), f"history's section was {lines_of(run, 'history')!r}"

    def test_an_untracked_gitleaksignore_is_not_judged_naming_it_and_history_does_not_run(self) -> None:
        """Gitleaks would read the file from the working tree, so the check refuses and stops after `configuration`."""
        _base, seed, _head = self.history("first")
        self.repo.write(IGNORE_FILE, f"{fingerprint(seed, 'aws-access-token', 1)}\n", tracked=False)

        run = self.repo.launch(CHECK)

        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(_testing.sections(run.output, CHECK)) == ["configuration"], f"output:\n{run.output}"
        assert lines_of(run, "configuration") == [UNTRACKED_IGNORE_LINE], f"output:\n{run.output}"

    def test_a_staged_gitleaksignore_hides_its_finding_and_fails_with_the_other_one_only(self) -> None:
        """The same file staged is tracked: the aws finding is ignored, the token's finding is printed."""
        _base, seed, _head = self.history("first")
        self.repo.write(IGNORE_FILE, f"{REASON}\n{fingerprint(seed, 'aws-access-token', 1)}\n")

        run = self.repo.launch(CHECK)

        shown = lines_of(run, "history")
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert findings(seed)[1] in shown, f"history's section was {shown!r}"
        assert findings(seed)[0] not in shown, f"history's section was {shown!r}"

    def test_a_tracked_gitleaks_toml_fails_printing_the_line_that_names_it(self) -> None:
        """A tracked `.gitleaks.toml` is never read, so `configuration` fails and says so."""
        self.repo.write(TOML_FILE, ALLOWLIST_TOML)
        self.repo.commit()

        run = self.repo.launch(CHECK)

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert lines_of(run, "configuration") == [TOML_LINE], f"output:\n{run.output}"

    def test_a_gitleaksignore_fingerprint_with_a_trailing_comment_hides_nothing(self) -> None:
        """Gitleaks folds the comment into the fingerprint, so the finding it names is still printed."""
        _base, seed, _head = self.history("first")
        self.repo.write(IGNORE_FILE, f"{REASON}\n{fingerprint(seed, 'aws-access-token', 1)} # a trailing comment\n")

        run = self.repo.launch(CHECK)

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert findings(seed)[0] in lines_of(run, "history"), f"history's section was {lines_of(run, 'history')!r}"

    def test_a_gitleaks_allow_with_a_reason_on_each_seed_line_passes(self) -> None:
        """Each finding is recorded where it occurs, and each record suppresses a finding, so every part passes."""
        self.history("first", seed_text(ALLOW, ALLOW))

        run = self.repo.launch(CHECK)

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"

    def test_a_gitleaks_allow_with_no_reason_fails_records_naming_its_line(self) -> None:
        """The bare record on line 1 is reported by `records`; line 2's record, which has a reason, is not."""
        self.history("first", seed_text(BARE_ALLOW, ALLOW))

        run = self.repo.launch(CHECK)

        shown = lines_of(run, "records")
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert shown == [f"{SEED_FILE}:1: {MARKER} has no reason"], f"records' section was {shown!r}"

    def test_a_gitleaksignore_fingerprint_with_no_reason_fails_records_naming_it(self) -> None:
        """A fingerprint with no `#` line above it is reported by `records` at its line."""
        _base, seed, _head = self.history("first")
        self.repo.write(IGNORE_FILE, f"{fingerprint(seed, 'aws-access-token', 1)}\n")

        run = self.repo.launch(CHECK)

        shown = lines_of(run, "records")
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert shown == [f"{IGNORE_FILE}:1: fingerprint has no reason"], f"records' section was {shown!r}"

    def test_a_gitleaks_allow_on_a_line_holding_no_secret_fails_records_as_suppressing_nothing(self) -> None:
        """The record on a harmless line suppresses no finding, so `records` fails on the line `<path>:<line>`."""
        self.repo.write("notes.txt", f"nothing secret is on this line{ALLOW}\n")
        self.repo.commit()

        run = self.repo.launch(CHECK)

        shown = lines_of(run, "records")
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert shown == ["notes.txt:1: suppresses no finding"], f"records' section was {shown!r}"

    def test_a_gitleaksignore_entry_matching_no_finding_of_its_file_fails_records_naming_its_rule(self) -> None:
        """The entry names the aws rule on line 2, which holds the token: no finding of that rule is on that line."""
        _base, seed, _head = self.history("first")
        self.repo.write(IGNORE_FILE, f"{REASON}\n{fingerprint(seed, 'aws-access-token', 2)}\n")

        run = self.repo.launch(CHECK)

        shown = lines_of(run, "records")
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert shown == [f"{IGNORE_FILE}:2: aws-access-token suppresses no finding"], f"records' section was {shown!r}"

    @pytest.mark.parametrize(
        ("entry", "tree", "lines", "verdict"),
        [
            pytest.param(
                f"{SEED_FILE}:aws-access-token:1", None, [], "failed", id="a-fingerprint-with-no-commit-reads-the-tree"
            ),
            pytest.param(
                f"{MISSING_SHA}:{SEED_FILE}:aws-access-token:1",
                None,
                [f"not judged: commit {MISSING_SHA} is not in this clone"],
                "not judged",
                id="a-commit-the-clone-lacks",
            ),
            pytest.param(
                "{seed}:absent.txt:aws-access-token:1",
                None,
                [f"{IGNORE_FILE}:2: aws-access-token suppresses no finding"],
                "failed",
                id="a-file-absent-at-a-present-commit",
            ),
            pytest.param(
                f"{SEED_FILE}:aws-access-token:1",
                "absent",
                [f"{IGNORE_FILE}:2: aws-access-token suppresses no finding"],
                "failed",
                id="a-fingerprint-with-no-commit-whose-file-is-absent-from-the-tree",
            ),
            pytest.param(
                f"{SEED_FILE}:aws-access-token:1",
                f"aws = {AWS}\n\xff\n".encode("latin-1"),
                [],
                "failed",
                id="a-tree-file-holding-an-undecodable-byte-beside-its-secret",
            ),
        ],
    )
    def test_each_form_of_a_gitleaksignore_fingerprint_is_judged_against_the_text_it_names(
        self, entry: str, tree: str | bytes | None, lines: list[str], verdict: str
    ) -> None:
        """The entry on line 2 is read at its commit, or from the working tree with none, and judged by its rule.

        Args:
            entry: The fingerprint, `{seed}` standing for the seed's commit.
            tree: What the seed file becomes in the working tree after its commit: `absent` removes it, None keeps it.
            lines: The `records` section.
            verdict: The run's verdict.
        """
        _base, seed, _head = self.history("first")
        self.repo.write(IGNORE_FILE, f"{REASON}\n{entry.format(seed=seed)}\n")
        if tree is not None:
            self.repo.seed({SEED_FILE: None if tree == "absent" else tree})

        run = self.repo.launch(CHECK)

        assert run.verdict == verdict, f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert lines_of(run, "records") == lines, f"records' section was {lines_of(run, 'records')!r}"


class TestStatusTable:
    """A tool's error status is not judged, with no repository change: gitleaks answers one status, the rest run."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Commit a seed recorded by the allow comment, then an ignore file with an entry, and make it the cwd.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
        """
        repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(repo)
        repo.write(SEED_FILE, seed_text(ALLOW, ALLOW))
        repo.commit()
        self.seed = repo.run("git", "rev-parse", "HEAD").strip()
        repo.write(IGNORE_FILE, f"{REASON}\n{fingerprint(self.seed, 'aws-access-token', 1)}\n")
        repo.commit()
        monkeypatch.chdir(repo.root)

    def answer(self, monkeypatch: pytest.MonkeyPatch, subcommand: str, status: int) -> None:
        """Make the first gitleaks call of a subcommand exit with a status, writing no report; every other runs.

        Args:
            monkeypatch: The case's patcher.
            subcommand: `git`, `dir` or `stdin`.
            status: The exit status.
        """
        seen = {"answered": False}

        def run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            """Answer the chosen call, and pass every other through.

            Args:
                args: The command.
                **kwargs: The call's keyword arguments.

            Returns:
                The completed process.
            """
            words = [str(word) for word in args]
            if not seen["answered"] and Path(words[0]).name == "gitleaks" and words[1:2] == [subcommand]:
                seen["answered"] = True
                return subprocess.CompletedProcess(args, status, stdout="", stderr="")
            return real(args, **cast(dict[str, Any], kwargs))

        real = subprocess.run
        monkeypatch.setattr(subprocess, "run", run)

    def test_an_exit_other_than_0_and_1_makes_history_not_judged_naming_gitleaks(
        self, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
    ) -> None:
        """Status 2 from the scan of the history is not a finding and not a pass.

        Args:
            monkeypatch: The case's patcher.
            capfd: Captures what the check prints, at the descriptor, since mise streams its installs to standard error.
        """
        self.answer(monkeypatch, "git", 2)

        verdict = check.main()

        found = _testing.sections(capfd.readouterr().out, CHECK)
        assert verdict == Verdict.NOT_JUDGED, f"verdict was {verdict!r}, expected NOT_JUDGED"
        assert "not judged: gitleaks exited 2" in found["history"].splitlines(), f"history's section was {found!r}"

    def test_status_1_with_no_report_makes_history_not_judged(
        self, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
    ) -> None:
        """Status 1 means findings, and a report that is missing lists none, so nothing was judged.

        Args:
            monkeypatch: The case's patcher.
            capfd: Captures what the check prints, at the descriptor, since mise streams its installs to standard error.
        """
        self.answer(monkeypatch, "git", 1)

        verdict = check.main()

        found = _testing.sections(capfd.readouterr().out, CHECK)
        assert verdict == Verdict.NOT_JUDGED, f"verdict was {verdict!r}, expected NOT_JUDGED"
        assert "not judged: gitleaks wrote no readable report" in found["history"].splitlines(), (
            f"history's section was {found['history']!r}"
        )

    @pytest.mark.parametrize(
        ("subcommand", "line"),
        [
            pytest.param(
                "dir", "not judged: gitleaks exited 2 over the rerun without allow comments", id="allow-comments-dir"
            ),
            pytest.param("stdin", None, id="entry-stdin"),
        ],
    )
    def test_a_rerun_that_exits_other_than_0_and_1_makes_records_not_judged(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        subcommand: str,
        line: str | None,
    ) -> None:
        """The `dir --ignore-gitleaks-allow` rerun, or the `stdin` run of an entry, exiting 2 makes `records` not judged.

        Args:
            monkeypatch: The case's patcher.
            capfd: Captures what the check prints, at the descriptor, since mise streams its installs to standard error.
            subcommand: The rerun's gitleaks subcommand.
            line: The line `records` holds, none when the entry's own words apply.
        """
        self.answer(monkeypatch, subcommand, 2)

        verdict = check.main()

        found = _testing.sections(capfd.readouterr().out, CHECK)
        expected = line or f"not judged: gitleaks exited 2 over {SEED_FILE}'s text at {self.seed}"
        assert verdict == Verdict.NOT_JUDGED, f"verdict was {verdict!r}, expected NOT_JUDGED"
        assert expected in found["records"].splitlines(), f"records' section was {found['records']!r}"


class TestWiring(wiring.MiseWiring, wiring.UntouchedTree):
    """The shapes every static check carries, instantiated for `secret_scan`.

    Attributes:
        CHECK: The check's name.
        build_valid: The check's builder of its valid repository.
    """

    CHECK = CHECK
    build_valid = staticmethod(fixtures.build_valid)
