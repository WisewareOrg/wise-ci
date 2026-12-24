"""Specifies the environment mise runs under: an allowlist, apart from every repository and user file."""

import os
from pathlib import Path

import pytest

import wise_ci
from wise_ci import _cache, _mise, _testing

TRANSPORT = [
    "HTTPS_PROXY",
    "HTTP_PROXY",
    "NO_PROXY",
    "https_proxy",
    "http_proxy",
    "no_proxy",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
]
CALLER = {
    "PATH": "/caller/bin",
    "HOME": "/caller/home",
    "XDG_CACHE_HOME": "/caller/cache",
    **{name: f"{name}-value" for name in TRANSPORT},
    "SHELLCHECK_OPTS": "-e SC2086",
    "GOFLAGS": "-mod=mod",
    "GONOSUMDB": "*",
    "GITHUB_TOKEN": "ghp_kept_out",
    "UNRELATED": "kept-out",
}
ALLOWED = {
    "PATH",
    "HOME",
    *TRANSPORT,
    "MISE_DATA_DIR",
    "MISE_CACHE_DIR",
    "MISE_CEILING_PATHS",
    "MISE_GLOBAL_CONFIG_FILE",
    "MISE_SYSTEM_CONFIG_FILE",
}


class TestEnvironment:
    """`environment()` over a caller's environment holding tool settings, a token and an unrelated variable."""

    @pytest.fixture(autouse=True)
    def setup(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Make `os.environ` the caller's environment.

        Args:
            monkeypatch: The case's patcher.
        """
        _testing.set_environ(monkeypatch, CALLER)

    def test_the_environment_holds_the_allowlist_and_the_names_mise_is_pinned_to(self) -> None:
        """Only the allowlisted variables pass; mise's directories are the check's own and no user file is read."""
        built = _mise.environment()

        cache = _cache.cache_base(CALLER) / "_mise"
        assert set(built) == ALLOWED, f"the environment held {sorted(built)}, expected {sorted(ALLOWED)}"
        for name in ("PATH", "HOME", *TRANSPORT):
            assert built[name] == CALLER[name], f"{name} was {built[name]!r}, expected the caller's"
        assert Path(built["MISE_CEILING_PATHS"]) == Path(wise_ci.__file__).resolve().parent, (
            f"MISE_CEILING_PATHS was {built['MISE_CEILING_PATHS']!r}"
        )
        for name in ("MISE_DATA_DIR", "MISE_CACHE_DIR"):
            assert Path(built[name]).is_relative_to(cache), f"{name} was {built[name]!r}, expected under {cache}"
        for name in ("MISE_GLOBAL_CONFIG_FILE", "MISE_SYSTEM_CONFIG_FILE"):
            assert not os.path.exists(built[name]), f"{name} names {built[name]!r}, which exists"
