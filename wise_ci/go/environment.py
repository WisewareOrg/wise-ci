"""The one environment every Go child runs under: the caller's, less what could change what Go builds."""

import os

_KEPT = frozenset({"GOPATH", "GOMODCACHE", "GOCACHE", "GOPROXY", "GOTMPDIR"})
_REMOVED = frozenset({"GITHUB_TOKEN", "AR", "CC", "CXX", "FC", "GCCGO", "PKG_CONFIG"})
_PREFIXES = ("GO", "CGO_")
_FIXED = {"GOENV": "off", "GOTOOLCHAIN": "local", "GOFLAGS": "-mod=readonly", "GOWORK": "off"}


def child_env() -> dict[str, str]:
    """Build the environment of a Go child.

    Returns:
        The caller's environment without the token, without every name beginning `GO` or `CGO_` and without Go's
        other known names, except the variables that relocate the caches; then the four fixed variables.
    """
    kept = {
        name: value
        for name, value in os.environ.items()
        if name in _KEPT or not (name in _REMOVED or name.startswith(_PREFIXES))
    }
    return {**kept, **_FIXED}
