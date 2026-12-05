"""Installs LikeC4 once per pytest session into a cache shared by every xdist worker.

The install goes through the real `likec4` console script (docs/TESTING.md "Real dependencies where possible"), so every
other case finds the real binary on a cache hit. The install runs under an `fcntl.flock` on a file in the shared root so
exactly one worker takes the cold install: `ensure_installed` does not tolerate a concurrent first install (check-
arch/README.md, Gaps).
"""

import fcntl
import os
import shutil
from pathlib import Path

import arch_repo
import pytest
from arch_repo import Sandbox, Workspace


@pytest.fixture(scope="session")
def sandbox(tmp_path_factory: pytest.TempPathFactory, worker_id: str) -> Sandbox:
    """Install LikeC4 once per session and return the sandbox it runs under.

    Args:
        tmp_path_factory: The pytest factory for temporary directories.
        worker_id: The xdist worker's id, `master` when not distributed.

    Returns:
        The sandbox.
    """
    basetemp = tmp_path_factory.getbasetemp()
    root = basetemp if worker_id == "master" else basetemp.parent
    path = arch_repo.sandbox_path()
    assert shutil.which("npm", path=path), "npm must sit beside node on the real PATH"
    box = Sandbox(home=tmp_path_factory.mktemp("home"), cache=root / "xdg-cache", path=path)
    with open(root / "install.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        warm = box.run_likec4("--version")
    assert warm.returncode == 0, warm.stderr
    return box


def apply_env(monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> None:
    """Makes `os.environ` equal `env` for the life of `monkeypatch`.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        env: The environment `os.environ` is made to equal.
    """
    for key in set(os.environ) - set(env):
        monkeypatch.delenv(key)
    for key, value in env.items():
        monkeypatch.setenv(key, value)


@pytest.fixture
def in_sandbox(sandbox: Sandbox, monkeypatch: pytest.MonkeyPatch) -> Sandbox:
    """Applies `sandbox.env()` to this process, for cases that call check_arch in-process.

    Args:
        sandbox: The sandbox the real LikeC4 runs under.
        monkeypatch: The pytest monkeypatch fixture.

    Returns:
        The sandbox.
    """
    apply_env(monkeypatch, sandbox.env())
    return sandbox


@pytest.fixture(scope="session")
def arch_baseline(sandbox: Sandbox, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The clean fixture repository (`arch_repo.make_repo`), built once per worker.

    A failing run leaves `--intent-to-add` entries in the index, so each case copies it and never reuses one.

    Args:
        sandbox: The sandbox the real LikeC4 runs under.
        tmp_path_factory: The pytest factory for temporary directories.

    Returns:
        The baseline repository's directory.
    """
    baseline = tmp_path_factory.mktemp("arch-baseline")
    with pytest.MonkeyPatch.context() as monkeypatch:
        apply_env(monkeypatch, sandbox.env(**arch_repo.GIT_ENV))
        arch_repo.make_repo(baseline)
    return baseline


@pytest.fixture
def repo(in_sandbox: Sandbox, arch_baseline: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Workspace:
    """A fresh copy of `arch_baseline`, with the sandbox and git environment applied to this process.

    Args:
        in_sandbox: The sandbox, with its environment applied to this process.
        arch_baseline: The clean fixture repository, built once per worker.
        tmp_path: A fresh temporary directory.
        monkeypatch: The pytest monkeypatch fixture.

    Returns:
        The workspace over the copy.
    """
    for key, value in arch_repo.GIT_ENV.items():
        monkeypatch.setenv(key, value)
    root = tmp_path / "repo"
    shutil.copytree(arch_baseline, root, symlinks=True)
    return Workspace(root)
