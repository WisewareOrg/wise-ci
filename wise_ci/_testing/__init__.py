"""Test plumbing shared by the checks' tests; never shipped."""

import functools
import os
import re
import shutil
import subprocess
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import NamedTuple

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_ISOLATION = {
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_COUNT": "2",
    "GIT_CONFIG_KEY_0": "maintenance.auto",
    "GIT_CONFIG_VALUE_0": "false",
    "GIT_CONFIG_KEY_1": "gc.auto",
    "GIT_CONFIG_VALUE_1": "0",
}
_IDENTITY = {
    "GIT_AUTHOR_NAME": "wise-ci tests",
    "GIT_AUTHOR_EMAIL": "wise-ci-tests@wise-ci.invalid",
    "GIT_COMMITTER_NAME": "wise-ci tests",
    "GIT_COMMITTER_EMAIL": "wise-ci-tests@wise-ci.invalid",
}
_KEPT_COVERAGE_PREFIX = "COVERAGE_PROCESS_"
_DROPPED_PREFIXES = ("GIT_", "GITHUB_", "RUNNER_", "COVERAGE_")
_TRANSPORT_NAMES = frozenset(
    {
        "HTTP_PROXY",
        "http_proxy",
        "HTTPS_PROXY",
        "https_proxy",
        "ALL_PROXY",
        "all_proxy",
        "NO_PROXY",
        "no_proxy",
        "SSL_CERT_FILE",
        "REQUESTS_CA_BUNDLE",
        "NODE_EXTRA_CA_CERTS",
    }
)
_transport: dict[str, str] | None = None


def use_transport(variables: dict[str, str] | None) -> None:
    """Set the proxy variables every environment carries, or clear them.

    Args:
        variables: The proxy and certificate variables the session's advisory proxy needs, or None when it stops.
    """
    global _transport
    _transport = variables


def _is_dropped(name: str) -> bool:
    """Say whether an inherited variable must not reach a case.

    Args:
        name: The variable's name.

    Returns:
        True for git, GitHub, runner and coverage variables, except coverage's process-start ones.
    """
    return name.startswith(_DROPPED_PREFIXES) and not name.startswith(_KEPT_COVERAGE_PREFIX)


def _is_shims(entry: str) -> bool:
    """Say whether a `PATH` entry is mise's shims directory.

    Args:
        entry: One `PATH` entry.

    Returns:
        True for a directory named `shims` inside one named `mise`.
    """
    return Path(entry).parts[-2:] == ("mise", "shims")


@functools.cache
def _tool_directories() -> tuple[str, ...]:
    """Resolve once per session the real bin directories of the tools wise-ci's own root pins.

    Returns:
        The directories `mise bin-paths` prints under the root, as CI's `jdx/mise-action` puts them on `PATH`.

    Raises:
        RuntimeError: When `mise bin-paths` fails; a `PATH` shaped like a developer host is never returned.
    """
    done = subprocess.run(["mise", "bin-paths"], cwd=_ROOT, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise RuntimeError(f"mise bin-paths exited {done.returncode}, so no CI-shaped PATH can be built: {done.stderr}")
    return tuple(done.stdout.splitlines())


def _ci_path() -> str:
    """Build a `PATH` as CI has it: the pinned tools' real bin directories first, no mise shims.

    Returns:
        The tools' directories, then the current `PATH`'s entries other than mise's shims directory.
    """
    others = [entry for entry in os.environ.get("PATH", "").split(os.pathsep) if entry and not _is_shims(entry)]
    return os.pathsep.join([*_tool_directories(), *others])


def env(**overrides: str) -> dict[str, str]:
    """Build the one environment every case and child runs under.

    The machine's git configuration is shut out under a fixed identity, and every `GIT_*`, `GITHUB_*`,
    `RUNNER_*` and `COVERAGE_*` variable the case does not set itself is dropped, `COVERAGE_PROCESS_*`
    excepted so a measured run still reaches the children. Every inherited proxy variable is dropped and the
    session's advisory proxy is set in their place, so no child reaches a live advisory service by omission. `PATH`
    is CI's: the pinned tools' real bin directories first and no mise shims, so a case reads the same under a
    shim-first developer `PATH`. Every other variable of the current `os.environ` is kept, `XDG_CACHE_HOME` among them.

    Args:
        **overrides: Variables set over the isolated environment.

    Returns:
        The environment.

    Raises:
        RuntimeError: When the advisory proxy is not running or `mise bin-paths` fails; an environment without
            either is never returned.
    """
    if _transport is None:
        raise RuntimeError("the advisory proxy is not running, so no environment can be built")
    kept = {name: value for name, value in os.environ.items() if not _is_dropped(name) and name not in _TRANSPORT_NAMES}
    return {**kept, "PATH": _ci_path(), **_ISOLATION, **_IDENTITY, **_transport, **overrides}


def set_environ(monkeypatch: pytest.MonkeyPatch, environment: dict[str, str]) -> None:
    """Make `os.environ` equal `environment` for the monkeypatch's lifetime.

    Args:
        monkeypatch: The patcher that undoes the change.
        environment: The environment `os.environ` must equal.
    """
    for name in set(os.environ) - set(environment):
        monkeypatch.delenv(name)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)


