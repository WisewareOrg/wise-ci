"""Specifies check-eol/check_eol/__init__.py against CRLF in its several shapes.

The cases are tracked CRLF in various shapes, the untracked-file guard, both git-failure branches, the
GITHUB_ACTIONS annotation pair, a CRLF blob forced past git's own add-time normalisation, and the
binary-attribute gap and its `-text` boundary (check-eol/README.md).

Each case builds a real, isolated git repository in a temporary directory and runs the installed
`check-eol` console script against it as a subprocess (docs/TESTING.md "Real dependencies where
possible"). Nothing defective is committed to this repository; every defective input is created on
the fly.
"""

import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

SCRIPT = Path(sys.executable).with_name("check-eol")

UNTRACKED_MSG = "untracked, so this check cannot search them — git add or gitignore each."
CRLF_PLAIN = "CRLF found in the files above; the repo is LF-only (.gitattributes)."
CRLF_ANNOTATED = "::error::CRLF line endings found in the files above; the repo is LF-only (.gitattributes)."
CLEAN_MSG = "No CRLF line endings in the tracked tree; no untracked file left unsearched."

# Shuts out the machine's own git configuration, so a case gives the same result on any machine and
# in CI (docs/TESTING.md "Real dependencies where possible").
_ISOLATION = {
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
}
# A runner carries no identity; a fixture commit needs one to commit at all.
_IDENTITY = {
    "GIT_AUTHOR_NAME": "check-eol tests",
    "GIT_AUTHOR_EMAIL": "check-eol-tests@wise-ci.invalid",
    "GIT_COMMITTER_NAME": "check-eol tests",
    "GIT_COMMITTER_EMAIL": "check-eol-tests@wise-ci.invalid",
}


def _env(**overrides: str) -> dict[str, str]:
    """Build a subprocess environment isolated from the machine's git configuration.

    Args:
        **overrides: Environment variables set over the isolated environment.

    Returns:
        The subprocess environment.
    """
    # Every GIT_* variable is stripped first: GIT_DIR, GIT_WORK_TREE, GIT_CONFIG_COUNT/KEY_n/VALUE_n
    # and GIT_CONFIG_PARAMETERS all reach a fixture's git calls and the script otherwise, silently
    # redirecting commands onto an unrelated repository or injecting configuration no case set.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(_ISOLATION)
    env.update(_IDENTITY)
    env.pop("GITHUB_ACTIONS", None)  # a case sets this itself; the ambient run must not leak it in
    env.update(overrides)
    return env


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    """Run a git command in a directory.

    Args:
        cwd: The directory the command runs in.
        *args: The arguments passed to the command.

    Returns:
        The completed run.
    """
    return subprocess.run(["git", "-C", str(cwd), *args], env=_env(), capture_output=True, text=True)


def _show_bytes(repo: Path, relpath: str) -> bytes:
    """Read a file's committed bytes.

    Args:
        repo: The repository directory.
        relpath: The file's path relative to the repository.

    Returns:
        The file's committed bytes.
    """
    result = subprocess.run(["git", "-C", str(repo), "show", f"HEAD:{relpath}"], env=_env(), capture_output=True)
    assert result.returncode == 0, result.stderr
    return result.stdout


def _init_repo(repo: Path) -> Path:
    """Run `git init` at a directory.

    Args:
        repo: The repository directory.

    Returns:
        The repository directory.
    """
    result = subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], env=_env(), capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return repo


def _commit(repo: Path, files: dict[str, bytes], *, attributes: str | None = None) -> None:
    """Write files into the repository and commit them.

    Args:
        repo: The repository directory.
        files: The file contents, keyed by path relative to the repository.
        attributes: The `.gitattributes` content, if any.
    """
    if attributes is not None:
        (repo / ".gitattributes").write_bytes(attributes.encode())
    for relpath, content in files.items():
        target = repo / relpath
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    add = _git(repo, "add", "-A")
    assert add.returncode == 0, add.stderr
    commit = _git(repo, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "fixture")
    assert commit.returncode == 0, commit.stderr
    # independent confirmation (never trust the check under test to prove its own fixture): the
    # committed blob carries the exact bytes written, not something git's own filters rewrote.
    for relpath, content in files.items():
        assert _show_bytes(repo, relpath) == content


