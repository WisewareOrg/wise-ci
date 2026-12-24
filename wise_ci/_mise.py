"""Runs mise under an environment of the check's own, apart from every repository and user file."""

import os
from pathlib import Path

import wise_ci
from wise_ci import _cache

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
