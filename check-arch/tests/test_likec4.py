"""Specifies check_arch.likec4, the pinned LikeC4 runner, and the `likec4` passthrough console
script (check-arch/README.md; wise-ci issue 74 plan, S1).

T0 cases import the module and need no foreign tool: `cache_key`, `cache_base`. T1 cases run the
real npm and the real LikeC4 under the sandbox (sandbox.py), in-process or through the console
script. T2 cases run the installed `likec4` console script as a subprocess, which LikeC4 is
installed through once per session (conftest.py).
"""

import hashlib
import json
import platform
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from check_arch import likec4
from sandbox import Sandbox, plain

CHECK_ARCH = Path(__file__).resolve().parents[1]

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


def write_model(directory: Path, text: str, name: str = "m.likec4") -> Path:
    directory.mkdir(parents=True)
    (directory / name).write_text(text)
    return directory


# ---------------------------------------------------------------------------------------------
# T0: cache_key
# ---------------------------------------------------------------------------------------------


def test_cache_key_is_the_sha256_of_the_lock_then_platform_and_machine():
    lock = b'{"lockfileVersion": 3}\n'
    expected = f"{hashlib.sha256(lock).hexdigest()}-{sys.platform}-{platform.machine()}"
    assert likec4.cache_key(lock) == expected


def test_cache_key_is_equal_for_equal_bytes_and_differs_for_different_bytes():
    assert likec4.cache_key(b"lock one") == likec4.cache_key(b"lock one")
    assert likec4.cache_key(b"lock one") != likec4.cache_key(b"lock two")