def _write_untracked(repo: Path, files: dict[str, bytes]) -> None:
    """Write files into the repository and leave them untracked.

    Args:
        repo: The repository directory.
        files: The file contents, keyed by path relative to the repository.
    """
    for relpath, content in files.items():
        target = repo / relpath
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    # independent confirmation: git itself reports these paths as untracked.
    status = _git(repo, "status", "--porcelain").stdout
    for relpath in files:
        assert f"?? {relpath}" in status


def _run_check(repo: Path, *, github_actions: bool = False) -> subprocess.CompletedProcess:
    """Run the check-eol console script in a repository.

    Args:
        repo: The repository directory.
        github_actions: Whether to set `GITHUB_ACTIONS` for the run.

    Returns:
        The completed run.
    """
    overrides = {"GITHUB_ACTIONS": "true"} if github_actions else {}
    return subprocess.run(
        [str(SCRIPT)],
        cwd=repo,
        env=_env(**overrides),
        capture_output=True,
        text=True,
    )


def _no_traceback(result: subprocess.CompletedProcess) -> None:
    """Assert a run printed no traceback.

    Args:
        result: The completed check run.
    """
    assert "Traceback" not in result.stdout
    assert "Traceback" not in result.stderr


@dataclass(frozen=True)
class _Case:
    """One case of the table: a repository builder, and the check its run must satisfy.

    Attributes:
        id: The case's pytest id.
        build: Builds the case's repository in a directory and returns it.
        check: Asserts the completed run matches the case's expectation.
    """

    id: str
    build: Callable[[Path], Path]
    check: Callable[[subprocess.CompletedProcess], None]


def _must_fail(
    *, stderr_has: str, stdout_has: str = "", stderr_path: str = ""
) -> Callable[[subprocess.CompletedProcess], None]:
    """Build the check a run must satisfy to count as failing.

    Args:
        stderr_has: Text stderr must contain.
        stdout_has: Text stdout must contain.
        stderr_path: A path stderr must name.

    Returns:
        The check to apply to a completed run.
    """

    def check(result: subprocess.CompletedProcess) -> None:
        """Assert the run failed as expected.

        Args:
            result: The completed check run.
        """
        assert result.returncode == 1
        if stdout_has:
            assert stdout_has in result.stdout
        if stderr_path:
            # the untracked list itself (untracked.stdout), not just the fixed message that refers
            # to it -- deleting the write of that list would otherwise survive undetected.
            assert stderr_path in result.stderr
        assert stderr_has in result.stderr
        assert CLEAN_MSG not in result.stdout
        _no_traceback(result)

    return check


def _must_pass(result: subprocess.CompletedProcess) -> None:
    """Assert a run passed.

    Args:
        result: The completed check run.
    """
    assert result.returncode == 0
    assert CLEAN_MSG in result.stdout
    _no_traceback(result)


def _tracked(files: dict[str, bytes], *, attributes: str | None = None) -> Callable[[Path], Path]:
    """Make a builder for a repository with tracked files.

    Args:
        files: The file contents, keyed by path relative to the repository.
        attributes: The `.gitattributes` content, if any.

    Returns:
        A function building the repository in a directory and returning it.
    """

    def build(tmp_path: Path) -> Path:
        """Build the repository in a directory.

        Args:
            tmp_path: A fresh temporary directory.

        Returns:
            The repository directory.
        """
        repo = _init_repo(tmp_path / "repo")
        _commit(repo, files, attributes=attributes)
        return repo

    return build


def _untracked(tracked: dict[str, bytes], untracked: dict[str, bytes]) -> Callable[[Path], Path]:
    """Make a builder for a repository with tracked and untracked files.

    Args:
        tracked: The files committed, keyed by path.
        untracked: Files written after the commit and left untracked.

    Returns:
        A function building the repository in a directory and returning it.
    """

    def build(tmp_path: Path) -> Path:
        """Build the repository in a directory.

        Args:
            tmp_path: A fresh temporary directory.

        Returns:
            The repository directory.
        """
        repo = _init_repo(tmp_path / "repo")
        if tracked:
            _commit(repo, tracked)
        _write_untracked(repo, untracked)
        return repo

    return build


