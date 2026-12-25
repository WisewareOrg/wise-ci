"""Specifies how a check's steps run over a language's tracked files."""

from pathlib import Path

import pytest

from wise_ci import _steps
from wise_ci._runner import Verdict
from wise_ci._steps import Step
from wise_ci._testing.repo import FixtureRepo


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FixtureRepo:
    """Make a repository tracking `a/one.txt` and `two.txt` the working directory.

    Args:
        tmp_path: The case's temporary directory.
        monkeypatch: The case's patcher.

    Returns:
        The repository.
    """
    made = FixtureRepo(tmp_path / "repo")
    made.write("a/one.txt", "1\n")
    made.write("two.txt", "2\n")
    monkeypatch.chdir(made.root)
    return made


def test_no_matching_file_has_nothing_to_judge(repo: FixtureRepo) -> None:
    """A check whose globs match no tracked file runs no step.

    Args:
        repo: The repository.
    """
    assert _steps.run("x", ("*.go",), (Step("never", ("false",)),)) == Verdict.NOTHING_TO_JUDGE


def test_every_step_runs_and_any_failure_fails(repo: FixtureRepo, capfd: pytest.CaptureFixture[str]) -> None:
    """A failing step does not stop the next, and the verdict is failed.

    Args:
        repo: The repository.
        capfd: The captured output.
    """
    steps = (Step("fails", ("false",)), Step("passes", ("echo", "{files}")))

    assert _steps.run("x", ("*.txt",), steps) == Verdict.FAILED
    assert "x: passes\na/one.txt two.txt\n" in capfd.readouterr().out


def test_an_each_step_runs_in_each_files_directory_and_skips_when_none_match(
    repo: FixtureRepo, capfd: pytest.CaptureFixture[str]
) -> None:
    """An `each` step runs once per matched file, in its directory; a step matching nothing is skipped.

    Args:
        repo: The repository.
        capfd: The captured output.
    """
    steps = (
        Step("each", ("sh", "-c", "echo $(basename $PWD) {file} {pkg}"), ("*.txt",), each=True),
        Step("none", ("false",), ("*.go",), each=True),
    )

    assert _steps.run("x", ("*.txt",), steps) == Verdict.PASSED
    assert f"a one.txt {_steps.PACKAGE}/x\nrepo two.txt {_steps.PACKAGE}/x\n" in capfd.readouterr().out


def test_a_file_under_no_anchor_is_not_judged_and_a_repeated_run_happens_once(
    repo: FixtureRepo, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tracked file with no anchor file at or above it is not judged, and a command repeated in a directory runs once.

    Args:
        repo: The repository.
        capfd: The captured output.
    """
    steps = (Step("once", ("echo", "ran"), ("*.txt",), each=True),)
    repo.write("a/two.txt", "2\n")
    repo.write("a/anchor", "")

    assert _steps.run("x", ("*.txt",), steps, anchor="anchor") == Verdict.NOT_JUDGED
    out = capfd.readouterr().out
    assert "x: not judged, no anchor at or above two.txt\n" in out
    assert out.count("ran") == 2


def test_a_program_missing_where_the_step_runs_is_not_judged(
    repo: FixtureRepo, capfd: pytest.CaptureFixture[str]
) -> None:
    """A step whose program does not exist in its directory, or on the PATH, is not run and the check is not judged.

    Args:
        repo: The repository.
        capfd: The captured output.
    """
    steps = (
        Step("path", ("no-such-program-x",), ("*.txt",)),
        Step("relative", ("./bin/tool",), ("*.txt",), each=True),
    )

    assert _steps.run("x", ("*.txt",), steps) == Verdict.NOT_JUDGED
    out = capfd.readouterr().out
    assert "x: not judged, no-such-program-x is not found in ." in out
    assert "x: not judged, ./bin/tool is not found in a" in out


def test_a_stated_key_becomes_the_commands_words_and_an_absent_one_is_not_judged(
    repo: FixtureRepo, capfd: pytest.CaptureFixture[str]
) -> None:
    """`{toml:table.key}` is the list, or the one string, `wise-ci.toml` states.

    A missing or empty key, or a missing file, is not judged.

    Args:
        repo: The repository.
        capfd: The captured output.
    """
    steps = (
        Step("list", ("echo", "{toml:t.many}"), ("*.txt",)),
        Step("string", ("echo", "{toml:t.one}"), ("*.txt",)),
        Step("absent", ("false", "{toml:t.none}"), ("*.txt",)),
    )

    assert _steps.run("x", ("*.txt",), steps) == Verdict.NOT_JUDGED
    assert "x: not judged, wise-ci.toml states no strings at t.none for absent" in capfd.readouterr().out

    repo.write("wise-ci.toml", '[t]\nmany = ["a", "b"]\none = "c"\n')

    assert _steps.run("x", ("*.txt",), steps) == Verdict.NOT_JUDGED
    out = capfd.readouterr().out
    assert "x: list\na b\nx: string\nc\n" in out
    assert "x: not judged, wise-ci.toml states no strings at t.none for absent" in out

    for stated in ("[]", "[1]", "{ a = 1 }"):
        repo.write("wise-ci.toml", f"[t]\nnone = {stated}\n")
        assert _steps.run("x", ("*.txt",), steps[2:]) == Verdict.NOT_JUDGED
        assert "wise-ci.toml states no strings at t.none" in capfd.readouterr().out


def test_an_optional_key_absent_or_empty_is_no_words_and_a_malformed_one_is_not_judged(
    repo: FixtureRepo, capfd: pytest.CaptureFixture[str]
) -> None:
    """`{toml?:table.key}` is the list `wise-ci.toml` states, or no words when the key is absent or empty.

    Args:
        repo: The repository.
        capfd: The captured output.
    """
    steps = (Step("optional", ("echo", "[", "{toml?:t.none}", "]"), ("*.txt",)),)

    assert _steps.run("x", ("*.txt",), steps) == Verdict.PASSED
    assert "x: optional\n[ ]\n" in capfd.readouterr().out

    repo.write("wise-ci.toml", "[t]\nnone = []\n")
    assert _steps.run("x", ("*.txt",), steps) == Verdict.PASSED
    assert "x: optional\n[ ]\n" in capfd.readouterr().out

    repo.write("wise-ci.toml", '[t]\nnone = ["a"]\n')
    assert _steps.run("x", ("*.txt",), steps) == Verdict.PASSED
    assert "x: optional\n[ a ]\n" in capfd.readouterr().out

    repo.write("wise-ci.toml", "[t]\nnone = [1]\n")
    assert _steps.run("x", ("*.txt",), steps) == Verdict.NOT_JUDGED
    assert "wise-ci.toml states no strings at t.none" in capfd.readouterr().out


def test_a_step_exiting_as_not_judged_is_not_judged_and_any_other_status_fails(repo: FixtureRepo) -> None:
    """A step's exit status of `Verdict.NOT_JUDGED` is not judged; another non-zero status fails, whatever else ran.

    Args:
        repo: The repository.
    """
    not_judged = Step("not judged", ("bash", "-c", f"exit {Verdict.NOT_JUDGED}"))
    failing = Step("fails", ("false",))

    assert _steps.run("x", ("*.txt",), (not_judged,)) == Verdict.NOT_JUDGED
    assert _steps.run("x", ("*.txt",), (not_judged, failing)) == Verdict.FAILED
