"""Specifies the environment mise runs under: an allowlist, apart from every repository and user file."""

import os
import re
import subprocess
import tomllib
from pathlib import Path

import pytest

import wise_ci
from wise_ci import _cache, _mise, _runner, _testing
from wise_ci._testing.package_copy import package_copy, run_in_copy
from wise_ci._testing.proxy import closed_port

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


TOOLS = Path(wise_ci.__file__).resolve().parent / "_tools"
PROGRAM = (
    "import sys; from wise_ci import _mise; print(_mise.__file__); "
    "print(_mise.executable('probe', tool=sys.argv[1], binary=sys.argv[2]))"
)
ZEROED = "sha256:" + "0" * 64


def tool_key(binary: str) -> str:
    """Read the shipped file's `[tools]` key for a binary, never retyping a key or a version.

    Args:
        binary: The binary's name, the last word of its key.

    Returns:
        The key as the shipped `mise.toml` writes it.
    """
    tools = tomllib.loads((TOOLS / "mise.toml").read_text())["tools"]
    return next(key for key in tools if re.search(rf"[/:]{re.escape(binary)}$", key))


LINT = tool_key("golangci-lint")


def zero_checksums(lock: str, key: str) -> str:
    """Replace every checksum of one tool's entries in a `mise.lock` text with zeros.

    Args:
        lock: The lock's text.
        key: The tool's `[tools]` key.

    Returns:
        The text with that tool's checksums zeroed and every other line as it was.
    """
    zeroed = []
    inside = False
    for line in lock.splitlines(keepends=True):
        if line.startswith("["):
            inside = f'"{key}"' in line
        zeroed.append(re.sub(r'(checksum = ")[^"]*(")', rf"\g<1>{ZEROED}\g<2>", line) if inside else line)
    return "".join(zeroed)


def drop_platforms(lock: str, key: str) -> str:
    """Remove every platform table of one tool from a `mise.lock` text, so the lock lacks the host platform.

    Args:
        lock: The lock's text.
        key: The tool's `[tools]` key.

    Returns:
        The text with that tool's `platforms.*` tables gone and every other line as it was.
    """
    kept = []
    dropping = False
    for line in lock.splitlines(keepends=True):
        if line.startswith("["):
            dropping = f'"{key}"."platforms.' in line
        if not dropping:
            kept.append(line)
    return "".join(kept)