def _empty_repo(tmp_path: Path) -> Path:
    """Build a repository with no file.

    Args:
        tmp_path: A fresh temporary directory.

    Returns:
        The repository directory.
    """
    return _init_repo(tmp_path / "repo")


def _gitignored_untracked(gitignore: str, ignored: dict[str, bytes]) -> Callable[[Path], Path]:
    """Make a builder for a repository with gitignored untracked files.

    Args:
        gitignore: The `.gitignore` content.
        ignored: The files ignored by `.gitignore`, keyed by path.

    Returns:
        A function building the repository in a directory and returning it.
    """

    def build(tmp_path: Path) -> Path:
        """Build the repository in a directory.

        Args:
            tmp_path: A fresh temporary directory.

        Returns:
            The repository directory.
        """
        repo = _init_repo(tmp_path / "repo")
        _commit(repo, {".gitignore": gitignore.encode()})
        for relpath, content in ignored.items():
            target = repo / relpath
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            # independent confirmation: git itself resolves this path against the ignore rules,
            # not the --exclude-standard flag the check under test relies on.
            check_ignore = _git(repo, "check-ignore", "-q", relpath)
            assert check_ignore.returncode == 0
        return repo

    return build


CASES: list[_Case] = [
    _Case(
        "crlf-tracked-txt",
        _tracked({"file.txt": b"line one\r\nline two\r\n"}),
        _must_fail(stdout_has="file.txt", stderr_has=CRLF_PLAIN),
    ),
    _Case(
        "crlf-tracked-md",
        _tracked({"file.md": b"line one\r\nline two\r\n"}),
        _must_fail(stdout_has="file.md", stderr_has=CRLF_PLAIN),
    ),
    _Case(
        # After a commit, nothing is staged; this case is the same shape as crlf-tracked-txt on
        # purpose -- proving staged-vs-committed state doesn't matter.
        "crlf-committed-nothing-staged",
        _tracked({"committed.txt": b"line one\r\nline two\r\n"}),
        _must_fail(stdout_has="committed.txt", stderr_has=CRLF_PLAIN),
    ),
    _Case(
        "crlf-uniform",
        _tracked({"uniform.txt": b"line one\r\nline two\r\nline three\r\n"}),
        _must_fail(stdout_has="uniform.txt", stderr_has=CRLF_PLAIN),
    ),
    _Case(
        "untracked-crlf",
        _untracked({}, {"bad.txt": b"line one\r\nline two\r\n"}),
        _must_fail(stderr_has=UNTRACKED_MSG, stderr_path="bad.txt"),
    ),
    _Case(
        "untracked-all-lf",
        _untracked({}, {"clean.txt": b"line one\nline two\n"}),
        _must_fail(stderr_has=UNTRACKED_MSG, stderr_path="clean.txt"),
    ),
    _Case(
        "untracked-beside-tracked-crlf",
        _untracked({"tracked.txt": b"line one\r\nline two\r\n"}, {"loose.txt": b"other\n"}),
        _must_fail(stdout_has="tracked.txt", stderr_has=UNTRACKED_MSG, stderr_path="loose.txt"),
    ),
    _Case("all-lf-tree", _tracked({"a.txt": b"line one\nline two\n"}), _must_pass),
    _Case(
        # \r must sit at a real line end for -I to be the reason this passes -- \x00...\x02\r\x03
        # (no trailing \n) never matches \r$ even without -I, so it would pass regardless.
        "binary-file-with-cr",
        _tracked({"image.bin": b"\x00\x01\x02line\r\n\x03"}),
        _must_pass,
    ),
    _Case(
        # The untracked-all-lf file above, now tracked: the untracked guard is silent and the
        # search itself judges it clean.
        "untracked-lf-once-tracked",
        _tracked({"clean.txt": b"line one\nline two\n"}),
        _must_pass,
    ),
    _Case("cr-mid-line", _tracked({"midline.txt": b"line\rmore text\n"}), _must_pass),
    _Case("empty-tracked-tree", _empty_repo, _must_pass),
    _Case(
        # Confirms the search recurses into subdirectories, not just the top level -- the
        # script's own docstring claims "the whole tracked tree".
        "crlf-tracked-nested",
        _tracked({"subdir/nested/file.txt": b"line one\r\nline two\r\n"}),
        _must_fail(stdout_has="subdir/nested/file.txt", stderr_has=CRLF_PLAIN),
    ),
    _Case(
        # Proves --exclude-standard's valid-input direction: every untracked case above shows what
        # fails; none shows a legitimately ignored file (e.g. build output) passing.
        "untracked-but-gitignored",
        _gitignored_untracked("build/\n", {"build/output.txt": b"line one\r\nline two\r\n"}),
        _must_pass,
    ),
]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_case(case: _Case, tmp_path: Path) -> None:
    """Every case of the table behaves as expected.

    Args:
        case: The case under test.
        tmp_path: A fresh temporary directory.
    """
    repo = case.build(tmp_path)
    result = _run_check(repo)
    case.check(result)


