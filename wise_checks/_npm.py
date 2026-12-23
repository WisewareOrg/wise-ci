"""Installs a check's shipped Node packages into a per-user cache, under the pinned Node wheel."""

import hashlib
import importlib.resources
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

from wise_checks._runner import Verdict

_PACKAGE_FILES = ("package.json", "package-lock.json")


def _wheel() -> Path:
    """Locate the Node wheel's installation.

    Returns:
        The directory holding its `bin/` and `lib/`.
    """
    return Path(str(importlib.resources.files("nodejs_wheel")))


def child_env() -> dict[str, str]:
    """Build the one environment `npm` and every Node tool run under.

    No secret from the runner's own environment, `GITHUB_TOKEN` included, reaches a child this way.

    Returns:
        `PATH`, led by the wheel's bin directory, and `HOME` when set.
    """
    wheel_bin = str(_wheel() / "bin")
    caller_path = os.environ.get("PATH")
    env = {"PATH": f"{wheel_bin}{os.pathsep}{caller_path}" if caller_path else wheel_bin}
    if "HOME" in os.environ:
        env["HOME"] = os.environ["HOME"]
    return env


def cache_key(lock: bytes) -> str:
    """Name the cache directory for a lock: its hash, the platform and the machine architecture.

    Args:
        lock: The bytes of `package-lock.json`.

    Returns:
        The directory name.
    """
    return f"{hashlib.sha256(lock).hexdigest()}-{sys.platform}-{platform.machine()}"


def cache_base(environ: Mapping[str, str]) -> Path:
    """Return the directory holding every check's cached installs.

    Args:
        environ: The environment; `XDG_CACHE_HOME` wins when set and non-empty, else `HOME`.

    Returns:
        The cache base directory.
    """
    xdg = environ.get("XDG_CACHE_HOME")
    root = Path(xdg) if xdg else Path(environ["HOME"]) / ".cache"
    return root / "wise-checks"


def install(package_dir: Path) -> Path:
    """Install a check's shipped Node packages on a cache miss.

    Exits not judged, naming the check, when `npm ci` fails.

    Args:
        package_dir: The check's directory, holding its `package.json` and `package-lock.json`.

    Returns:
        The install directory, which holds `node_modules/`.
    """
    check = package_dir.name
    base = cache_base(os.environ) / check
    final = base / cache_key((package_dir / "package-lock.json").read_bytes())
    if final.exists():
        return final

    base.mkdir(parents=True, exist_ok=True)
    staged = Path(tempfile.mkdtemp(dir=base, prefix=f"{final.name}.tmp-"))
    try:
        for name in _PACKAGE_FILES:
            shutil.copy(package_dir / name, staged / name)
        wheel = _wheel()
        result = subprocess.run(
            [str(wheel / "bin" / "node"), str(wheel / "lib" / "node_modules" / "npm" / "bin" / "npm-cli.js")]
            + ["ci", "--ignore-scripts"],
            cwd=staged,
            stdout=sys.stderr,
            env=child_env(),
            check=False,
        )
        if result.returncode != 0:
            print(
                f"{check}: npm ci failed (exit {result.returncode}) installing into {final}; "
                "needs the npm registry on first use",
                file=sys.stderr,
            )
            sys.exit(Verdict.NOT_JUDGED)
        os.rename(staged, final)
    finally:
        shutil.rmtree(staged, ignore_errors=True)
    return final
