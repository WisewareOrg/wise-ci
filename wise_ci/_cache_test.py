"""Specifies the cache every check's installs share: a key from the lock, and a base from the environment."""

import platform
import sys
from pathlib import Path

import pytest

from wise_ci import _cache

CACHE_KEYS = [
    pytest.param(
        b"lock one",
        "20adf566ae5cbdd97d7b841efebead0f1dcae2304cd0859dc4c374361750844d-plan9-zz9",
        id="lock-one",
    ),
    pytest.param(
        b"lock two",
        "7e7664cca9ccc35cf6c8cd56527b22f12d5bfbfbd15b72366c6f552f6abd51e1-plan9-zz9",
        id="lock-two",
    ),
]

CACHE_BASES = [
    pytest.param({"XDG_CACHE_HOME": "/xdg", "HOME": "/home/u"}, Path("/xdg/wise-ci"), id="xdg-set"),
    pytest.param({"HOME": "/home/u"}, Path("/home/u/.cache/wise-ci"), id="xdg-unset"),
    pytest.param({"XDG_CACHE_HOME": "", "HOME": "/home/u"}, Path("/home/u/.cache/wise-ci"), id="xdg-empty"),
]


class TestCache:
    """`cache_key` and `cache_base` over constructed locks and environments."""

    @pytest.fixture(autouse=True)
    def setup(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Keep the case's patcher.

        Args:
            monkeypatch: The case's patcher.
        """
        self.monkeypatch = monkeypatch

    @pytest.mark.parametrize(("lock", "expected"), CACHE_KEYS)
    def test_cache_key_is_the_sha256_of_the_lock_then_platform_and_machine(self, lock: bytes, expected: str) -> None:
        """The cache key is the lock's SHA-256, then the platform and the machine.

        Args:
            lock: The lock's bytes.
            expected: The key.
        """
        self.monkeypatch.setattr(sys, "platform", "plan9")
        self.monkeypatch.setattr(platform, "machine", lambda: "zz9")

        key = _cache.cache_key(lock)

        assert key == expected, f"cache_key({lock!r}) was {key!r}, expected {expected!r}"

    @pytest.mark.parametrize(("environ", "expected"), CACHE_BASES)
    def test_cache_base_follows_xdg_cache_home_else_home(self, environ: dict[str, str], expected: Path) -> None:
        """The cache base follows `XDG_CACHE_HOME`, else `HOME`.

        Args:
            environ: The environment.
            expected: The cache base.
        """
        base = _cache.cache_base(environ)

        assert base == expected, f"cache_base({environ}) was {base}, expected {expected}"
