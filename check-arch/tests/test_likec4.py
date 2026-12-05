"""Specifies check_arch.likec4, the pinned LikeC4 runner, and the `likec4` passthrough console
script (check-arch/README.md).

`cache_key` and `cache_base` are pure functions and need no foreign tool. Every other case runs
the real npm and the real LikeC4 under the sandbox (sandbox.py), in-process or through the
installed console script, which LikeC4 is installed through once per session (conftest.py).
"""

import hashlib
import json
import platform
import re
import shutil
import sys
from pathlib import Path

import pytest

from check_arch import likec4
from sandbox import EnvSpy, Sandbox, home_with_npmrc, plain

NODE_MISSING = (
    "check-arch: node not found on PATH; check-arch needs Node and npm "
    "(the consumer's own runtime, not pinned here)"
)
NPM_MISSING = NODE_MISSING.replace("node not found", "npm not found")

GOOD_MODEL = """\
specification {
  element system
}
model {
  a = system 'A'
  b = system 'B'
  a -> b 'uses'
}
views {
  view index {
    include *
  }
}
"""

BAD_MODEL = """\
specification {
  element system
}
model {
  a = system 'A'
  b = = system 'B'
}
"""


def pinned_version() -> str:
    manifest = json.loads((likec4.PACKAGE_DIR / "package.json").read_text())
    return manifest["dependencies"]["likec4"]


def offline_home(tmp_path: Path) -> Path:
    """A HOME whose `.npmrc` sets `offline=true` and an empty npm cache, so no install can succeed."""
    return home_with_npmrc(
        tmp_path / "offline-home", offline="true", cache=str(tmp_path / "empty-npm-cache")
    )


def write_model(directory: Path, text: str, name: str = "m.likec4") -> Path:
    directory.mkdir(parents=True)
    (directory / name).write_text(text)
    return directory


def is_help_page_of(subcommand: str, text: str) -> bool:
    """True when `text` is the help page of `subcommand`: its own usage line, at column 0. The
    top-level help lists `  likec4 start [path]` indented, which this does not match."""
    usage = rf"^likec4 {re.escape(subcommand)} \[path\]"
    return re.search(usage, plain(text), re.MULTILINE) is not None


