"""Specifies the npm install: its pinned Node, its cache and its failure."""

import importlib.resources
import json
import os
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from wise_ci import _cache, _npm, _testing
from wise_ci._runner import Verdict


TRANSPORT_VARIABLES = (
    "HTTPS_PROXY",
    "HTTP_PROXY",
    "NO_PROXY",
    "https_proxy",
    "http_proxy",
    "no_proxy",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "NODE_EXTRA_CA_CERTS",
)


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
        for name in TRANSPORT_VARIABLES:
            monkeypatch.delenv(name, raising=False)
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

    def test_install_runs_under_the_pinned_node_not_the_callers(self) -> None:
        """The install runs under the wheel's Node even with a failing `node` first on `PATH`."""
        d = self.manifest(self.tmp_path / "a_check")
        self.monkeypatch.setenv("PATH", _testing.decoy_path(self.tmp_path / "decoy"))

        installed = _npm.install(d)

        assert installed.is_dir(), f"install returned {installed}, which is not a directory"

    def test_a_cache_hit_runs_nothing(self) -> None:
        """A second install of the same lock runs no child."""
        d = self.manifest(self.tmp_path / "a_check")
        self.monkeypatch.setenv("PATH", _testing.decoy_path(self.tmp_path / "decoy"))
        first = _npm.install(d)
        children = _testing.record_children(self.monkeypatch)

        second = _npm.install(d)

        assert second == first, f"the second install returned {second}, expected {first}"
        assert children == [], f"a cache hit ran {len(children)} child process(es)"

    def test_a_failed_npm_ci_is_not_judged_and_leaves_nothing(self) -> None:
        """A failed `npm ci` exits not judged and leaves no install behind."""
        d = self.manifest(self.tmp_path / "a_check", packages=("left-pad",))
        final = _cache.cache_base(os.environ) / d.name / _cache.cache_key((d / "package-lock.json").read_bytes())

        with pytest.raises(SystemExit) as stop:
            _npm.install(d)

        message = (
            rf"^a_check: npm ci failed \(exit [1-9][0-9]*\) installing into {re.escape(str(final))}"
            r"; needs the npm registry on first use$"
        )
        left = _cache.cache_base(os.environ) / d.name
        assert stop.value.code == Verdict.NOT_JUDGED, f"exit code was {stop.value.code}"
        assert re.search(message, self.capfd.readouterr().err, re.MULTILINE), f"no line matched {message}"
        assert not left.exists() or not list(left.iterdir()), f"the failed install left {list(left.iterdir())}"

    def test_each_child_process_sees_only_the_allowlisted_environment(self) -> None:
        """Each child process sees exactly `child_env()`, with secrets in the caller's environment."""
        d = self.manifest(self.tmp_path / "a_check")
        self.monkeypatch.setenv("GITHUB_TOKEN", "ghp_kept_out")
        self.monkeypatch.setenv("UNRELATED", "kept-out")
        children = _testing.record_children(self.monkeypatch)

        _npm.install(d)

        environments = [child.env for child in children]
        assert len(children) == 1, f"{len(children)} child processes ran, expected 1"
        assert environments == [_npm.child_env()], f"the child saw {environments}, expected exactly child_env()"

    @pytest.mark.parametrize(
        ("path", "home", "expected"),
        [
            pytest.param("/usr/bin", "/home/u", {"PATH": "{bin}:/usr/bin", "HOME": "/home/u"}, id="path-and-home-set"),
            pytest.param("/usr/bin", None, {"PATH": "{bin}:/usr/bin"}, id="home-unset"),
            pytest.param(None, "/home/u", {"PATH": "{bin}", "HOME": "/home/u"}, id="path-unset"),
        ],
    )
    def test_child_env_holds_the_wheels_bin_and_only_what_is_set(
        self, path: str | None, home: str | None, expected: dict[str, str]
    ) -> None:
        """The child environment holds the wheel's bin directory first and only the variables that are set.

        Args:
            path: The caller's `PATH`, none when unset.
            home: The caller's `HOME`, none when unset.
            expected: The child's environment, with `{bin}` standing for the wheel's bin directory.
        """
        for name, value in (("PATH", path), ("HOME", home)):
            if value is None:
                self.monkeypatch.delenv(name)
            else:
                self.monkeypatch.setenv(name, value)
        wheel_bin = str(importlib.resources.files("nodejs_wheel") / "bin")
        expected = {name: value.format(bin=wheel_bin) for name, value in expected.items()}

        environment = _npm.child_env()

        assert environment == expected, f"child_env() was {environment}, expected {expected}"

    @pytest.mark.parametrize("name", TRANSPORT_VARIABLES)
    def test_child_env_passes_each_transport_variable_the_caller_sets(self, name: str) -> None:
        """Each proxy and certificate variable the caller sets reaches the child, so npm reaches its registry.

        Args:
            name: The variable, set in the caller's environment.
        """
        self.monkeypatch.setenv(name, "value-from-the-caller")
        self.monkeypatch.setenv("PATH", "/usr/bin")

        environment = _npm.child_env()

        assert environment.get(name) == "value-from-the-caller", f"{name} did not reach the child: {environment}"

    def test_the_install_lands_under_its_checks_name(self) -> None:
        """The install lands under the check's name and the lock's key."""
        d = self.manifest(self.tmp_path / "a_check")

        installed = _npm.install(d)

        expected = _cache.cache_base(os.environ) / "a_check" / _cache.cache_key((d / "package-lock.json").read_bytes())
        assert installed == expected, f"install returned {installed}, expected {expected}"
        assert installed.is_dir(), f"{installed} is not a directory"