class TestExecutable:
    """`executable` against real mise, from the shipped `_tools/mise.toml` and `mise.lock`."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Give the case its own home and the shipped keys it asks for.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
        """
        self.tmp_path = tmp_path
        self.monkeypatch = monkeypatch
        self.home = tmp_path / "home"
        self.home.mkdir()
        self.lint = tool_key("golangci-lint")
        self.other = tool_key("sh")
        monkeypatch.setenv("HOME", str(self.home))

    def trusted_marker(self, config: Path) -> Path:
        """Write a mise file whose `[env]` writes a marker when read, trust it, and show it fires when read.

        Args:
            config: The mise file to write.

        Returns:
            The marker's path, absent on return.
        """
        marker = config.parent / "marker"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(f"[env]\nPROBE = \"{{{{ exec(command='touch {marker}') }}}}\"\n")
        mise = {"PATH": os.environ["PATH"], "HOME": str(self.home)}
        subprocess.run(["mise", "trust", str(config)], env=mise, capture_output=True, check=True)
        subprocess.run(["mise", "env"], cwd=config.parent, env=mise, capture_output=True, check=True)
        assert marker.exists(), f"mise did not read {config}, so a row asserting no marker could not fail"
        marker.unlink()
        return marker

    def test_a_mise_file_above_the_package_is_not_read(self) -> None:
        """A `mise.toml` in the package copy's scratch parent writes no marker, and the binary is returned."""
        parent = self.tmp_path / "scratch"
        package_copy(parent)
        marker = self.trusted_marker(parent / "mise.toml")

        done = run_in_copy(parent, PROGRAM, self.lint, "golangci-lint")

        assert done.returncode == 0, f"the child exited {done.returncode}: {done.stderr}"
        assert not marker.exists(), "the scratch parent's mise.toml was read: its marker exists"
        assert Path(done.stdout.splitlines()[-1]).name == "golangci-lint", f"the child printed {done.stdout!r}"

    def test_the_users_global_mise_file_is_not_read(self) -> None:
        """A `~/.config/mise/config.toml` under `HOME` writes no marker, and the binary is returned."""
        marker = self.trusted_marker(self.home / ".config" / "mise" / "config.toml")

        found = _mise.executable("probe", tool=self.lint, binary="golangci-lint")

        assert found.name == "golangci-lint", f"executable returned {found}"
        assert not marker.exists(), "the global mise file was read: its marker exists"

    def test_the_calls_run_under_the_environment_from_the_tools_directory(self) -> None:
        """Each of `executable`'s mise calls has exactly `environment()` and runs in `_tools`."""
        children = _testing.record_children(self.monkeypatch, run=True)

        _mise.executable("probe", tool=self.lint, binary="golangci-lint")

        assert [child.args[1:] for child in children] == [
            ["install", "--locked", self.lint],
            ["bin-paths", self.lint],
        ], f"executable ran {[child.args for child in children]}"
        for child in children:
            assert child.env == _mise.environment(), f"{child.args} ran under {sorted(child.env)}"
            assert child.cwd == TOOLS, f"{child.args} ran in {child.cwd}, expected {TOOLS}"

    def test_a_path_holding_mise_and_no_go_returns_the_binary(self) -> None:
        """The shipped file names a `go:` tool, yet installing golangci-lint alone needs no `go`."""
        self.monkeypatch.setenv("PATH", _testing.isolated_path(self.tmp_path / "bin", ["mise"]))

        found = _mise.executable("probe", tool=self.lint, binary="golangci-lint")

        assert found.name == "golangci-lint", f"executable returned {found}"

    def test_another_tools_zeroed_checksums_leave_the_named_tool_installable(self) -> None:
        """With shfmt's lock entries zeroed in the package copy, golangci-lint still installs."""
        parent = self.tmp_path / "scratch"
        lock = package_copy(parent) / "_tools" / "mise.lock"
        original = lock.read_text()
        lock.write_text(zero_checksums(original, self.other))
        assert lock.read_text() != original, f"{self.other} has no checksum in the shipped lock to zero"

        done = run_in_copy(parent, PROGRAM, self.lint, "golangci-lint")

        assert done.returncode == 0, f"the child exited {done.returncode}: {done.stderr}"
        assert Path(done.stdout.splitlines()[0]) == parent / "wise_ci" / "_mise.py", (
            f"the child ran {done.stdout.splitlines()[0]}, not the copy"
        )

    @pytest.mark.parametrize(
        ("tool", "binary", "mise", "line"),
        [
            pytest.param(
                "aqua:nobody/nothing",
                "x",
                None,
                "probe: mise install --locked aqua:nobody/nothing exited 1",
                id="a-key-the-file-lacks",
            ),
            pytest.param(
                LINT,
                "govulncheck",
                None,
                f"probe: {LINT} has no govulncheck in its directories",
                id="a-binary-the-tool-does-not-hold",
            ),
            pytest.param(
                LINT,
                "golangci-lint",
                '#!/bin/sh\ncase "$1" in\n    install) exit 0 ;;\n    bin-paths) exit 2 ;;\nesac\nexit 1\n',
                f"probe: mise bin-paths {LINT} exited 2",
                id="a-bin-paths-that-exits-2",
            ),
        ],
    )
    def test_a_cause_that_ends_the_process_not_judged_prints_its_line_last_on_standard_error(
        self, capfd: pytest.CaptureFixture[str], tool: str, binary: str, mise: str | None, line: str
    ) -> None:
        """`executable` called in process ends in `SystemExit` not judged, its line the last on standard error.

        Args:
            capfd: Captures standard error at the descriptor, since mise streams its text there.
            tool: The `[tools]` key asked for.
            binary: The binary asked for.
            mise: The `mise` script that answers first on the `PATH`, none for the real one.
            line: The line standard error ends with.
        """
        if mise is not None:
            directory = self.tmp_path / "mock-bin"
            directory.mkdir()
            script = directory / "mise"
            script.write_text(mise, encoding="utf-8")
            script.chmod(0o755)
            self.monkeypatch.setenv("PATH", str(directory))

        with pytest.raises(SystemExit) as raised:
            _mise.executable("probe", tool=tool, binary=binary)

        lines = capfd.readouterr().err.splitlines()
        assert raised.value.code == _runner.Verdict.NOT_JUDGED, f"the exit was {raised.value.code!r}; stderr:\n{lines}"
        assert lines[-1:] == [line], f"standard error was {lines!r}, expected {line!r} last"