def test_outside_a_repository_fails_with_gits_status(tmp_path: Path) -> None:
    """Outside a repository fails with gits status.

    Args:
        tmp_path: A fresh temporary directory.
    """
    plain = tmp_path / "not-a-repo"
    plain.mkdir()
    # GIT_CEILING_DIRECTORIES stops git's upward discovery at tmp_path: without it, a pytest
    # --basetemp placed inside a git work tree lets git discover that outer repo instead of
    # failing here, so the case would depend on where the temp dir happens to sit.
    env = _env(GIT_CEILING_DIRECTORIES=str(tmp_path))
    # independent confirmation: the same git invocation the script makes, run directly.
    probe = subprocess.run(
        ["git", "-C", str(plain), "ls-files", "--others", "--exclude-standard", "--", "."],
        env=env,
        capture_output=True,
        text=True,
    )
    assert probe.returncode != 0

    result = subprocess.run([str(SCRIPT)], cwd=plain, env=env, capture_output=True, text=True)

    assert result.returncode == probe.returncode
    assert result.stdout == ""
    _no_traceback(result)


def test_multiple_tracked_crlf_files_are_all_reported(tmp_path: Path) -> None:
    """Every tracked CRLF file is reported.

    `git grep -l` lists every matching file, not just the first -- a search that stopped at one match would still
    pass every other case here but would fail this one.

    Args:
        tmp_path: A fresh temporary directory.
    """
    repo = _init_repo(tmp_path / "repo")
    _commit(repo, {"first.txt": b"a\r\n", "second.txt": b"b\r\n"})

    result = _run_check(repo)

    assert result.returncode == 1
    assert "first.txt" in result.stdout
    assert "second.txt" in result.stdout
    assert CRLF_PLAIN in result.stderr
    _no_traceback(result)


def test_git_grep_itself_failing_is_distinct_from_outside_a_repository(tmp_path: Path) -> None:
    """Git grep itself failing is distinct from outside a repository.

    Args:
        tmp_path: A fresh temporary directory.
    """
    repo = _init_repo(tmp_path / "repo")
    _commit(repo, {"a.txt": b"hello\n"})
    bad_config = _git(repo, "config", "grep.patternType", "bogus")
    assert bad_config.returncode == 0

    # independent confirmation: git ls-files still succeeds; git grep itself is what fails.
    ls_files = _git(repo, "ls-files", "--others", "--exclude-standard", "--", ".")
    assert ls_files.returncode == 0
    grep = _git(repo, "grep", "-lIP", r"\r$", "--", ".")
    assert grep.returncode not in (0, 1)

    result = _run_check(repo)

    assert result.returncode == grep.returncode
    assert UNTRACKED_MSG not in result.stderr
    assert CLEAN_MSG not in result.stdout
    _no_traceback(result)