def test_cache_key_ends_with_the_platform_and_machine(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(sys, "platform", "plan9")
    monkeypatch.setattr(platform, "machine", lambda: "zz9")
    key = likec4.cache_key(b"lock")
    assert key == f"{hashlib.sha256(b'lock').hexdigest()}-plan9-zz9"


# ---------------------------------------------------------------------------------------------
# T0: cache_base
# ---------------------------------------------------------------------------------------------


def test_cache_base_uses_xdg_cache_home_when_set():
    base = likec4.cache_base({"XDG_CACHE_HOME": "/xdg", "HOME": "/home/u"})
    assert base == Path("/xdg/wise-ci/check-arch")


def test_cache_base_falls_back_to_home_when_xdg_cache_home_is_unset():
    base = likec4.cache_base({"HOME": "/home/u"})
    assert base == Path("/home/u/.cache/wise-ci/check-arch")


def test_cache_base_falls_back_to_home_when_xdg_cache_home_is_empty():
    base = likec4.cache_base({"XDG_CACHE_HOME": "", "HOME": "/home/u"})
    assert base == Path("/home/u/.cache/wise-ci/check-arch")


# ---------------------------------------------------------------------------------------------
# T1, real npm: the install and the cache
# ---------------------------------------------------------------------------------------------


def test_missing_node_exits_with_the_message_and_creates_nothing(sandbox: Sandbox, tmp_path: Path):
    empty = tmp_path / "empty-bin"
    empty.mkdir()
    cache = tmp_path / "cache"

    result = sandbox.run_likec4("--version", PATH=str(empty), XDG_CACHE_HOME=str(cache))

    assert result.returncode == 1
    assert result.stderr.strip() == NODE_MISSING
    assert not cache.exists() or not any(cache.rglob("*"))


def test_missing_npm_exits_with_the_message_and_creates_nothing(sandbox: Sandbox, tmp_path: Path):
    node_only = tmp_path / "node-only-bin"
    node_only.mkdir()
    real_node = shutil.which("node", path=sandbox.path)
    assert real_node
    (node_only / "node").symlink_to(real_node)
    cache = tmp_path / "cache"

    result = sandbox.run_likec4("--version", PATH=str(node_only), XDG_CACHE_HOME=str(cache))

    assert result.returncode == 1
    assert result.stderr.strip() == NPM_MISSING
    assert not cache.exists() or not any(cache.rglob("*"))


def test_a_cache_hit_installs_nothing_even_when_npm_could_not(sandbox: Sandbox, tmp_path: Path):
    """A reinstall under `npm_config_offline` with an empty npm cache cannot succeed, so success
    here is the cache hit."""
    result = sandbox.run_likec4(
        "--version", npm_config_offline="true", npm_config_cache=str(tmp_path / "empty-npm-cache")
    )

    assert result.returncode == 0, result.stderr
    assert plain(result.stdout).strip() == pinned_version()


def test_a_failed_npm_ci_exits_with_the_message_and_leaves_no_directory(
    sandbox: Sandbox, tmp_path: Path
):
    cache_home = tmp_path / "cache"
    env = sandbox.env(
        XDG_CACHE_HOME=str(cache_home),
        npm_config_offline="true",
        npm_config_cache=str(tmp_path / "empty-npm-cache"),
    )
    key = likec4.cache_key((likec4.PACKAGE_DIR / "package-lock.json").read_bytes())
    base = likec4.cache_base(env)
    final = base / key

    result = sandbox.run_likec4(
        "--version",
        XDG_CACHE_HOME=env["XDG_CACHE_HOME"],
        npm_config_offline="true",
        npm_config_cache=env["npm_config_cache"],
    )

    expected = (
        r"^check-arch: npm ci failed \(exit \d+\) installing LikeC4 into "
        + re.escape(str(final))
        + r"; needs the npm registry on first use$"
    )
    assert result.returncode == 1
    assert re.search(expected, result.stderr, re.MULTILINE), result.stderr
    assert not final.exists()
    assert not base.exists() or not any(base.iterdir())


# ---------------------------------------------------------------------------------------------
# T1, real LikeC4 through validate
# ---------------------------------------------------------------------------------------------


def test_validate_returns_true_for_a_good_model(in_sandbox: Sandbox, tmp_path: Path):
    model = write_model(tmp_path / "good", GOOD_MODEL)

    assert likec4.validate(model) is True


def test_validate_returns_false_and_prints_the_line_for_a_syntax_error(
    in_sandbox: Sandbox, tmp_path: Path, capfd: pytest.CaptureFixture[str]
):
    model = write_model(tmp_path / "bad", BAD_MODEL, name="bad.likec4")

    assert likec4.validate(model) is False

    captured = capfd.readouterr()
    lines = plain(captured.out + captured.err).splitlines()
    assert "check-arch: the model does not validate (likec4 exit 1)" in lines


# ---------------------------------------------------------------------------------------------
# T2: the `likec4` console script
# ---------------------------------------------------------------------------------------------


def test_version_prints_exactly_the_pinned_version(sandbox: Sandbox):
    result = sandbox.run_likec4("--version")

    assert result.returncode == 0, result.stderr
    assert plain(result.stdout).strip() == pinned_version()


def test_export_json_writes_the_outfile_in_the_callers_working_directory(
    sandbox: Sandbox, tmp_path: Path
):
    write_model(tmp_path / "model", GOOD_MODEL)

    result = sandbox.run_likec4("export", "json", "model", "-o", "out.json", cwd=tmp_path)

    assert result.returncode == 0, result.stderr
    exported = json.loads((tmp_path / "out.json").read_text())
    assert "a" in exported["elements"]


def test_validate_of_a_bad_model_exits_1_and_the_diagnostic_names_the_file(
    sandbox: Sandbox, tmp_path: Path
):
    write_model(tmp_path / "bad", BAD_MODEL, name="bad.likec4")

    result = sandbox.run_likec4("validate", "bad", cwd=tmp_path)

    assert result.returncode == 1
    assert "bad.likec4" in plain(result.stdout + result.stderr)


def help_names(subcommand: str, text: str) -> bool:
    """True when `text` is the help page of `subcommand`: its own usage line, at column 0. The
    top-level help lists `  likec4 start [path]` indented, which this does not match."""
    return re.search(rf"^likec4 {re.escape(subcommand)} \[path\]", plain(text), re.MULTILINE) is not None


@pytest.mark.parametrize(
    "invocation, named, expected",
    [
        pytest.param(("start",), "start", True, id="start"),
        pytest.param(("codegen", "webcomponent"), "codegen webcomponent", True, id="codegen-webcomponent"),
        pytest.param(("no-such-subcommand",), "start", False, id="bogus-falls-back-to-top-level"),
    ],
)
def test_the_pinned_cli_still_offers_the_subcommands_consumers_run(
    sandbox: Sandbox, invocation: tuple[str, ...], named: str, expected: bool
):
    result = sandbox.run_likec4(*invocation, "--help")

    if expected:
        assert result.returncode == 0, result.stderr
    assert help_names(named, result.stdout + result.stderr) is expected


def test_the_wheel_carries_the_package_json_and_its_lock(tmp_path: Path):
    result = subprocess.run(
        ["uv", "build", "--wheel", "--out-dir", str(tmp_path), str(CHECK_ARCH)],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    (wheel,) = tmp_path.glob("*.whl")
    names = zipfile.ZipFile(wheel).namelist()
    assert "check_arch/package.json" in names
    assert "check_arch/package-lock.json" in names
