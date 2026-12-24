"""The advisory snapshot and the writers of the vulnerable projects its answers describe; never shipped.

`<host>/<path>` files in this directory are the live services' answers, captured once and trimmed to the advisories
a row names; the session's proxy serves them (`addon.py`). Each language has one function that writes its vulnerable
project and reads the advisory's ID and aliases from the snapshot, so a row never retypes them.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from wise_ci._testing import go_project, go_proxy
from wise_ci._testing.repo import FixtureRepo

SNAPSHOT = Path(__file__).resolve().parent
PYTHON_PACKAGE = "requests"
PYTHON_VERSION = "2.19.1"
GO_PACKAGE, GO_VERSION = go_proxy.VULNERABLE
GO_ADVISORY = "GO-2022-1059"


class Vulnerability(NamedTuple):
    """One advisory against one pinned package, as the snapshot holds it.

    Attributes:
        package: The package's name.
        version: The pinned version.
        id: The advisory's ID, as the audit tool reports it.
        aliases: The advisory's other IDs.
    """

    package: str
    version: str
    id: str
    aliases: frozenset[str]


def python_lock(project: Callable[..., None], directory: str) -> Vulnerability:
    """Write a uv project pinning the package the snapshot holds an advisory for.

    Args:
        project: The writer of a uv project at a directory, called with the directory and `pins=`; it decides where
            the pin is declared and whether it locks.
        directory: The project's directory under the repository's root.

    Returns:
        The advisory the pinned package carries, read from the snapshot.
    """
    project(directory, pins=(f"{PYTHON_PACKAGE}=={PYTHON_VERSION}",))
    answer = SNAPSHOT / "pypi.org" / "pypi" / PYTHON_PACKAGE / PYTHON_VERSION / "json"
    first = json.loads(answer.read_text(encoding="utf-8"))["vulnerabilities"][0]
    return Vulnerability(PYTHON_PACKAGE, PYTHON_VERSION, first["id"], frozenset(first["aliases"]))


def go_module(repo: FixtureRepo, directory: str) -> Vulnerability:
    """Write a Go module calling the vulnerable function of the module the snapshot holds an advisory for.

    The module is the proxy directory's `golang.org/x/text` at the version the advisory names, with its `go.sum`, so a
    launch needs `GOPROXY=go_proxy.URL`.

    Args:
        repo: The repository to write into.
        directory: The module's directory under the repository's root.

    Returns:
        The advisory the required module carries, read from the snapshot.
    """
    prefix = f"{directory}/"
    repo.write(
        f"{prefix}go.mod",
        f"module example.com/{directory.replace('/', '-')}\n\ngo {go_project.pin(go_project.GO_PIN)}\n\n"
        f"require {GO_PACKAGE} {GO_VERSION}\n",
    )
    repo.write(f"{prefix}go.sum", go_proxy.go_sum(go_proxy.VULNERABLE))
    repo.write(
        f"{prefix}main.go",
        '// Package main calls the vulnerable function.\npackage main\n\nimport (\n\t"fmt"\n\n\t"golang.org/x/text/language"\n)\n\n'
        '// main parses an Accept-Language header.\nfunc main() {\n\ttags, _, err := language.ParseAcceptLanguage("en")\n'
        "\tfmt.Println(tags, err)\n}\n",
    )
    record = json.loads((SNAPSHOT / "vuln.go.dev" / "ID" / f"{GO_ADVISORY}.json").read_text(encoding="utf-8"))
    return Vulnerability(GO_PACKAGE, GO_VERSION, record["id"], frozenset(record["aliases"]))