def test_cache_key_is_the_sha256_of_the_lock_then_platform_and_machine(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(sys, "platform", "plan9")
    monkeypatch.setattr(platform, "machine", lambda: "zz9")

    key = likec4.cache_key(b"lock")

    assert key == f"{hashlib.sha256(b'lock').hexdigest()}-plan9-zz9"


def test_cache_key_is_equal_for_equal_bytes_and_differs_for_different_bytes():
    assert likec4.cache_key(b"lock one") == likec4.cache_key(b"lock one")
    assert likec4.cache_key(b"lock one") != likec4.cache_key(b"lock two")


def test_cache_base_uses_xdg_cache_home_when_set():
    base = likec4.cache_base({"XDG_CACHE_HOME": "/xdg", "HOME": "/home/u"})
    assert base == Path("/xdg/wise-ci/check-arch")


def test_cache_base_falls_back_to_home_when_xdg_cache_home_is_unset():
    base = likec4.cache_base({"HOME": "/home/u"})
    assert base == Path("/home/u/.cache/wise-ci/check-arch")


def test_cache_base_falls_back_to_home_when_xdg_cache_home_is_empty():
    base = likec4.cache_base({"XDG_CACHE_HOME": "", "HOME": "/home/u"})
    assert base == Path("/home/u/.cache/wise-ci/check-arch")


class TestRunner:
    """The runner and the console script, against the real npm and the real LikeC4."""

    @pytest.fixture(autouse=True)
    def setup(self, sandbox: Sandbox, tmp_path: Path):
        self.sandbox = sandbox
        self.tmp_path = tmp_path
        self.offline = {"HOME": str(offline_home(tmp_path))}

    def path_without_npm(self) -> str:
        node_only = self.tmp_path / "node-only-bin"
        node_only.mkdir()
        real_node = shutil.which("node", path=self.sandbox.path)
        assert real_node, "node must be on the sandbox PATH"
        (node_only / "node").symlink_to(real_node)
        return str(node_only)

    def path_without_node(self) -> str:
        empty = self.tmp_path / "empty-bin"
        empty.mkdir()
        return str(empty)

    def missing_path(self, missing: str) -> str:
        return self.path_without_node() if missing == "node" else self.path_without_npm()

    def assert_exits_with_missing_message(self, missing: str, result) -> None:
        message = NODE_MISSING if missing == "node" else NPM_MISSING
        assert result.returncode == 1, f"exit {result.returncode} with {missing} missing, want 1"
        assert result.stderr.strip() == message, f"stderr {result.stderr!r}, want {message!r}"

    @pytest.mark.parametrize("missing", ["node", "npm"])
    def test_a_missing_node_or_npm_on_a_cold_cache_exits_with_the_message_and_installs_nothing(
        self, missing: str
    ):
        cold_cache = self.tmp_path / "cache"

        result = self.sandbox.run_likec4(
            "--version", PATH=self.missing_path(missing), XDG_CACHE_HOME=str(cold_cache)
        )

        self.assert_exits_with_missing_message(missing, result)
        left = list(cold_cache.rglob("*")) if cold_cache.exists() else []
        assert not left, f"a missing {missing} left {left} in the cache"

    @pytest.mark.parametrize("missing", ["node", "npm"])
    def test_a_missing_node_or_npm_on_a_warm_cache_still_exits_with_the_message(self, missing: str):
        result = self.sandbox.run_likec4(
            "--version",
            PATH=self.missing_path(missing),
            XDG_CACHE_HOME=str(self.sandbox.cache),
        )

        self.assert_exits_with_missing_message(missing, result)

    def test_a_cache_hit_installs_nothing_even_when_npm_could_not(self):
        """A reinstall under an `.npmrc` with `offline=true` and an empty npm cache cannot succeed, so
        success here is the cache hit."""
        result = self.sandbox.run_likec4("--version", **self.offline)

        assert result.returncode == 0, result.stderr
        version = plain(result.stdout).strip()
        assert version == pinned_version(), f"printed {version!r}, want {pinned_version()!r}"

    def test_a_failed_npm_ci_exits_with_the_message_and_leaves_no_directory(self):
        cache_home = self.tmp_path / "cache"
        env = self.sandbox.env(XDG_CACHE_HOME=str(cache_home), **self.offline)
        base = likec4.cache_base(env)
        key = likec4.cache_key((likec4.PACKAGE_DIR / "package-lock.json").read_bytes())
        final = base / key

        result = self.sandbox.run_likec4(
            "--version", XDG_CACHE_HOME=str(cache_home), **self.offline
        )

        expected = (
            r"^check-arch: npm ci failed \(exit \d+\) installing LikeC4 into "
            + re.escape(str(final))
            + r"; needs the npm registry on first use$"
        )
        left = list(base.iterdir()) if base.exists() else []
        assert result.returncode == 1, f"exit {result.returncode}, want 1"
        assert re.search(
            expected, result.stderr, re.MULTILINE
        ), f"stderr {result.stderr!r} lacks the npm ci message for {final}"
        assert not final.exists(), f"the failed install left {final}"
        assert not left, f"the failed install left {left} (a staging directory)"

    @pytest.mark.usefixtures("in_sandbox")
    def test_validate_returns_true_for_a_good_model(self):
        model = write_model(self.tmp_path / "good", GOOD_MODEL)

        valid = likec4.validate(model)

        assert valid is True, "a good model did not validate"

    @pytest.mark.usefixtures("in_sandbox")
    def test_validate_returns_false_and_prints_its_line_for_a_syntax_error(
        self, capfd: pytest.CaptureFixture[str]
    ):
        model = write_model(self.tmp_path / "bad", BAD_MODEL, name="bad.likec4")

        valid = likec4.validate(model)

        captured = capfd.readouterr()
        line = "check-arch: the model does not validate (likec4 exit "
        assert valid is False, "a model with a syntax error validated"
        assert line + "1)" in plain(captured.err).splitlines(), captured.err
        assert line not in plain(captured.out), f"the line went to stdout: {captured.out!r}"

    def test_export_json_writes_the_outfile_in_the_callers_working_directory(self):
        write_model(self.tmp_path / "model", GOOD_MODEL)

        result = self.sandbox.run_likec4(
            "export", "json", "model", "-o", "out.json", cwd=self.tmp_path
        )

        assert result.returncode == 0, result.stderr
        exported = json.loads((self.tmp_path / "out.json").read_text())
        assert "a" in exported["elements"], f"elements {list(exported['elements'])} lack 'a'"

    def test_validate_of_a_bad_model_exits_1_and_the_diagnostic_names_the_file(self):
        write_model(self.tmp_path / "bad", BAD_MODEL, name="bad.likec4")

        result = self.sandbox.run_likec4("validate", "bad", cwd=self.tmp_path)

        output = plain(result.stdout + result.stderr)
        assert result.returncode == 1, f"exit {result.returncode}, want 1"
        assert "bad.likec4" in output, f"the diagnostic does not name bad.likec4: {output!r}"

    @pytest.mark.parametrize(
        "invocation, named",
        [
            pytest.param(("start",), "start", id="start"),
            pytest.param(
                ("codegen", "webcomponent"), "codegen webcomponent", id="codegen-webcomponent"
            ),
        ],
    )
    def test_the_pinned_cli_offers_the_subcommands_consumers_run(
        self, invocation: tuple[str, ...], named: str
    ):
        result = self.sandbox.run_likec4(*invocation, "--help")

        assert result.returncode == 0, result.stderr
        assert is_help_page_of(
            named, result.stdout + result.stderr
        ), f"no help page for {named!r} in the output of {invocation} --help"

    def test_the_help_page_predicate_rejects_the_top_level_help_of_an_unknown_subcommand(self):
        result = self.sandbox.run_likec4("no-such-subcommand", "--help")

        assert not is_help_page_of(
            "start", result.stdout + result.stderr
        ), "the top-level help was taken for the help page of start"


SENTINEL = "CHECK_ARCH_SENTINEL"
CALLERS_SECRETS = {SENTINEL: "kept-out", "GITHUB_TOKEN": "ghp_kept_out"}


def test_env_keys_are_path_and_home():
    assert likec4.ENV_KEYS == frozenset({"PATH", "HOME"})


def test_child_env_is_the_allowlisted_keys_the_caller_has(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PATH", "/a/bin")
    monkeypatch.setenv("HOME", "/h")
    for key, value in CALLERS_SECRETS.items():
        monkeypatch.setenv(key, value)

    assert likec4.child_env() == {"PATH": "/a/bin", "HOME": "/h"}


def test_child_env_omits_an_allowlisted_key_the_caller_lacks(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PATH", "/a/bin")
    monkeypatch.delenv("HOME")

    assert likec4.child_env() == {"PATH": "/a/bin"}


class TestChildEnvironment:
    """The environment each child process of the runner receives, recorded by `node` and `npm`
    wrappers first on the PATH. The caller's `GITHUB_TOKEN` and a sentinel never reach it."""

    @pytest.fixture(autouse=True)
    def setup(self, sandbox: Sandbox, tmp_path: Path):
        self.sandbox = sandbox
        self.tmp_path = tmp_path
        self.spy = EnvSpy(tmp_path / "spy-bin", sandbox.path)

    def expected(self) -> frozenset[str]:
        """The `ENV_KEYS` the caller's environment (the sandbox's, with the spy's PATH) has."""
        return likec4.ENV_KEYS & set(self.sandbox.env(PATH=self.spy.path))

    def first_record(self, tool: str) -> frozenset[str]:
        records = self.spy.records(tool)
        assert records, f"the {tool} wrapper recorded no invocation"
        return records[0]

    @pytest.mark.parametrize(
        "call",
        [
            pytest.param(lambda model: likec4.validate(model), id="validate"),
            pytest.param(lambda model: likec4.run("--version"), id="run"),
        ],
    )
    def test_each_in_process_call_runs_likec4_with_only_the_allowlisted_keys(
        self, call, in_sandbox: Sandbox, monkeypatch: pytest.MonkeyPatch
    ):
        model = write_model(self.tmp_path / "good", GOOD_MODEL)
        monkeypatch.setenv("PATH", self.spy.path)
        for key, value in CALLERS_SECRETS.items():
            monkeypatch.setenv(key, value)

        call(model)

        assert self.first_record("node") == self.expected()

    def test_the_passthrough_runs_likec4_with_only_the_allowlisted_keys(self):
        result = self.sandbox.run_likec4("--version", PATH=self.spy.path, **CALLERS_SECRETS)

        assert result.returncode == 0, result.stderr
        # coverage's `patch = ["execv"]` injects COVERAGE_PROCESS_CONFIG into an exec'd environment
        # under --cov.
        assert self.first_record("node") - {"COVERAGE_PROCESS_CONFIG"} == self.expected()

    def test_npm_ci_runs_with_only_the_allowlisted_keys(self):
        # The offline install fails; the npm wrapper's record is the measurement, not that result.
        self.sandbox.run_likec4(
            "--version",
            PATH=self.spy.path,
            HOME=str(offline_home(self.tmp_path)),
            XDG_CACHE_HOME=str(self.tmp_path / "cold-cache"),
            **CALLERS_SECRETS,
        )

        assert self.first_record("npm") == self.expected()
