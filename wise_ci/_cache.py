"""The cache every check's installs share: a key from a lock, and a base from the environment."""

import hashlib
import platform
import sys
from collections.abc import Mapping
from pathlib import Path


def cache_key(lock: bytes) -> str:
    """Name the cache directory for a lock: its hash, the platform and the machine architecture.

    Args:
        lock: The bytes of the lock file.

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
    return root / "wise-ci"