@pytest.mark.parametrize(
    ("github_actions", "must_be_in", "must_be_absent_from"),
    [
        pytest.param(True, (CRLF_ANNOTATED, "stdout"), (CRLF_PLAIN, "stderr"), id="github-actions-set"),
        pytest.param(False, (CRLF_PLAIN, "stderr"), (CRLF_ANNOTATED, "stdout"), id="github-actions-unset"),
    ],
)
def test_github_actions_toggles_the_annotation(
    tmp_path: Path,
    github_actions: bool,
    must_be_in: tuple[str, str],
    must_be_absent_from: tuple[str, str],
) -> None:
    """`GITHUB_ACTIONS` toggles the annotation.

    Args:
        tmp_path: A fresh temporary directory.
        github_actions: Whether to set `GITHUB_ACTIONS` for the run.
        must_be_in: The stream and text that must be present with `GITHUB_ACTIONS` set.
        must_be_absent_from: The stream and text that must be absent when `GITHUB_ACTIONS` is unset.
    """
    repo = _init_repo(tmp_path / "repo")
    _commit(repo, {"file.txt": b"line one\r\nline two\r\n"})

    result = _run_check(repo, github_actions=github_actions)

    assert result.returncode == 1
    present_text, present_stream = must_be_in
    assert present_text in getattr(result, present_stream)
    absent_text, absent_stream = must_be_absent_from
    assert absent_text not in getattr(result, absent_stream)
    _no_traceback(result)


def test_forced_crlf_blob_survives_a_fresh_checkout(tmp_path: Path) -> None:
    """Forced crlf blob survives a fresh checkout.

    Args:
        tmp_path: A fresh temporary directory.
    """
    payload = b"line one\r\nline two\r\n"
    source = _init_repo(tmp_path / "source")
    # `* text=auto eol=lf` is what a forced blob bypasses: it is the normalisation a plain `git add`
    # would have applied, so committing this file the ordinary way could never demonstrate the claim.
    _commit(source, {}, attributes="* text=auto eol=lf\n")

    hash_object = subprocess.run(
        ["git", "-C", str(source), "hash-object", "-w", "--stdin"],
        input=payload,
        env=_env(),
        capture_output=True,
    )
    assert hash_object.returncode == 0, hash_object.stderr
    blob = hash_object.stdout.decode().strip()

    update_index = _git(source, "update-index", "--add", "--cacheinfo", f"100644,{blob},forced.txt")
    assert update_index.returncode == 0, update_index.stderr
    commit = _git(source, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "force")
    assert commit.returncode == 0, commit.stderr

    clone = tmp_path / "clone"
    clone_result = subprocess.run(
        ["git", "clone", "-q", str(source), str(clone)], env=_env(), capture_output=True, text=True
    )
    assert clone_result.returncode == 0, clone_result.stderr
    # independent confirmation: the freshly checked-out working tree still carries the forced CRLF
    # bytes -- git's own normalisation does not rewrite a blob that already contains CRLF.
    assert (clone / "forced.txt").read_bytes() == payload

    result = _run_check(clone)

    assert result.returncode == 1
    assert "forced.txt" in result.stdout
    assert CRLF_PLAIN in result.stderr
    _no_traceback(result)


def test_binary_attribute_gap_is_pinned_as_passing(tmp_path: Path) -> None:
    """The binary-attribute gap is pinned as passing.

    check-eol/README.md's documented gap: a file whose .gitattributes sets the `binary` macro is exempt both from
    CRLF normalisation on add and from the grep search itself, so a genuinely CRLF-terminated file passes. Pinned
    here as the expected (if regrettable) outcome of that gap, not as a guard against it -- check-eol/README.md
    documents this as accepted, not gated.

    Args:
        tmp_path: A fresh temporary directory.
    """
    payload = b"line one\r\nline two\r\n"
    repo = _init_repo(tmp_path / "repo")
    _commit(repo, {"secret.txt": payload}, attributes="secret.txt binary\n")

    result = _run_check(repo)

    _must_pass(result)


def test_bare_text_attribute_does_not_open_the_gap(tmp_path: Path) -> None:
    """A bare `-text` attribute does not open the gap.

    A boundary on the gap above: `-text` alone disables add-time normalisation but does not set `-diff`, so the grep
    search still treats the file as text and still catches the CRLF -- only the full `binary` macro (tested above)
    opens the gap.

    Args:
        tmp_path: A fresh temporary directory.
    """
    payload = b"line one\r\nline two\r\n"
    repo = _init_repo(tmp_path / "repo")
    _commit(repo, {"secret.txt": payload}, attributes="secret.txt -text\n")

    result = _run_check(repo)

    assert result.returncode == 1
    assert "secret.txt" in result.stdout
    assert CRLF_PLAIN in result.stderr
    _no_traceback(result)
