"""Specifies check_arch.likec4, the pinned LikeC4 runner, and the `likec4` passthrough console script.

See check-arch/README.md. Each case's id is its row in the case inventory.

`cache_key` and `cache_base` are pure and need no foreign tool. Every other case runs the real npm
and the real LikeC4 under the sandbox (arch_repo.Sandbox), in-process or through the installed
console script; LikeC4 is installed through it once per session (conftest.py).
"""

import json
import platform
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from types import FunctionType

import pytest
from arch_repo import Sandbox, plain
from check_arch import likec4

NODE_MISSING = (
    "check-arch: node not found on PATH; check-arch needs Node and npm (the consumer's own runtime, not pinned here)"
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

SECRETS = {"CHECK_ARCH_SENTINEL": "kept-out", "GITHUB_TOKEN": "ghp_kept_out"}
ALLOWLISTED = frozenset({"PATH", "HOME"})
# coverage's `patch = ["execv"]` injects this into an exec'd environment under --cov.
COVERAGE_INJECTED = frozenset({"COVERAGE_PROCESS_CONFIG"})

_WRAPPER = """#!{bash}
names=()
while IFS= read -r -d '' entry; do names+=("${{entry%%=*}}"); done < /proc/$$/environ
echo "${{names[*]}}" >> {log}
exec {real} "$@"
"""

CHECK_ARCH = Path(__file__).resolve().parents[1]

CACHE_KEYS = [
    pytest.param(
        b"lock one",
        "20adf566ae5cbdd97d7b841efebead0f1dcae2304cd0859dc4c374361750844d-plan9-zz9",
        id="P31 lock one",
    ),
    pytest.param(
        b"lock two",
        "7e7664cca9ccc35cf6c8cd56527b22f12d5bfbfbd15b72366c6f552f6abd51e1-plan9-zz9",
        id="P31 lock two",
    ),
]

CACHE_BASES = [
    pytest.param({"XDG_CACHE_HOME": "/xdg", "HOME": "/home/u"}, Path("/xdg/wise-ci/check-arch"), id="P32 set"),
    pytest.param({"HOME": "/home/u"}, Path("/home/u/.cache/wise-ci/check-arch"), id="P32 unset"),
    pytest.param(
        {"XDG_CACHE_HOME": "", "HOME": "/home/u"},
        Path("/home/u/.cache/wise-ci/check-arch"),
        id="P32 empty",
    ),
]

MISSING_TOOLS = [
    pytest.param((), NODE_MISSING, id="P33 node absent"),
    pytest.param(("node",), NPM_MISSING, id="P34 npm absent"),
]

VALIDATE = [
    pytest.param(GOOD_MODEL, True, None, id="P37 good model"),
    pytest.param(
        BAD_MODEL,
        False,
        "check-arch: the model does not validate (likec4 exit 1)",
        id="P38 syntax error",
    ),
]


def is_help_page_of(subcommand: str, text: str) -> bool:
    """True when `text` is the help page of `subcommand`: its own usage line, at column 0.

    The top-level help lists ` likec4 start [path]` indented, which this does not match.

    Args:
        subcommand: The `likec4` subcommand.
        text: The file's text.

    Returns:
        True when the text opens with the subcommand's own usage line.
    """
    usage = rf"^likec4 {re.escape(subcommand)} \[path\]"
    return re.search(usage, plain(text), re.MULTILINE) is not None


HELP_PAGES = [
    pytest.param(("start", "--help"), "start", True, id="P41 start"),
    pytest.param(
        ("codegen", "webcomponent", "--help"),
        "codegen webcomponent",
        True,
        id="P41 codegen webcomponent",
    ),
    pytest.param(("no-such-subcommand", "--help"), "start", False, id="P42 unknown subcommand is not start"),
]


def drive_validate(test: "TestChildEnvironment") -> None:
    """Run `likec4.validate` in-process under the spy PATH.

    Args:
        test: The test instance whose fixtures the driver uses.
    """
    test.monkeypatch.setenv("PATH", test.spy.path)
    model = test.tmp_path / "model"
    model.mkdir()
    (model / "model.likec4").write_text(GOOD_MODEL)
    likec4.validate(model)


def drive_run(test: "TestChildEnvironment") -> None:
    """Run `likec4.run` in-process under the spy PATH.

    Args:
        test: The test instance whose fixtures the driver uses.
    """
    test.monkeypatch.setenv("PATH", test.spy.path)
    likec4.run("--version")


def drive_passthrough(test: "TestChildEnvironment") -> None:
    """Run the `likec4` console script under the spy PATH.

    Args:
        test: The test instance whose fixtures the driver uses.
    """
    test.sandbox.run_likec4("--version", PATH=test.spy.path)


def drive_npm_ci(test: "TestChildEnvironment") -> None:
    """Run the console script on a cold cache with an offline HOME, so `npm ci` runs and fails.

    Args:
        test: The test instance whose fixtures the driver uses.
    """
    # The offline install fails; the npm wrapper's record is the measurement, not that result.
    test.sandbox.run_likec4(
        "--version",
        PATH=test.spy.path,
        HOME=str(offline_home(test.tmp_path)),
        XDG_CACHE_HOME=str(test.tmp_path / "cold-cache"),
    )


CHILD_ENV = [
    pytest.param(drive_validate, "node", frozenset(), id="P43 validate"),
    pytest.param(drive_run, "node", frozenset(), id="P43 run"),
    pytest.param(drive_passthrough, "node", COVERAGE_INJECTED, id="P43 passthrough"),
    pytest.param(drive_npm_ci, "npm", frozenset(), id="P43 npm ci"),
]


class EnvSpy:
    """Recording `node` and `npm` wrappers, in `directory`, first on `path`, over the real tools on `real_path`.

    Each wrapper appends the names of the environment variables it was exec'd with (read from `/proc/<pid>/environ`,
    so the shell adds none) to a log, then execs the tool.

    Attributes:
        TOOLS: The names of the wrapped tools.
    """

    TOOLS = ("node", "npm")

    def __init__(self, directory: Path, real_path: str):
        """Write the wrappers into `directory` and prepend it to the PATH.

        Args:
            directory: The directory to build the repository in.
            real_path: The real PATH the wrappers run the tools from.
        """
        bash = shutil.which("bash")
        assert bash, "bash must be on the real PATH"
        directory.mkdir(parents=True)
        self.directory = directory
        self.path = f"{directory}:{real_path}"
        for tool in self.TOOLS:
            real = shutil.which(tool, path=real_path)
            assert real, f"{tool} must be on the sandbox PATH"
            wrapper = directory / tool
            wrapper.write_text(_WRAPPER.format(bash=bash, log=self._log(tool), real=real))
            wrapper.chmod(0o755)

    def _log(self, tool: str) -> Path:
        """The log file of a wrapped tool.

        Args:
            tool: The tool whose invocations are read.

        Returns:
            The log's path.
        """
        return self.directory / f"{tool}.log"

    def records(self, tool: str) -> list[frozenset[str]]:
        """One frozenset of variable names per invocation of `tool`.

        Args:
            tool: The tool whose invocations are read.

        Returns:
            The records, one per invocation.
        """
        log = self._log(tool)
        lines = log.read_text().splitlines() if log.exists() else []
        return [frozenset(line.split()) for line in lines]


def offline_home(tmp_path: Path) -> Path:
    """A HOME whose `.npmrc` sets `offline=true` and an empty npm cache, so no install can succeed.

    Args:
        tmp_path: A fresh temporary directory.

    Returns:
        The HOME directory.
    """
    home = tmp_path / "offline-home"
    home.mkdir()
    (home / ".npmrc").write_text(f"offline=true\ncache={tmp_path / 'empty-npm-cache'}\n")
    return home


def pinned_version() -> str:
    """Read the LikeC4 version pinned in `package.json`.

    Returns:
        The pinned version.
    """
    manifest = json.loads((likec4.PACKAGE_DIR / "package.json").read_text())
    return manifest["dependencies"]["likec4"]


@pytest.mark.parametrize(("lock", "expected"), CACHE_KEYS)
def test_cache_key_is_the_sha256_of_the_lock_then_platform_and_machine(
    lock: bytes, expected: str, monkeypatch: pytest.MonkeyPatch
):
    """Cache key is the sha256 of the lock then platform and machine.

    Args:
        lock: The bytes of `package-lock.json`.
        expected: The expected result.
        monkeypatch: The pytest monkeypatch fixture.
    """
    monkeypatch.setattr(sys, "platform", "plan9")
    monkeypatch.setattr(platform, "machine", lambda: "zz9")

    key = likec4.cache_key(lock)

    assert key == expected, f"cache_key({lock!r}) was {key!r}, expected {expected!r}"


@pytest.mark.parametrize(("environ", "expected"), CACHE_BASES)
def test_cache_base_follows_xdg_cache_home_else_home(environ: dict[str, str], expected: Path):
    """Cache base follows xdg cache home else home.

    Args:
        environ: The environment passed to `cache_base`.
        expected: The expected result.
    """
    base = likec4.cache_base(environ)

    assert base == expected, f"cache_base({environ!r}) was {base}, expected {expected}"


class TestRunner:
    """The runner and the console script, against the real npm and the real LikeC4."""

    @pytest.fixture(autouse=True)
    def setup(self, sandbox: Sandbox, tmp_path: Path):
        """Bind the sandbox and an offline HOME to the test.

        Args:
            sandbox: The sandbox the real LikeC4 runs under.
            tmp_path: A fresh temporary directory.
        """
        self.sandbox = sandbox
        self.tmp_path = tmp_path
        self.offline = {"HOME": str(offline_home(tmp_path))}

    def write_model(self, name: str, text: str) -> Path:
        """Write `<name>/<name>.likec4` and return its directory.

        Args:
            name: The artifact's name.
            text: The file's text.

        Returns:
            The model's directory.
        """
        directory = self.tmp_path / name
        directory.mkdir()
        (directory / f"{name}.likec4").write_text(text)
        return directory

    def path_with(self, tools: tuple[str, ...]) -> str:
        """A PATH directory holding only the named real tools.

        Args:
            tools: The names of the real tools to link into the directory.

        Returns:
            The directory's path, for use as PATH.
        """
        directory = self.tmp_path / "bin"
        directory.mkdir()
        for tool in tools:
            real = shutil.which(tool, path=self.sandbox.path)
            assert real, f"{tool} must be on the sandbox PATH"
            (directory / tool).symlink_to(real)
        return str(directory)

    def entries(self, cache: Path) -> list[Path]:
        """List the cached installs.

        Args:
            cache: The cache directory.

        Returns:
            The entries under the cache base, sorted.
        """
        base = likec4.cache_base({"XDG_CACHE_HOME": str(cache)})
        return sorted(base.iterdir()) if base.exists() else []

    @pytest.mark.parametrize(("present", "message"), MISSING_TOOLS)
    def test_a_missing_tool_on_a_cold_cache_exits_with_the_message_and_installs_nothing(
        self, present: tuple[str, ...], message: str
    ):
        """A missing tool on a cold cache exits with the message and installs nothing.

        Args:
            present: The tools present on the PATH.
            message: The commit message.
        """
        cold_cache = self.tmp_path / "cache"

        result = self.sandbox.run_likec4("--version", PATH=self.path_with(present), XDG_CACHE_HOME=str(cold_cache))

        assert result.returncode == 1, f"exit {result.returncode}, expected 1"
        assert result.stderr.strip() == message, f"stderr {result.stderr!r}, expected {message!r}"
        assert not cold_cache.exists() or not list(cold_cache.rglob("*")), (
            f"the missing tool left {list(cold_cache.rglob('*'))} in the cache"
        )

    def test_a_cache_hit_installs_nothing_and_prints_the_pinned_version(self):
        """P35: under `offline=true` and an empty npm cache no install can succeed, so success is the cache hit."""
        before = self.entries(self.sandbox.cache)

        result = self.sandbox.run_likec4("--version", XDG_CACHE_HOME=str(self.sandbox.cache), HOME=self.offline["HOME"])

        assert result.returncode == 0, f"exit {result.returncode}; stderr {result.stderr!r}"
        assert plain(result.stdout).strip() == pinned_version(), (
            f"printed {result.stdout!r}, expected {pinned_version()!r}"
        )
        assert self.entries(self.sandbox.cache) == before, "the run changed the cache entries"

    def test_a_failed_npm_ci_exits_with_the_message_and_leaves_nothing(self):
        """P36."""
        cache = self.tmp_path / "cache"
        base = likec4.cache_base({"XDG_CACHE_HOME": str(cache)})
        final = base / likec4.cache_key((likec4.PACKAGE_DIR / "package-lock.json").read_bytes())

        result = self.sandbox.run_likec4("--version", XDG_CACHE_HOME=str(cache), HOME=self.offline["HOME"])

        expected = (
            r"^check-arch: npm ci failed \(exit \d+\) installing LikeC4 into "
            + re.escape(str(final))
            + r"; needs the npm registry on first use$"
        )
        assert result.returncode == 1, f"exit {result.returncode}, expected 1"
        assert re.search(expected, result.stderr, re.MULTILINE), (
            f"stderr {result.stderr!r} lacks the npm ci message for {final}"
        )
        assert self.entries(cache) == [], f"the failed install left {self.entries(cache)}"

    @pytest.mark.usefixtures("in_sandbox")
    @pytest.mark.parametrize(("model_text", "expected", "stderr_line"), VALIDATE)
    def test_validate_reports_whether_the_model_passed(
        self,
        model_text: str,
        expected: bool,
        stderr_line: str | None,
        capfd: pytest.CaptureFixture[str],
    ):
        """Validate reports whether the model passed.

        Args:
            model_text: The model's text.
            expected: The expected result.
            stderr_line: The line stderr must carry, if any.
            capfd: The pytest fixture capturing file-descriptor output.
        """
        model = self.write_model("model", model_text)

        valid = likec4.validate(model)

        captured = capfd.readouterr()
        stderr_lines = plain(captured.err).splitlines()
        assert valid is expected, f"validate returned {valid}, expected {expected}"
        assert (stderr_line in stderr_lines) == (stderr_line is not None), (
            f"stderr {captured.err!r} against the line {stderr_line!r}"
        )
        assert "does not validate" not in plain(captured.out), f"the line went to stdout: {captured.out!r}"

    def test_export_json_writes_the_outfile_in_the_callers_working_directory(self):
        """P39."""
        self.write_model("model", GOOD_MODEL)

        result = self.sandbox.run_likec4("export", "json", "model", "-o", "out.json", cwd=self.tmp_path)

        assert result.returncode == 0, f"exit {result.returncode}; stderr {result.stderr!r}"
        elements = json.loads((self.tmp_path / "out.json").read_text())["elements"]
        assert "a" in elements, f"elements {list(elements)} lack 'a'"

    def test_validate_of_a_bad_model_exits_1_and_the_diagnostic_names_the_file(self):
        """P40."""
        self.write_model("bad", BAD_MODEL)

        result = self.sandbox.run_likec4("validate", "bad", cwd=self.tmp_path)

        output = plain(result.stdout + result.stderr)
        assert result.returncode == 1, f"exit {result.returncode}, expected 1"
        assert "bad.likec4" in output, f"the diagnostic does not name bad.likec4: {output!r}"

    @pytest.mark.parametrize(("invocation", "page_of", "is_page"), HELP_PAGES)
    def test_the_pinned_cli_offers_the_subcommands_consumers_run(
        self, invocation: tuple[str, ...], page_of: str, is_page: bool
    ):
        """The pinned cli offers the subcommands consumers run.

        Args:
            invocation: The arguments passed to `likec4`.
            page_of: The subcommand whose help page is looked for.
            is_page: Whether the output is expected to be that help page.
        """
        result = self.sandbox.run_likec4(*invocation)

        found = is_help_page_of(page_of, result.stdout + result.stderr)
        assert found is is_page, f"help page of {page_of!r} found={found}, expected {is_page}"
        if is_page:
            assert result.returncode == 0, f"exit {result.returncode} for {invocation}; stderr {result.stderr!r}"


class TestChildEnvironment:
    """The environment each child process of the runner receives.

    Recorded by `node` and `npm` wrappers first on the PATH. The caller's `GITHUB_TOKEN` and a sentinel never reach
    it.
    """

    @pytest.fixture(autouse=True)
    def setup(self, sandbox: Sandbox, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        """Bind the sandbox and an environment spy to the test.

        Args:
            sandbox: The sandbox the real LikeC4 runs under.
            tmp_path: A fresh temporary directory.
            monkeypatch: The pytest monkeypatch fixture.
        """
        self.sandbox = sandbox
        self.tmp_path = tmp_path
        self.monkeypatch = monkeypatch
        self.spy = EnvSpy(tmp_path / "spy-bin", sandbox.path)

    @pytest.mark.usefixtures("in_sandbox")
    @pytest.mark.parametrize(("drive", "tool", "injected"), CHILD_ENV)
    def test_each_child_process_gets_only_the_allowlisted_keys(
        self, drive: FunctionType, tool: str, injected: frozenset[str]
    ):
        """Each child process gets only the allowlisted keys.

        Args:
            drive: The function that runs the code under test.
            tool: The tool whose invocations are read.
            injected: The variable names the environment spy records beyond the allowlist.
        """
        for key, value in SECRETS.items():
            self.monkeypatch.setenv(key, value)

        drive(self)

        records = self.spy.records(tool)
        assert records, f"the {tool} wrapper recorded no invocation for {drive.__name__}"
        assert records[0] - injected == ALLOWLISTED, (
            f"{drive.__name__} ran {tool} with {sorted(records[0] - injected)}, expected {sorted(ALLOWLISTED)}"
        )


def test_the_wheel_carries_the_lock(tmp_path: Path):
    """P44: the runner installs LikeC4 from `package.json` and its lock, which the wheel must carry.

    Args:
        tmp_path: A fresh temporary directory.
    """
    result = subprocess.run(
        ["uv", "build", "--wheel", "--out-dir", str(tmp_path), str(CHECK_ARCH)],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    (wheel,) = tmp_path.glob("*.whl")
    names = zipfile.ZipFile(wheel).namelist()
    assert "check_arch/package.json" in names, f"wheel members {names} lack package.json"
    assert "check_arch/package-lock.json" in names, f"wheel members {names} lack package-lock.json"
