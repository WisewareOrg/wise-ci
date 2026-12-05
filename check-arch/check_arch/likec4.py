"""The pinned LikeC4 CLI: installs it from the frozen lock into a per-user cache on first use, runs
it, and exposes it as the `likec4` console script, which replaces itself with the cached CLI.
"""

import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import NoReturn

PACKAGE_DIR = Path(__file__).resolve().parent
_PACKAGE_FILES = ("package.json", "package-lock.json")


def cache_key(lock: bytes) -> str:
    """Name the cache directory for a lock: its hash, the platform and the machine architecture.

    Args:
        lock: The bytes of `package-lock.json`.
    """
    return f"{hashlib.sha256(lock).hexdigest()}-{sys.platform}-{platform.machine()}"


def cache_base(environ: Mapping[str, str]) -> Path:
    """Return the directory holding every cached install.

    Args:
        environ: The environment; `XDG_CACHE_HOME` wins when set and non-empty, else `HOME`.
    """
    xdg = environ.get("XDG_CACHE_HOME")
    root = Path(xdg) if xdg else Path(environ["HOME"]) / ".cache"
    return root / "wise-ci" / "check-arch"


def ensure_installed() -> Path:
    """Install the pinned LikeC4 on a cache miss and return its cached binary.

    Exits with a message when node or npm is missing, or when `npm ci` fails.
    """
    for tool in ("node", "npm"):
        if shutil.which(tool) is None:
            sys.exit(
                f"check-arch: {tool} not found on PATH; check-arch needs Node and npm "
                "(the consumer's own runtime, not pinned here)"
            )

    base = cache_base(os.environ)
    final = base / cache_key((PACKAGE_DIR / "package-lock.json").read_bytes())
    binary = final / "node_modules" / ".bin" / "likec4"
    if final.exists():
        return binary

    base.mkdir(parents=True, exist_ok=True)
    staged = Path(tempfile.mkdtemp(dir=base, prefix=f"{final.name}.tmp-"))
    try:
        for name in _PACKAGE_FILES:
            shutil.copy(PACKAGE_DIR / name, staged / name)
        result = subprocess.run(
            ["npm", "ci", "--ignore-scripts"], cwd=staged, stdout=sys.stderr
        )
        if result.returncode != 0:
            sys.exit(
                f"check-arch: npm ci failed (exit {result.returncode}) installing LikeC4 "
                f"into {final}; needs the npm registry on first use"
            )
        os.rename(staged, final)
    finally:
        shutil.rmtree(staged, ignore_errors=True)
    return binary


def validate(model: Path) -> bool:
    """Run `likec4 validate` on a model, streamed; report whether it passed.

    Args:
        model: The model directory.
    """
    result = subprocess.run([str(ensure_installed()), "validate", str(model)])
    if result.returncode != 0:
        print(
            f"check-arch: the model does not validate (likec4 exit {result.returncode})",
            file=sys.stderr,
        )
        return False
    return True


def run(*args: str) -> None:
    """Run `likec4` with the given arguments, streamed; a non-zero exit raises.

    Args:
        *args: The arguments after `likec4`.
    """
    subprocess.run([str(ensure_installed()), *args], check=True)


def main() -> NoReturn:
    """The `likec4` console script: replace this process with the cached CLI, passing arguments."""
    binary = str(ensure_installed())
    os.execvp(binary, [binary, *sys.argv[1:]])
