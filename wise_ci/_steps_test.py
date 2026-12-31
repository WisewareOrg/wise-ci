"""Specifies how a check's steps run over a language's tracked files."""

from pathlib import Path
from typing import NamedTuple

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


class Scripts(NamedTuple):
    """Where executable copies of one program stand, and what the run must print.

    Attributes:
        program: The step's first word.
        standing: The directories under the temporary directory (the repository is its `repo`) holding the program,
            each by the path the program names.
        printed: The text the run prints, or None when the program is not found.
    """

    program: str
    standing: tuple[str, ...]
    printed: str | None


NODE_PROGRAM = "node_modules/.bin/tool"
SEARCHED_UPWARDS = [
    pytest.param(Scripts(NODE_PROGRAM, ("repo/a",), "repo/a in a"), id="in-the-steps-directory"),
    pytest.param(Scripts(NODE_PROGRAM, ("repo",), "repo in a"), id="at-the-repository-root"),
    pytest.param(Scripts(NODE_PROGRAM, ("repo/a", "repo"), "repo/a in a"), id="the-nearer-wins"),
    pytest.param(Scripts(NODE_PROGRAM, (".",), None), id="above-the-repository-root-is-ignored"),
    pytest.param(Scripts("tools/bin/tool", ("repo",), None), id="another-slash-path-is-not-searched-upwards"),
]


@pytest.mark.parametrize("scripts", SEARCHED_UPWARDS)
def test_a_node_modules_program_is_found_from_the_steps_directory_up_to_the_repository_root(
    repo: FixtureRepo, tmp_path: Path, capfd: pytest.CaptureFixture[str], scripts: Scripts
) -> None:
    """A program named under `node_modules/` is run from the nearest directory holding it, never above the root.

    The program runs in the step's directory wherever it was found; a program with another slash path is looked for
    only in the step's directory.

    Args:
        repo: The repository.
        tmp_path: The case's temporary directory, the repository's parent.
        capfd: The captured output.
        scripts: Where the program stands and what the run must print.
    """
    for directory in scripts.standing:
        script = tmp_path / directory / scripts.program
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text(f'#!/bin/sh\necho "{directory} in $(basename "$PWD")"\n')
        script.chmod(0o755)
    steps = (Step("tool", (scripts.program,), (":(glob)a/*.txt",), each=True),)

    verdict = _steps.run("x", ("*.txt",), steps)

    out = capfd.readouterr().out
    if scripts.printed is None:
        assert verdict == Verdict.NOT_JUDGED, f"verdict was {verdict}, expected not judged: {out!r}"
        assert f"x: not judged, {scripts.program} is not found in a\n" in out, f"output {out!r} lacks the line"
    else:
        assert verdict == Verdict.PASSED, f"verdict was {verdict}, expected passed: {out!r}"
        assert f"{scripts.printed}\n" in out, f"output {out!r} lacks {scripts.printed!r}"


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
