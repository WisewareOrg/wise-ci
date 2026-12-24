"""Runs mise under an environment of the check's own, apart from every repository and user file."""

import os
import subprocess
import sys
from pathlib import Path
from typing import NoReturn

import wise_ci
from wise_ci import _cache
from wise_ci._runner import Verdict

TOOLS = Path(wise_ci.__file__).resolve().parent / "_tools"

TRANSPORT = (
    "HTTPS_PROXY",
    "HTTP_PROXY",
    "NO_PROXY",
    "https_proxy",
    "http_proxy",
    "no_proxy",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
)


def environment() -> dict[str, str]:
    """Build the one environment mise runs under.

    No repository or user file is read: mise's directories are the check's own, its search stops at the package
    and its global and system files name paths that do not exist. No other variable of the caller's passes.

    Returns:
        `PATH`, `HOME` and the proxy and CA variables the caller set, and mise's own settings.
    """
    caller = os.environ
    home = _cache.cache_base(caller) / "_mise"
    built = {name: caller[name] for name in ("PATH", "HOME", *TRANSPORT) if name in caller}
    built["MISE_DATA_DIR"] = str(home / "data")
    built["MISE_CACHE_DIR"] = str(home / "cache")
    built["MISE_CEILING_PATHS"] = str(Path(wise_ci.__file__).resolve().parent)
    built["MISE_GLOBAL_CONFIG_FILE"] = str(home / "absent-global.toml")
    built["MISE_SYSTEM_CONFIG_FILE"] = str(home / "absent-system.toml")
    return built


def _not_judged(check: str, cause: str) -> NoReturn:
    """End the process not judged, naming the check and the cause on standard error.

    Args:
        check: The calling check's name.
        cause: What could not be done.
    """
    print(f"{check}: {cause}", file=sys.stderr)
    sys.exit(Verdict.NOT_JUDGED)


def executable(check: str, *, tool: str, binary: str) -> Path:
    """Install one tool of the shipped `_tools/mise.toml` as its lock pins it, and find its binary.

    The process ends not judged, on one line of standard error under the check's name, when `mise` is not on `PATH`,
    the locked install fails (no network on first use, a download that fails the lock, a key the file lacks, a
    platform the lock lacks), `mise bin-paths` fails or the tool holds no such binary. mise's own output streams to
    standard error as it runs.

    Args:
        check: The calling check's name, the prefix of every line printed.
        tool: The `[tools]` key as the shipped file writes it.
        binary: The executable the check runs.

    Returns:
        The binary, in the first of the tool's directories that holds it.
    """
    built = environment()
    try:
        installed = subprocess.run(
            ["mise", "install", "--locked", tool], cwd=TOOLS, env=built, stdout=sys.stderr, check=False
        )
        if installed.returncode != 0:
            _not_judged(check, f"mise install --locked {tool} exited {installed.returncode}")
        listed = subprocess.run(
            ["mise", "bin-paths", tool], cwd=TOOLS, env=built, stdout=subprocess.PIPE, text=True, check=False
        )
    except FileNotFoundError:
        _not_judged(check, "mise is not on PATH")
    if listed.returncode != 0:
        _not_judged(check, f"mise bin-paths {tool} exited {listed.returncode}")
    candidates = (Path(line) / binary for line in listed.stdout.splitlines())
    found = next((candidate for candidate in candidates if candidate.is_file()), None)
    if found is None:
        _not_judged(check, f"{tool} has no {binary} in its directories")
    return found
