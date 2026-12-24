"""A Go module proxy in a directory, and the `go.sum` lines of the modules it holds; never shipped.

The tree beside this file is the module-proxy layout (`<module>/@v/list`, `.info`, `.mod`, `.zip`) of the few modules
the Go rows require, built by `build.py`. `URL` is the `GOPROXY` value that serves it with no network. The `go.sum`
lines are computed from the tracked bytes with Go's own directory hash, so a line cannot drift from its module.
"""

import base64
import hashlib
import zipfile
from collections.abc import Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parent
URL = f"file://{ROOT}"
DEPENDENCY = ("example.com/dep", "v1.0.0")
VULNERABLE = ("golang.org/x/text", "v0.3.7")


def hash1(files: Mapping[str, bytes]) -> str:
    """Hash named files as Go's `dirhash.Hash1` does, the `h1:` of a `go.sum` line.

    Args:
        files: Each file's name and bytes.

    Returns:
        `h1:` and the base64 of the SHA-256 of one line per file, `<sha256 hex>  <name>`, in name order.
    """
    summary = "".join(f"{hashlib.sha256(files[name]).hexdigest()}  {name}\n" for name in sorted(files))
    return "h1:" + base64.b64encode(hashlib.sha256(summary.encode()).digest()).decode()


def go_sum(*modules: tuple[str, str]) -> str:
    """Write the `go.sum` text of modules the proxy holds: the module's hash and its `go.mod`'s.

    Args:
        *modules: Each module's path and version.

    Returns:
        The `go.sum` text, two lines per module, ordered by path then version as Go writes them.
    """
    lines = []
    for path, version in sorted(modules):
        directory = ROOT / path / "@v"
        with zipfile.ZipFile(directory / f"{version}.zip") as archive:
            tree = {name: archive.read(name) for name in archive.namelist()}
        mod = (directory / f"{version}.mod").read_bytes()
        lines.append(f"{path} {version} {hash1(tree)}\n")
        lines.append(f"{path} {version}/go.mod {hash1({'go.mod': mod})}\n")
    return "".join(lines)