def decoy_path(directory: Path) -> str:
    """Put a `node` that exits 1 first on a `PATH`, so a caller that finds `node` there fails.

    Args:
        directory: Where the decoy `node` is written; created when absent.

    Returns:
        `directory`, then `os.pathsep`, then the current `PATH`, for the caller to set.
    """
    directory.mkdir(parents=True, exist_ok=True)
    node = directory / "node"
    node.write_text("#!/bin/sh\nexit 1\n")
    node.chmod(0o755)
    return f"{directory}{os.pathsep}{os.environ['PATH']}"


class Child(NamedTuple):
    """One recorded child process.

    Attributes:
        args: The command and its arguments.
        env: The environment the call passed, empty when it passed none.
        cwd: The working directory the call passed, or None when it passed none.
    """

    args: list[str]
    env: dict[str, str]
    cwd: Path | None


def record_children(monkeypatch: pytest.MonkeyPatch, *, run: bool = False) -> list[Child]:
    """Put a recorder in place of `subprocess.run`; it answers success and starts nothing, unless told to run.

    Args:
        monkeypatch: The patcher that undoes the change.
        run: Whether each call goes on to the real `subprocess.run` after it is recorded, and returns its result.

    Returns:
        Each call's arguments, `env` and `cwd`, in order; a call made with no `env` records an empty mapping.
    """
    children: list[Child] = []

    def record(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        """Record one call.

        Args:
            args: The command.
            **kwargs: The call's keyword arguments.

        Returns:
            A successful completed process.
        """
        env = kwargs.get("env")
        cwd = kwargs.get("cwd")
        children.append(Child(list(args), dict(env) if isinstance(env, dict) else {}, Path(str(cwd)) if cwd else None))
        if run:
            return real(args, **kwargs)
        return subprocess.CompletedProcess(args, 0)

    real: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
    monkeypatch.setattr(subprocess, "run", record)
    return children


def answer_one(
    monkeypatch: pytest.MonkeyPatch,
    matches: Callable[[list[str]], bool],
    answer: Callable[[list[str], Callable[[], subprocess.CompletedProcess[str]]], subprocess.CompletedProcess[str]],
) -> None:
    """Put an interceptor in place of `subprocess.run`: the calls `matches` names are answered, every other call runs.

    Args:
        monkeypatch: The patcher that undoes the change.
        matches: Whether a call's command is one to answer.
        answer: Gives the completed process of a matched call, from its command and a thunk that runs the real call.
    """

    def intercept(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        """Answer a matched call, and run any other.

        Args:
            args: The command.
            **kwargs: The call's keyword arguments.

        Returns:
            The completed process.
        """
        if matches(args):
            return answer(args, lambda: real(args, **kwargs))
        return real(args, **kwargs)

    real: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
    monkeypatch.setattr(subprocess, "run", intercept)


def isolated_path(directory: Path, names: Iterable[str]) -> str:
    """Build a `PATH` holding only the named executables, each a symlink to the one the current `PATH` finds.

    Args:
        directory: Where the links go; created when absent.
        names: The executables the `PATH` must hold.

    Returns:
        `directory`, as a `PATH` value.
    """
    directory.mkdir(parents=True, exist_ok=True)
    for name in names:
        found = shutil.which(name)
        assert found is not None, f"{name} is not on the current PATH"
        (directory / name).symlink_to(found)
    return str(directory)


def sections(output: str, check: str) -> dict[str, str]:
    """Map each part of a check's output to the text between its header and the next.

    Args:
        output: The check's standard output.
        check: The check's name; a header is a line `<check>: <part>`.

    Returns:
        The section text by part name, in the order printed.
    """
    headers = list(re.finditer(rf"^{re.escape(check)}: (.+)$", output, re.MULTILINE))
    return {
        found.group(1): output[found.end() : headers[place + 1].start() if place + 1 < len(headers) else len(output)]
        for place, found in enumerate(headers)
    }