class TestNotJudged:
    """Each cause `executable` cannot return a binary for ends the process not judged, in one line under the check's name."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Give the case a package copy to tamper with and an empty cache of its own.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.parent = tmp_path / "scratch"
        self.copy = package_copy(self.parent)
        self.cold = tmp_path / "cold-cache"
        self.lint = tool_key("golangci-lint")

    def run(self, tool: str, binary: str, **env: str) -> tuple[str, list[str]]:
        """Run `executable("probe", ...)` in a child over the copy, under a cold cache unless the case sets another.

        Args:
            tool: The `[tools]` key asked for.
            binary: The binary asked for.
            **env: Variables set over the test environment.

        Returns:
            The child's verdict words, and the lines of its standard error.
        """
        done = run_in_copy(self.parent, PROGRAM, tool, binary, **{"XDG_CACHE_HOME": str(self.cold), **env})
        return _runner.words(done.returncode), done.stderr.splitlines()

    def assert_not_judged_by(self, words: str, lines: list[str], line: str) -> None:
        """Assert the verdict is not judged, the line is the last on standard error, and mise's own text precedes it.

        Args:
            words: The verdict words.
            lines: The lines of standard error.
            line: The expected line.
        """
        assert words == "not judged", f"the child ended {words!r}; standard error:\n" + "\n".join(lines)
        assert lines[-1:] == [line], f"standard error was {lines!r}, expected {line!r} last"
        assert len(lines) > 1, f"standard error held only {line!r}, not mise's own text above it"

    def test_a_tools_own_zeroed_checksum_is_not_judged_and_mise_names_the_mismatch(self) -> None:
        """A download that fails the lock ends not judged on the install line, and mise's text names the mismatch."""
        lock = self.copy / "_tools" / "mise.lock"
        original = lock.read_text()
        lock.write_text(zero_checksums(original, self.lint))
        assert lock.read_text() != original, f"{self.lint} has no checksum in the shipped lock to zero"

        words, lines = self.run(self.lint, "golangci-lint")

        self.assert_not_judged_by(words, lines, f"probe: mise install --locked {self.lint} exited 1")
        assert any("Checksum mismatch" in line for line in lines), f"mise's text did not name it:\n{lines!r}"

    def test_no_mise_on_the_path_is_not_judged_naming_it_first(self, tmp_path: Path) -> None:
        """With a `PATH` holding no `mise`, standard error is exactly the not-on-`PATH` line.

        Args:
            tmp_path: The case's temporary directory.
        """
        empty = tmp_path / "empty-path"
        empty.mkdir()

        words, lines = self.run(self.lint, "golangci-lint", PATH=str(empty))

        assert words == "not judged", f"the child ended {words!r}; standard error:\n" + "\n".join(lines)
        assert lines == ["probe: mise is not on PATH"], f"standard error was {lines!r}"

    def test_a_cold_cache_with_no_network_is_not_judged_on_the_install_line(self) -> None:
        """First use with the proxy a closed port ends not judged on the install line, with mise's text."""
        url = f"http://127.0.0.1:{closed_port()}"

        words, lines = self.run(self.lint, "golangci-lint", HTTPS_PROXY=url, https_proxy=url)

        self.assert_not_judged_by(words, lines, f"probe: mise install --locked {self.lint} exited 1")

    def test_a_lock_lacking_the_host_platform_is_not_judged_on_the_install_line(self) -> None:
        """A lock with no platform table for the tool ends not judged on the install line, with mise's text."""
        lock = self.copy / "_tools" / "mise.lock"
        original = lock.read_text()
        lock.write_text(drop_platforms(original, self.lint))
        assert lock.read_text() != original, f"{self.lint} has no platform table in the shipped lock to drop"

        words, lines = self.run(self.lint, "golangci-lint")

        self.assert_not_judged_by(words, lines, f"probe: mise install --locked {self.lint} exited 1")
