"""Fixtures shared by every test in the repository."""

import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from wise_ci import _testing
from wise_ci._testing import proxy

pytest_plugins = ["pytester"]


@pytest.fixture(autouse=True, scope="session")
def advisory_proxy(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, str]]:
    """Run the proxy that answers every advisory service from the snapshot, for the whole session.

    Args:
        tmp_path_factory: The session's temporary directory factory.

    Yields:
        dict[str, str]: The transport variables every case and child inherits through `_testing.env()`.
    """
    with proxy.running(tmp_path_factory.getbasetemp() / "advisory-proxy") as variables:
        _testing.use_transport(variables)
        try:
            yield variables
        finally:
            _testing.use_transport(None)


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make `os.environ` equal the one test environment, so a case reads the same in CI and locally.

    Args:
        monkeypatch: The case's environment patcher.
    """
    _testing.set_environ(monkeypatch, _testing.env())


@pytest.fixture(autouse=True, scope="session")
def cache_home(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """Point `XDG_CACHE_HOME` and each Go cache at the session's own cache for the whole session.

    Args:
        tmp_path_factory: The session's temporary directory factory.

    Yields:
        Path: The session's cache home.
    """
    home = tmp_path_factory.getbasetemp() / "xdg-cache"
    go_caches = {
        "GOPATH": home / "go",
        "GOMODCACHE": home / "go-mod",
        "GOCACHE": home / "go-build",
        "GOTMPDIR": home / "go-tmp",
        "GOLANGCI_LINT_CACHE": home / "golangci-lint",
    }
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("XDG_CACHE_HOME", str(home))
        for name, directory in go_caches.items():
            directory.mkdir(parents=True, exist_ok=True)
            monkeypatch.setenv(name, str(directory))
        yield home


@pytest.fixture(scope="session")
def mise_tools(cache_home: Path) -> None:
    """Install every shipped tool as its lock pins it into the session cache, once.

    Args:
        cache_home: The session's cache home.
    """
    from wise_ci import _mise

    done = subprocess.run(
        ["mise", "install", "--locked"],
        cwd=_mise.TOOLS,
        env=_mise.environment(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, f"mise install --locked exited {done.returncode}; standard error:\n{done.stderr}"


@pytest.fixture(scope="session")
def npm_cache(tmp_path_factory: pytest.TempPathFactory, cache_home: Path) -> None:
    """Warm the session cache with every shipped Node lock, once.

    Args:
        tmp_path_factory: The session's temporary directory factory.
        cache_home: The session's cache home.
    """
    from wise_ci import _npm, _runner

    root = tmp_path_factory.getbasetemp()
    with pytest.MonkeyPatch.context() as monkeypatch:
        (root / "npm-home").mkdir(exist_ok=True)
        monkeypatch.setenv("HOME", str(root / "npm-home"))
        for check in _runner.discover(_runner.PACKAGE).checks:
            if (check.path / "package-lock.json").exists():
                _npm.install(check.path)
