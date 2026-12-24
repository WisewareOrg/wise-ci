"""Installs a check's shipped Node packages into a per-user cache, under the pinned Node wheel."""

import importlib.resources
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from wise_ci._cache import cache_base, cache_key
from wise_ci._mise import TRANSPORT
from wise_ci._runner import Verdict

_PACKAGE_FILES = ("package.json", "package-lock.json")
_TRANSPORT = (*TRANSPORT, "NODE_EXTRA_CA_CERTS")


def _wheel() -> Path:
    """Locate the Node wheel's installation.

    Returns:
        The directory holding its `bin/` and `lib/`.
    """
    return Path(str(importlib.resources.files("nodejs_wheel")))


def node() -> Path:
    """Locate the wheel's Node.

    Returns:
        The path of the `node` executable every shipped Node tool runs under.
    """
    return _wheel() / "bin" / "node"


def npm_command() -> list[str]:
    """Build the command that runs the wheel's npm under the wheel's Node.

    Returns:
        The Node executable and npm's entry file.
    """
    return [str(node()), str(_wheel() / "lib" / "node_modules" / "npm" / "bin" / "npm-cli.js")]


def child_env() -> dict[str, str]:
    """Build the one environment `npm` and every Node tool run under.

    No secret from the runner's own environment, `GITHUB_TOKEN` included, reaches a child this way.

    Returns:
        `PATH`, led by the wheel's bin directory, `HOME` when set, and each proxy and certificate variable the caller
        set.
    """
    wheel_bin = str(_wheel() / "bin")
    caller_path = os.environ.get("PATH")
    env = {"PATH": f"{wheel_bin}{os.pathsep}{caller_path}" if caller_path else wheel_bin}
    if "HOME" in os.environ:
        env["HOME"] = os.environ["HOME"]
    env.update({name: os.environ[name] for name in _TRANSPORT if name in os.environ})
    return env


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
        result = subprocess.run(
            [*npm_command(), "ci", "--ignore-scripts"],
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
