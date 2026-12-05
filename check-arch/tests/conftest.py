"""Installs LikeC4 once per pytest session into a cache shared by every xdist worker, through the
real `likec4` console script (docs/TESTING.md "Real dependencies where possible"), so every other
case finds the real binary on a cache hit. The install runs under an `fcntl.flock` on a file in the
shared root so N workers do not each stage 200 MB at once.
"""

import fcntl
import shutil

import pytest

import sandbox as sandbox_module
from sandbox import Sandbox


@pytest.fixture(scope="session")
def sandbox(tmp_path_factory: pytest.TempPathFactory, worker_id: str) -> Sandbox:
    basetemp = tmp_path_factory.getbasetemp()
    root = basetemp if worker_id == "master" else basetemp.parent
    path = f"{sandbox_module.real_node_dir()}:{sandbox_module.real_git_dir()}"
    assert shutil.which("npm", path=path), "npm must sit beside node on the real PATH"
    result = Sandbox(home=tmp_path_factory.mktemp("home"), cache=root / "xdg-cache", path=path)
    with open(root / "install.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        warm = result.run_likec4("--version")
    assert warm.returncode == 0, warm.stderr
    return result


@pytest.fixture
def in_sandbox(sandbox: Sandbox, monkeypatch: pytest.MonkeyPatch) -> Sandbox:
    """Applies the sandbox to this process, for cases that call check_arch.likec4 in-process."""
    monkeypatch.setenv("HOME", str(sandbox.home))
    monkeypatch.setenv("PATH", sandbox.path)
    monkeypatch.setenv("XDG_CACHE_HOME", str(sandbox.cache))
    return sandbox
