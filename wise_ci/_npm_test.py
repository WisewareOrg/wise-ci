"""Specifies the npm install: its cache key and base, its pinned Node, its cache and its failure."""

import importlib.resources
import json
import os
import platform
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from wise_ci import _npm, _testing
from wise_ci._runner import Verdict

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


class TestNpm:
    """The install over manifests the case writes, against a cold cache and an offline npm."""

    @pytest.fixture(autouse=True)
    def setup(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
    ) -> Iterator[None]:
        """Give the case its own cold cache and an offline npm configuration.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
            capfd: Captures the descriptors the install's children write to.

        Yields:
            None: Nothing; the case runs inside.
        """
        self.tmp_path = tmp_path
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        home = tmp_path / "home"
        home.mkdir()
        (home / ".npmrc").write_text("offline=true\n")
        monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
        monkeypatch.setenv("HOME", str(home))
        yield

    def manifest(self, path: Path, packages: tuple[str, ...] = ()) -> Path:
        """Write a `package.json` and its `package-lock.json` into a directory.

        Args:
            path: The directory, which stands for a check's directory; its name is the check name.
            packages: The packages the manifest depends on, each at 1.0.0.

        Returns:
            The directory.
        """
        path.mkdir(parents=True)
        dependencies = {name: "1.0.0" for name in packages}
        (path / "package.json").write_text(
            json.dumps({"name": path.name, "version": "0.0.0", "private": True, "dependencies": dependencies})
        )
        locked = {"": {"name": path.name, "version": "0.0.0", "dependencies": dependencies}}
        for name in packages:
            locked[f"node_modules/{name}"] = {
                "version": "1.0.0",
                "resolved": f"https://registry.npmjs.org/{name}/-/{name}-1.0.0.tgz",
                "integrity": "sha512-" + "A" * 86 + "==",
            }
        (path / "package-lock.json").write_text(
            json.dumps(
                {"name": path.name, "version": "0.0.0", "lockfileVersion": 3, "requires": True, "packages": locked}
            )
        )
        return path

    def spy(self) -> list[dict[str, str]]:
        """Put a recorder in place of `subprocess.run`.

        Returns:
            The `env` of each call, in order; the recorder answers success.
        """
        environments: list[dict[str, str]] = []

        def record(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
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

        self.monkeypatch.setattr(subprocess, "run", record)
        return environments

    @pytest.mark.parametrize(("lock", "expected"), CACHE_KEYS)
    def test_cache_key_is_the_sha256_of_the_lock_then_platform_and_machine(self, lock: bytes, expected: str) -> None:
        """The cache key is the lock's SHA-256, then the platform and the machine.

        Args:
            lock: The lock's bytes.
            expected: The key.
        """
        self.monkeypatch.setattr(sys, "platform", "plan9")
        self.monkeypatch.setattr(platform, "machine", lambda: "zz9")

        key = _npm.cache_key(lock)

        assert key == expected, f"cache_key({lock!r}) was {key!r}, expected {expected!r}"

    @pytest.mark.parametrize(("environ", "expected"), CACHE_BASES)
    def test_cache_base_follows_xdg_cache_home_else_home(self, environ: dict[str, str], expected: Path) -> None:
        """The cache base follows `XDG_CACHE_HOME`, else `HOME`.

        Args:
            environ: The environment.
            expected: The cache base.
        """
        base = _npm.cache_base(environ)

        assert base == expected, f"cache_base({environ}) was {base}, expected {expected}"

    def test_install_runs_under_the_pinned_node_not_the_callers(self) -> None:
        """The install runs under the wheel's Node even with a failing `node` first on `PATH`."""
        d = self.manifest(self.tmp_path / "a_check")
        self.monkeypatch.setenv("PATH", _testing.decoy_path(self.tmp_path / "decoy"))

        installed = _npm.install(d)

        wheel_bin = str(importlib.resources.files("nodejs_wheel") / "bin")
        assert installed.is_dir(), f"install returned {installed}, which is not a directory"
        assert _npm.child_env()["PATH"].split(os.pathsep)[0] == wheel_bin, (
            "the child's PATH does not lead with the wheel"
        )

    def test_a_cache_hit_runs_nothing(self) -> None:
        """A second install of the same lock runs no child."""
        d = self.manifest(self.tmp_path / "a_check")
        self.monkeypatch.setenv("PATH", _testing.decoy_path(self.tmp_path / "decoy"))
        first = _npm.install(d)
        environments = self.spy()

        second = _npm.install(d)

        assert second == first, f"the second install returned {second}, expected {first}"
        assert environments == [], f"a cache hit ran {len(environments)} child process(es)"

    def test_a_failed_npm_ci_is_not_judged_and_leaves_nothing(self) -> None:
        """A failed `npm ci` exits not judged and leaves no install behind."""
        d = self.manifest(self.tmp_path / "a_check", packages=("left-pad",))
        final = _npm.cache_base(os.environ) / d.name / _npm.cache_key((d / "package-lock.json").read_bytes())

        with pytest.raises(SystemExit) as stop:
            _npm.install(d)

        message = (
            rf"^a_check: npm ci failed \(exit [1-9][0-9]*\) installing into {re.escape(str(final))}"
            r"; needs the npm registry on first use$"
        )
        left = _npm.cache_base(os.environ) / d.name
        assert stop.value.code == Verdict.NOT_JUDGED, f"exit code was {stop.value.code}"
        assert re.search(message, self.capfd.readouterr().err, re.MULTILINE), f"no line matched {message}"
        assert not left.exists() or not list(left.iterdir()), f"the failed install left {list(left.iterdir())}"

    def test_each_child_process_sees_only_the_allowlisted_environment(self) -> None:
        """Each child process sees exactly `child_env()`, with secrets in the caller's environment."""
        d = self.manifest(self.tmp_path / "a_check")
        self.monkeypatch.setenv("GITHUB_TOKEN", "ghp_kept_out")
        self.monkeypatch.setenv("UNRELATED", "kept-out")
        environments = self.spy()

        _npm.install(d)

        assert len(environments) == 1, f"{len(environments)} child processes ran, expected 1"
        assert environments == [_npm.child_env()], f"the child saw {environments}, expected exactly child_env()"

    @pytest.mark.parametrize(
        ("path", "home"),
        [
            pytest.param("/usr/bin", "/home/u", id="path-and-home-set"),
            pytest.param("/usr/bin", None, id="home-unset"),
            pytest.param(None, "/home/u", id="path-unset"),
        ],
    )
    def test_child_env_holds_the_wheels_bin_and_only_what_is_set(self, path: str | None, home: str | None) -> None:
        """The child environment holds the wheel's bin directory first and only the variables that are set.

        Args:
            path: The caller's `PATH`, none when unset.
            home: The caller's `HOME`, none when unset.
        """
        for name, value in (("PATH", path), ("HOME", home)):
            if value is None:
                self.monkeypatch.delenv(name)
            else:
                self.monkeypatch.setenv(name, value)
        wheel_bin = str(importlib.resources.files("nodejs_wheel") / "bin")
        expected = {"PATH": wheel_bin if path is None else f"{wheel_bin}{os.pathsep}{path}"}
        if home is not None:
            expected["HOME"] = home

        environment = _npm.child_env()

        assert environment == expected, f"child_env() was {environment}, expected {expected}"

    def test_the_install_lands_under_its_checks_name(self) -> None:
        """The install lands under the check's name and the lock's key."""
        d = self.manifest(self.tmp_path / "a_check")

        installed = _npm.install(d)

        expected = _npm.cache_base(os.environ) / "a_check" / _npm.cache_key((d / "package-lock.json").read_bytes())
        assert installed == expected, f"install returned {installed}, expected {expected}"
        assert installed.is_dir(), f"{installed} is not a directory"
